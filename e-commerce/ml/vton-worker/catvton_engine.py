"""Engine suy luận CatVTON (FP16) dùng chung cho Modal Serverless GPU và Colab T4.

Hỗ trợ:
- 1 pass `overall` cho váy liền / bộ suit.
- Ghép tuần tự `upper` -> `lower` ngay trong 1 lần gọi GPU (không tốn thêm cold-start).
- Nén kết quả ra WebP (nhẹ hơn PNG ~70%) để lưu trên Cloudflare R2.
- `StubCatVTONEngine` chạy trên CPU để unit test & dry-run không cần GPU.
"""
from __future__ import annotations

import io
import logging
import sys
from pathlib import Path
from typing import Protocol, Sequence

from PIL import Image, ImageFilter

from mannequin_store import DEFAULT_CANVAS_SIZE, MannequinStore

log = logging.getLogger("vton.engine")

# Thứ tự mặc lên người mẫu: váy/suit liền (overall) ưu tiên, nếu tách rời thì mặc áo (upper) trước rồi quần/váy (lower).
_PASS_PRIORITY = {"overall": 0, "upper": 1, "lower": 2}


class TryOnEngine(Protocol):
    def render_outfit_webp(
        self,
        *,
        mannequin_id: str,
        garments: Sequence[tuple[str, bytes]],
        seed: int = 42,
    ) -> bytes: ...


def _encode_webp(img: Image.Image, *, quality: int = 88) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="WEBP", quality=quality, method=4)
    return buf.getvalue()


def _order_garments(garments: Sequence[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    ordered = sorted(garments, key=lambda pair: _PASS_PRIORITY.get(pair[0], 99))
    # Nếu có `overall` (váy liền / suit), chỉ cần 1 pass toàn thân để tránh đè chồng bất hợp lý.
    overalls = [g for g in ordered if g[0] == "overall"]
    if overalls:
        return [overalls[0]]
    # Giới hạn tối đa 1 upper + 1 lower trong một lượt render.
    chosen: list[tuple[str, bytes]] = []
    seen_types: set[str] = set()
    for ct, raw in ordered:
        if ct in ("upper", "lower") and ct not in seen_types:
            seen_types.add(ct)
            chosen.append((ct, raw))
    if not chosen:
        raise ValueError("Không có món hợp lệ (upper/lower/overall) để render CatVTON.")
    return chosen


def _resize_garment(garment_bytes: bytes, size: tuple[int, int] = DEFAULT_CANVAS_SIZE) -> Image.Image:
    """Đưa ảnh món đồ về nền trắng chuẩn 768x1024 (giữ đúng tỷ lệ, không méo form)."""
    with Image.open(io.BytesIO(garment_bytes)) as src:
        rgba = src.convert("RGBA")
        canvas = Image.new("RGBA", size, (255, 255, 255, 255))
        rgba.thumbnail(size, Image.Resampling.LANCZOS)
        ox = (size[0] - rgba.width) // 2
        oy = (size[1] - rgba.height) // 2
        canvas.paste(rgba, (ox, oy), rgba)
        return canvas.convert("RGB")


class CatVTONEngine:
    """Wrapper chính thức cho `zhengchong/CatVTON` chạy FP16 trên GPU L4 / T4 (~6-8GB VRAM)."""

    def __init__(
        self,
        *,
        mannequin_store: MannequinStore,
        catvton_repo_dir: Path,
        base_model_path: str = "booksforcharlie/stable-diffusion-inpainting",
        attn_ckpt_path: str = "zhengchong/CatVTON",
        num_inference_steps: int = 30,
        guidance_scale: float = 2.5,
        device: str = "cuda",
    ):
        self._store = mannequin_store
        self._steps = num_inference_steps
        self._guidance = guidance_scale
        self._device = device

        if str(catvton_repo_dir) not in sys.path:
            sys.path.insert(0, str(catvton_repo_dir))

        import torch  # type: ignore[import-not-found]
        from model.pipeline import CatVTONPipeline  # type: ignore[import-not-found]

        weight_dtype = torch.float16 if device.startswith("cuda") else torch.float32
        self._torch = torch
        self._pipeline = CatVTONPipeline(
            base_ckpt=base_model_path,
            attn_ckpt=attn_ckpt_path,
            attn_ckpt_version="mix",
            weight_dtype=weight_dtype,
            skip_safety_check=True,
            use_tf32=device.startswith("cuda"),
            device=device,
        )
        log.info("catvton_loaded device=%s steps=%d", device, num_inference_steps)

    def render_outfit_webp(
        self,
        *,
        mannequin_id: str,
        garments: Sequence[tuple[str, bytes]],
        seed: int = 42,
    ) -> bytes:
        passes = _order_garments(garments)
        current_person: Image.Image | None = None
        for cloth_type, garment_bytes in passes:
            base_person, mask = self._store.load_image_and_mask(mannequin_id, cloth_type)
            person_in = current_person if current_person is not None else base_person
            cloth_img = _resize_garment(garment_bytes, DEFAULT_CANVAS_SIZE)
            generator = self._torch.Generator(device=self._device).manual_seed(seed)
            result_list = self._pipeline(
                image=person_in,
                condition_image=cloth_img,
                mask=mask,
                num_inference_steps=self._steps,
                guidance_scale=self._guidance,
                height=DEFAULT_CANVAS_SIZE[1],
                width=DEFAULT_CANVAS_SIZE[0],
                generator=generator,
            )
            soft_mask = mask.convert("L").resize(person_in.size, Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(4))
            gen_rgb = result_list[0].convert("RGB").resize(person_in.size, Image.Resampling.LANCZOS)
            current_person = Image.composite(gen_rgb, person_in.convert("RGB"), soft_mask)
        assert current_person is not None
        return _encode_webp(current_person)


class StubCatVTONEngine:
    """Engine CPU gọn nhẹ dùng cho unit test & demo không có GPU: dán món đồ vào đúng vùng mask của người mẫu."""

    def __init__(self, mannequin_store: MannequinStore):
        self._store = mannequin_store

    def render_outfit_webp(
        self,
        *,
        mannequin_id: str,
        garments: Sequence[tuple[str, bytes]],
        seed: int = 42,
    ) -> bytes:
        passes = _order_garments(garments)
        canvas: Image.Image | None = None
        for cloth_type, garment_bytes in passes:
            base_person, mask = self._store.load_image_and_mask(mannequin_id, cloth_type)
            if canvas is None:
                canvas = base_person.copy()
            bbox = mask.getbbox()
            if bbox is None:
                continue
            with Image.open(io.BytesIO(garment_bytes)) as g_img:
                g_rgb = g_img.convert("RGB").resize((bbox[2] - bbox[0], bbox[3] - bbox[1]), Image.Resampling.LANCZOS)
                canvas.paste(g_rgb, (bbox[0], bbox[1]))
        assert canvas is not None
        return _encode_webp(canvas)
