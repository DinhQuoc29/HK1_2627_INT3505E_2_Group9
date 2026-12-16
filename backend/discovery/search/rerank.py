"""Cross-encoder reranking of the top hybrid results.

Hybrid retrieval scores the query and each product separately, so a title that repeats the query word
('Laptop Stand', 'Coffee Tamper') can outrank the product itself. A cross-encoder reads the query and the
title together and judges whether the product is what was asked for. It runs only on the top results,
on one inference thread, with a deadline: when it is slow or unavailable, search keeps the hybrid order.
"""

import logging
import os
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

# Pinned reranker revisions. EMARKET_RERANK_MODEL picks one by label; EMARKET_RERANK=0 turns reranking off.
MODELS = {
    "ms-marco": ("cross-encoder/ms-marco-MiniLM-L6-v2", "233902d25c440f23af6f7d6e94d2946bac0bee0a"),
    "mxbai": ("mixedbread-ai/mxbai-rerank-xsmall-v1", "b5c6e9da73abc3711f593f705371cdbe9e0fe422"),
    "jina": ("jinaai/jina-reranker-v1-tiny-en", "aca45de6945b5dc6399abcd2a9c55ded5dc9111f"),
}
# Chosen on the demo-catalog fixture: NDCG@10 0.852 vs 0.826 (mxbai) and 0.818 (jina); hybrid alone 0.802.
DEFAULT_MODEL = "ms-marco"
MODEL_ID, MODEL_REVISION = MODELS[os.environ.get("EMARKET_RERANK_MODEL") or DEFAULT_MODEL]
MAX_TOKENS = 128
RERANK_DEPTH = 50
# Measured locally: 350 ms typical and about 800 ms at worst for 50 listings on CPU.
RERANK_TIMEOUT = 1.0

logger = logging.getLogger(__name__)


class PairScorer(Protocol):
    def score(self, query: str, texts: list[str]) -> NDArray[np.float32]: ...


class CrossEncoder:
    def __init__(self, model_id: str = MODEL_ID, revision: str = MODEL_REVISION, *, download: bool = False,
                 filename: str = "onnx/model.onnx") -> None:
        from huggingface_hub import hf_hub_download
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        cache = os.environ.get("EMARKET_MODEL_CACHE", str(Path(__file__).resolve().parents[3] / ".cache" / "minilm"))
        options = dict(repo_id=model_id, revision=revision, cache_dir=cache, local_files_only=not download,
                       token=False)
        self._tokenizer = Tokenizer.from_file(hf_hub_download(filename="tokenizer.json", **options))
        self._tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self._tokenizer.enable_padding()
        session_options = SessionOptions()
        session_options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        session_options.inter_op_num_threads = 1
        self._model = InferenceSession(hf_hub_download(filename=filename, **options), sess_options=session_options,
                                       providers=["CPUExecutionProvider"])
        self._inputs = {input_.name for input_ in self._model.get_inputs()}

    def score(self, query: str, texts: list[str]) -> NDArray[np.float32]:
        if not texts:
            return np.zeros(0, dtype=np.float32)
        tokens = self._tokenizer.encode_batch([(query, text) for text in texts])
        inputs = {
            "input_ids": np.asarray([token.ids for token in tokens], dtype=np.int64),
            "attention_mask": np.asarray([token.attention_mask for token in tokens], dtype=np.int64),
            "token_type_ids": np.asarray([token.type_ids for token in tokens], dtype=np.int64),
        }
        (logits,) = self._model.run(None, {name: value for name, value in inputs.items() if name in self._inputs})
        return np.asarray(logits, dtype=np.float32).reshape(len(texts), -1)[:, 0]


def rerank_order(scores: NDArray[np.float32], ids: list[int]) -> list[int]:
    """Highest score first; equal scores keep the incoming (hybrid) order."""
    return [ids[index] for index in sorted(range(len(ids)), key=lambda index: (-float(scores[index]), index))]


class BoundedReranker:
    """Run the cross-encoder on a single thread with a deadline. None means 'keep the hybrid order'."""

    def __init__(self, load: Callable[[], PairScorer] = CrossEncoder, *, timeout: float = RERANK_TIMEOUT) -> None:
        self._load = load
        self._timeout = timeout
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rerank")
        self._loading: Future[PairScorer] | None = None
        self._pending: Future | None = None
        self._retry_after = 0.0
        self._fallbacks = 0
        self._reranked = 0
        self._lock = Lock()

    def warm(self) -> None:
        with self._lock:
            self._load_if_needed()

    def _load_if_needed(self) -> Future[PairScorer] | None:
        if self._loading is None and monotonic() >= self._retry_after:
            self._loading = self._executor.submit(self._load)
        return self._loading

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"reranked": self._reranked, "rerank_fallbacks": self._fallbacks}

    def rerank(self, query: str, candidates: list[tuple[int, str]]) -> list[int] | None:
        order = self._rerank(query, candidates) if candidates else None
        with self._lock:
            if order is None:
                self._fallbacks += 1
            else:
                self._reranked += 1
        return order

    def _rerank(self, query: str, candidates: list[tuple[int, str]]) -> list[int] | None:
        with self._lock:
            if (self._pending is not None and not self._pending.done()) or monotonic() < self._retry_after:
                return None
            model = self._load_if_needed()
            if model is None or not model.done():
                return None
            try:
                scorer = model.result()
            except Exception as exc:
                self._loading = None
                self._failed(exc)
                return None
            ids = [product_id for product_id, _ in candidates]
            texts = [text for _, text in candidates]
            task = self._executor.submit(lambda: rerank_order(scorer.score(query, texts), ids))
            self._pending = task
        try:
            return task.result(timeout=self._timeout)
        except TimeoutError:
            return None
        except Exception as exc:
            with self._lock:
                self._failed(exc)
            return None

    def _failed(self, exc: Exception) -> None:
        self._retry_after = monotonic() + 5
        logger.warning("Reranker unavailable (%s). Using hybrid order.", type(exc).__name__)

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
