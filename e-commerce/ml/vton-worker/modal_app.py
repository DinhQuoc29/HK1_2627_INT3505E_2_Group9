"""Modal Serverless GPU Worker cho CatVTON (GPU L4, scale-to-zero sau 60s, ~$0.001/ảnh).

Deploy:
    modal deploy modal_app.py

Upload bộ ảnh người mẫu chuẩn + mask lên Volume:
    modal volume put catvton-weights-and-mannequins ./mannequins /mannequins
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
        "huggingface_hub>=0.25",
        "fastapi[standard]>=0.115",
        "pydantic>=2.7",
        "httpx>=0.27",
        "boto3>=1.35",
        "Pillow>=10.4",
    )
    .run_commands(
        f"git clone --depth 1 https://github.com/Zheng-Chong/CatVTON.git {CATVTON_REPO}"
    )
    .add_local_file("mannequin_store.py", remote_path="/root/mannequin_store.py")
    .add_local_file("r2_uploader.py", remote_path="/root/r2_uploader.py")
    .add_local_file("catvton_engine.py", remote_path="/root/catvton_engine.py")
    .add_local_file("worker_core.py", remote_path="/root/worker_core.py")
)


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

        hf_cache = Path(ASSETS_MOUNT) / "hf-cache"
        hf_cache.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(hf_cache)

        base_ckpt = snapshot_download(
            repo_id="booksforcharlie/stable-diffusion-inpainting",
            cache_dir=str(hf_cache),
        )
        attn_ckpt = snapshot_download(
            repo_id="zhengchong/CatVTON",
            cache_dir=str(hf_cache),
        )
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
        self.uploader = CloudflareR2ResultUploader(
            endpoint_url=os.environ["R2_ENDPOINT_URL"],
            bucket=os.environ["R2_BUCKET"],
            access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
            public_base_url=os.environ["R2_PUBLIC_BASE_URL"],
        )

    @modal.asgi_app()
    def web_app(self):
        """Phơi trực tiếp FastAPI app (/healthz và POST /render) dùng chung với worker_core.py."""
        from worker_core import build_local_fastapi_app

        return build_local_fastapi_app(
            engine=self.engine,
            uploader=self.uploader,
            worker_token=self.worker_token,
            webhook_secret=self.webhook_secret,
        )
