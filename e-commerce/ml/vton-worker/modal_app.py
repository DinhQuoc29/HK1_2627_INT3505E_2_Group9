"""Modal Serverless GPU Worker cho CatVTON (GPU L4, scale-to-zero sau 60s, ~$0.001/ảnh).

Triển khai:
    1. modal volume create catvton-weights-and-mannequins
    2. modal volume put catvton-weights-and-mannequins ./mannequins /mannequins
    3. modal run modal_app.py::prepare_mannequin_masks   # Tạo mask SegFormer + pre-cache weights vào Volume
    4. modal deploy modal_app.py                         # Deploy endpoint HTTPS /healthz & /render
"""
from __future__ import annotations

import os
from pathlib import Path

import modal  # type: ignore[import-not-found]

APP_NAME = "ecommerce-catvton-worker"
VOLUME_NAME = "catvton-weights-and-mannequins"
SECRET_NAME = "tryon-secrets"
ASSETS_MOUNT = "/assets"
CATVTON_REPO = "/opt/CatVTON"

app = modal.App(APP_NAME)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "libgl1", "libglib2.0-0")
    .pip_install(
        "torch==2.4.1",
        "torchvision==0.19.1",
        "diffusers==0.30.3",
        "transformers==4.45.2",
        "accelerate==1.0.1",
        "huggingface_hub>=0.25,<1.0",
        "einops>=0.8",
        "omegaconf>=2.3",
        "scipy>=1.13",
        "opencv-python-headless>=4.10",
        "fastapi[standard]>=0.115",
        "pydantic>=2.7",
        "httpx>=0.27",
        "boto3>=1.35",
        "Pillow>=10.4",
    )
    .run_commands(
        f"python3 -c \"from huggingface_hub import snapshot_download; "
        f"snapshot_download('zhengchong/CatVTON', repo_type='space', "
        f"allow_patterns=['model/pipeline.py', 'model/attn_processor.py', 'model/utils.py', 'utils.py'], "
        f"local_dir='{CATVTON_REPO}')\""
    )
    .add_local_file("mannequin_store.py", remote_path="/root/mannequin_store.py")
    .add_local_file("r2_uploader.py", remote_path="/root/r2_uploader.py")
    .add_local_file("catvton_engine.py", remote_path="/root/catvton_engine.py")
    .add_local_file("worker_core.py", remote_path="/root/worker_core.py")
)


class _ModalVolumeResultUploader:
    """Fallback lưu ảnh kết quả WebP trực tiếp vào Modal Volume và phục vụ qua GET /results/... khi chưa cấu hình R2."""

    def __init__(self, results_dir: Path, public_base_url: str, vol: modal.Volume):
        self._root = Path(results_dir)
        self._base = public_base_url.rstrip("/")
        self._vol = vol

    def upload_webp(self, key: str, webp_bytes: bytes) -> str:
        clean = key.lstrip("/")
        target = self._root / clean
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(webp_bytes)
        self._vol.commit()
        return f"{self._base}/results/{clean}"


@app.function(
    image=image,
    gpu="L4",
    volumes={ASSETS_MOUNT: volume},
    timeout=600,
)
def prepare_mannequin_masks() -> list[str]:
    """Sinh bộ mask chuẩn (upper/lower/overall) bằng SegFormer cho 4 người mẫu + pre-cache trọng số CatVTON vào Volume."""
    import shutil

    import cv2  # type: ignore[import-not-found]
    import numpy as np  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from huggingface_hub import snapshot_download  # type: ignore[import-not-found]
    from PIL import Image, ImageFilter
    from transformers import AutoModelForSemanticSegmentation, SegformerImageProcessor  # type: ignore[import-not-found]

    volume.reload()
    m_dir = Path(ASSETS_MOUNT) / "mannequins"
    m_dir.mkdir(parents=True, exist_ok=True)

    # Chuẩn hóa: sao chép 2 ảnh mẫu studio sang đủ 4 mã người mẫu nếu mới upload 2 ảnh gốc
    aliases = {
        "female_office_01.png": "female_party_01.png",
        "male_casual_01.png": "male_formal_01.png",
    }
    for dst_name, src_name in aliases.items():
        dst = m_dir / dst_name
        src = m_dir / src_name
        if not dst.exists() and src.exists():
            shutil.copy2(src, dst)

    hf_cache = Path(ASSETS_MOUNT) / "hf-cache"
    hf_cache.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(hf_cache)

    seg_id = "mattmdjaga/segformer_b2_clothes"
    seg_proc = SegformerImageProcessor.from_pretrained(seg_id, cache_dir=str(hf_cache))
    seg_model = AutoModelForSemanticSegmentation.from_pretrained(seg_id, cache_dir=str(hf_cache)).to("cuda").eval()

    def parse_human(img: Image.Image) -> np.ndarray:
        inputs = seg_proc(images=img, return_tensors="pt").to("cuda")
        with torch.no_grad():
            logits = seg_model(**inputs).logits
        up = torch.nn.functional.interpolate(
            logits, size=(img.height, img.width), mode="bilinear", align_corners=False
        )
        return up.argmax(dim=1)[0].cpu().numpy()

    def dilate(mask: np.ndarray, k: int) -> np.ndarray:
        return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)), iterations=1)

    def protect_base(seg: np.ndarray) -> np.ndarray:
        return dilate(np.isin(seg, [1, 2, 9, 10, 11]).astype(np.uint8), 9)

    created: list[str] = []
    for mid in ("female_party_01", "female_office_01", "male_formal_01", "male_casual_01"):
        base_path = m_dir / f"{mid}.png"
        if not base_path.exists():
            raise FileNotFoundError(f"Thiếu ảnh người mẫu gốc: {base_path}")
        img = Image.open(base_path).convert("RGB").resize((768, 1024), Image.Resampling.LANCZOS)
        img.save(base_path, format="PNG")
        seg = parse_human(img)
        h, w = seg.shape
        is_female = mid.startswith("female")

        cloth = np.isin(seg, [4, 5, 6, 7, 8]).astype(np.uint8)
        upper = np.isin(seg, [4]).astype(np.uint8)
        pants_or_skirt = np.isin(seg, [5, 6, 8]).astype(np.uint8)
        arms = np.isin(seg, [14, 15]).astype(np.uint8)
        prot_base = protect_base(seg)

        # 1) upper mask
        sleeves = arms.copy()
        sleeves[int(h * 0.51):, :] = 0
        hands = arms.copy()
        hands[:int(h * 0.51), :] = 0
        m_upper = np.maximum(dilate(upper, 26), dilate(sleeves, 22))
        prot_upper = np.maximum(prot_base, dilate(hands, 5))
        prot_upper = np.maximum(prot_upper, cv2.erode(pants_or_skirt, np.ones((15, 15), np.uint8)))
        m_upper[prot_upper > 0] = 0

        # 2) lower mask
        m_lower = dilate(pants_or_skirt, 24)
        hands_low = arms.copy()
        hands_low[:int(h * 0.49), :] = 0
        prot_lower = np.maximum(prot_base, dilate(hands_low, 5))
        prot_lower = np.maximum(prot_lower, cv2.erode(upper, np.ones((11, 11), np.uint8)))
        m_lower[prot_lower > 0] = 0

        # 3) overall mask (mở rộng vùng tà váy xòe chữ A cho mẫu nữ để CatVTON vẽ váy dự tiệc tự nhiên)
        upper_arms = arms.copy()
        upper_arms[int(h * 0.42):, :] = 0
        m_overall = np.maximum(dilate(cloth, 28), dilate(upper_arms, 20))
        if is_female:
            ys, xs = np.where(cloth > 0)
            cx = int(np.mean(xs)) if len(xs) else w // 2
            trap = np.zeros((h, w), dtype=np.uint8)
            pts = np.array(
                [
                    [cx - int(w * 0.16), int(h * 0.42)],
                    [cx + int(w * 0.16), int(h * 0.42)],
                    [cx + int(w * 0.28), int(h * 0.77)],
                    [cx - int(w * 0.28), int(h * 0.77)],
                ],
                dtype=np.int32,
            )
            cv2.fillConvexPoly(trap, pts, 1)
            m_overall = np.maximum(m_overall, trap)
        hands_ov = arms.copy()
        hands_ov[:int(h * 0.43), :] = 0
        prot_ov = np.maximum(prot_base, dilate(hands_ov, 5))
        m_overall[prot_ov > 0] = 0

        for suffix, arr in (("upper", m_upper), ("lower", m_lower), ("overall", m_overall)):
            out_p = m_dir / f"{mid}_mask_{suffix}.png"
            Image.fromarray((arr * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3)).save(out_p, format="PNG")
            created.append(out_p.name)

    print(f"[Masks] Saved {len(created)} masks -> committing volume...", flush=True)
    volume.commit()

    # Chỉ tải đúng trọng số cần dùng (~3.5GB SD-Inpainting + ~200MB CatVTON mix), bỏ qua .ckpt/FLUX (~25GB)
    print("[HF] Downloading booksforcharlie/stable-diffusion-inpainting (unet+vae+scheduler)...", flush=True)
    snapshot_download(
        repo_id="booksforcharlie/stable-diffusion-inpainting",
        cache_dir=str(hf_cache),
        ignore_patterns=["*.ckpt", "*.msgpack", "*.h5", "safety_checker/*", "text_encoder/*", "tokenizer/*", "feature_extractor/*"],
    )
    print("[HF] Downloading zhengchong/CatVTON (mix only)...", flush=True)
    snapshot_download(
        repo_id="zhengchong/CatVTON",
        cache_dir=str(hf_cache),
        allow_patterns=["mix-48k-1024/*"],
    )
    volume.commit()
    print("[Done] All masks and CatVTON weights cached cleanly!", flush=True)
    return created


@app.cls(
    image=image,
    gpu="L4",  # 24GB VRAM, ~$0.0003/s (~$0.001/ảnh 30 steps FP16)
    volumes={ASSETS_MOUNT: volume},
    secrets=[modal.Secret.from_name(SECRET_NAME)],
    scaledown_window=60,  # Tự tắt về $0 sau 60 giây không có request
    timeout=180,
)
class CatVTONService:
    @modal.enter()
    def load_model(self):
        from huggingface_hub import snapshot_download  # type: ignore[import-not-found]

        from catvton_engine import CatVTONEngine
        from mannequin_store import MannequinStore
        from r2_uploader import CloudflareR2ResultUploader

        volume.reload()
        hf_cache = Path(ASSETS_MOUNT) / "hf-cache"
        hf_cache.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(hf_cache)

        downloaded = False
        try:
            base_ckpt = snapshot_download(
                repo_id="booksforcharlie/stable-diffusion-inpainting",
                cache_dir=str(hf_cache),
                local_files_only=True,
                ignore_patterns=["*.ckpt", "*.msgpack", "*.h5", "safety_checker/*", "text_encoder/*", "tokenizer/*", "feature_extractor/*"],
            )
            attn_ckpt = snapshot_download(
                repo_id="zhengchong/CatVTON",
                cache_dir=str(hf_cache),
                local_files_only=True,
                allow_patterns=["mix-48k-1024/*"],
            )
        except Exception:
            base_ckpt = snapshot_download(
                repo_id="booksforcharlie/stable-diffusion-inpainting",
                cache_dir=str(hf_cache),
                ignore_patterns=["*.ckpt", "*.msgpack", "*.h5", "safety_checker/*", "text_encoder/*", "tokenizer/*", "feature_extractor/*"],
            )
            attn_ckpt = snapshot_download(
                repo_id="zhengchong/CatVTON",
                cache_dir=str(hf_cache),
                allow_patterns=["mix-48k-1024/*"],
            )
            downloaded = True
        if downloaded:
            volume.commit()

        self.worker_token = os.getenv("TRYON_WORKER_TOKEN", "")
        self.webhook_secret = os.getenv("TRYON_WEBHOOK_SECRET", "")
        self.engine = CatVTONEngine(
            mannequin_store=MannequinStore(Path(ASSETS_MOUNT) / "mannequins"),
            catvton_repo_dir=Path(CATVTON_REPO),
            base_model_path=base_ckpt,
            attn_ckpt_path=attn_ckpt,
            num_inference_steps=int(os.getenv("CATVTON_STEPS", "30")),
            guidance_scale=float(os.getenv("CATVTON_GUIDANCE", "2.5")),
            device="cuda",
        )

        self.results_dir: Path | None = None
        self.public_base = os.getenv("TRYON_PUBLIC_BASE_URL", "").strip().rstrip("/")
        if os.getenv("R2_ENDPOINT_URL") and os.getenv("R2_ACCESS_KEY_ID"):
            self.uploader = CloudflareR2ResultUploader(
                endpoint_url=os.environ["R2_ENDPOINT_URL"],
                bucket=os.environ["R2_BUCKET"],
                access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
                public_base_url=os.environ["R2_PUBLIC_BASE_URL"],
            )
        else:
            self.results_dir = Path(ASSETS_MOUNT) / "results"
            self.results_dir.mkdir(parents=True, exist_ok=True)
            self.uploader = _ModalVolumeResultUploader(
                results_dir=self.results_dir,
                public_base_url=self.public_base,
                vol=volume,
            )

    @modal.asgi_app()
    def web_app(self):
        """Phơi trực tiếp FastAPI app (/healthz, POST /render và GET /results/... khi dùng Volume fallback)."""
        from worker_core import build_local_fastapi_app, download_garment_bytes

        def _fetch_garment(url: str) -> bytes:
            # Nếu cutout nằm ngay trên Modal Volume (/results/...), đọc trực tiếp từ đĩa để tránh self-HTTP deadlock.
            prefix = f"{self.public_base}/results/"
            if self.results_dir is not None and self.public_base and url.startswith(prefix):
                rel = url.removeprefix(prefix).lstrip("/")
                local = (self.results_dir / rel).resolve()
                if not local.exists():
                    volume.reload()
                if local.exists() and local.is_file():
                    return local.read_bytes()
            return download_garment_bytes(url)

        return build_local_fastapi_app(
            engine=self.engine,
            uploader=self.uploader,
            worker_token=self.worker_token,
            webhook_secret=self.webhook_secret,
            fetcher=_fetch_garment,
            results_dir=self.results_dir,
            volume_reloader=volume.reload if self.results_dir is not None else None,
        )
