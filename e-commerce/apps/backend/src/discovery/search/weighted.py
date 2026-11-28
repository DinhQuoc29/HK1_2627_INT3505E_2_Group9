"""Rank eligible catalog rows with the evaluated BM25/E5 score blend."""
import csv
import hashlib
import math
import os
import re
from collections import Counter, OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np

from catalog.text import normalize_name

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
_lock = Lock()


@lru_cache(maxsize=1)
def _passage_cache():
    cache = OrderedDict()
    data = Path(__file__).resolve().parents[5] / "ml/search-ranking/data/dataset-v1"
    catalog = data / "catalog.csv"
    embeddings = data / "multilingual-e5-small.npz"
    if not catalog.is_file() or not embeddings.is_file():
        return cache
    if hashlib.sha256(catalog.read_bytes()).hexdigest() != "1140b00384a3034317c92366d6ea4d8d692cb1f7e88fecb636acea3af03175a1":
        return cache
    with catalog.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    with np.load(embeddings, allow_pickle=False) as archive:
        if archive["model_id"].item() != MODEL or archive["product_ids"].tolist() != [r["product_id"] for r in rows]:
            return cache
        fields = ("name", "brand", "category", "parent_category", "description")
        for row, vector in zip(rows, archive["product_vectors"], strict=True):
            doc = " | ".join(row[f] for f in fields if row[f])
            cache["passage: " + doc] = vector
    return cache


@lru_cache(maxsize=1)
def _encoder():
    from transformers import AutoModel, AutoTokenizer

    source = os.getenv("SEARCH_E5_MODEL_PATH")
    if source:
        return AutoTokenizer.from_pretrained(source, local_files_only=True), AutoModel.from_pretrained(
            source, local_files_only=True
        ).eval()
    try:
        tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION, local_files_only=True)
        model = AutoModel.from_pretrained(MODEL, revision=REVISION, local_files_only=True)
    except OSError:
        tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
        model = AutoModel.from_pretrained(MODEL, revision=REVISION)
    return tokenizer, model.eval()


def _encode(texts):
    import torch

    tokenizer, model = _encoder()
    inputs = tokenizer(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
    with torch.inference_mode():
        hidden = model(**inputs).last_hidden_state
        mask = inputs.attention_mask.unsqueeze(-1)
        pooled = (hidden * mask).sum(1) / mask.sum(1)
        return torch.nn.functional.normalize(pooled).numpy()


def _cosines(query, passages):
    # Serialize cold loads and keep the cache bounded across listing edits.
    with _lock:
        cache = _passage_cache()
        vectors = {}
        missing = []
        for passage in dict.fromkeys(passages):
            if passage in cache:
                vectors[passage] = cache[passage]
                cache.move_to_end(passage)
            else:
                missing.append(passage)
        for start in range(0, len(missing), 32):
            batch = missing[start:start + 32]
            for passage, vector in zip(batch, _encode(batch)):
                vectors[passage] = cache[passage] = vector
                if len(cache) > 4096:
                    cache.popitem(last=False)
        query_vector = _encode(["query: " + query])[0]
    return np.stack([vectors[p] for p in passages]) @ query_vector


def _bm25(query, documents):
    terms = set(re.findall(r"\w+", normalize_name(query)))
    counts = [Counter(re.findall(r"\w+", normalize_name(doc))) for doc in documents]
    lengths = np.array([sum(c.values()) for c in counts])
    norm = 1.2 * (0.25 + 0.75 * lengths / max(lengths.mean(), 1e-12))
    scores = np.zeros(len(counts))
    for term in sorted(terms):
        freq = np.array([c[term] for c in counts])
        df = np.count_nonzero(freq)
        idf = math.log1p((len(counts) - df + 0.5) / (df + 0.5))
        scores += idf * freq * 2.2 / (freq + norm)
    return scores


def _scale(scores):
    span = np.ptp(scores)
    return (scores - scores.min()) / span if span else np.zeros_like(scores)


def top_products(query, rows):
    """Rows contain ID, name, brand, category, parent category, and description in ID order."""
    if not rows:
        return []
    documents = [" | ".join(field for field in row[1:] if field) for row in rows]
    semantic = _cosines(query, ["passage: " + doc for doc in documents])
    scores = 0.1 * _scale(_bm25(query, documents)) + 0.9 * _scale(semantic.astype(float))
    return [rows[i][0] for i in np.argsort(-scores, kind="stable")[:10]]
