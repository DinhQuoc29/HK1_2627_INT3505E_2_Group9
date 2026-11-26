"""Quản lý bộ 4 người mẫu chuẩn và ảnh mask tính sẵn (pre-computed masks).

Tính sẵn ảnh mask vùng `upper`, `lower`, `overall` 1 lần cho mỗi người mẫu giúp
bỏ qua bước OpenPose/DensePose/SCHP ở runtime -> giảm ~40% thời gian GPU mỗi ảnh.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

VALID_MANNEQUINS: tuple[str, ...] = (
    "female_party_01",
    "female_office_01",
    "male_formal_01",
    "male_casual_01",
)
VALID_CLOTH_TYPES: tuple[str, ...] = ("upper", "lower", "overall")
DEFAULT_CANVAS_SIZE: tuple[int, int] = (768, 1024)


@dataclass(frozen=True)
class MannequinBundle:
    mannequin_id: str
    base_image_path: Path
    mask_paths: dict[str, Path]


class MannequinStore:
    """Đọc ảnh người mẫu chuẩn và mask từ thư mục cục bộ hoặc Modal Volume (/assets/mannequins)."""

    def __init__(self, root_dir: Path):
        self.root_dir = Path(root_dir)

    def get(self, mannequin_id: str) -> MannequinBundle:
        mid = mannequin_id.strip().lower()
        if mid not in VALID_MANNEQUINS:
            raise KeyError(f"Mannequin '{mannequin_id}' không hợp lệ. Hỗ trợ: {', '.join(VALID_MANNEQUINS)}")
        base = self.root_dir / f"{mid}.png"
        if not base.exists():
            raise FileNotFoundError(
                f"Chưa tìm thấy ảnh người mẫu tại {base}. "
                "Upload bộ ảnh người mẫu + mask lên Volume trước khi chạy worker."
            )
        masks = {ct: self.root_dir / f"{mid}_mask_{ct}.png" for ct in VALID_CLOTH_TYPES}
        missing = [str(p) for p in masks.values() if not p.exists()]
        if missing:
            raise FileNotFoundError(f"Thiếu file mask tính sẵn cho {mid}: {', '.join(missing)}")
        return MannequinBundle(mannequin_id=mid, base_image_path=base, mask_paths=masks)

    def load_image_and_mask(self, mannequin_id: str, cloth_type: str) -> tuple[Image.Image, Image.Image]:
        ct = cloth_type.strip().lower()
        if ct not in VALID_CLOTH_TYPES:
            raise ValueError(f"cloth_type '{cloth_type}' phải thuộc {VALID_CLOTH_TYPES}")
        bundle = self.get(mannequin_id)
        person = Image.open(bundle.base_image_path).convert("RGB").resize(DEFAULT_CANVAS_SIZE, Image.Resampling.LANCZOS)
        mask = Image.open(bundle.mask_paths[ct]).convert("L").resize(DEFAULT_CANVAS_SIZE, Image.Resampling.NEAREST)
        return person, mask


def generate_placeholder_mannequins(output_dir: Path, *, size: tuple[int, int] = DEFAULT_CANVAS_SIZE) -> list[Path]:
    """Sinh bộ ảnh người mẫu + mask hình học tối giản để chạy kiểm thử end-to-end khi chưa có ảnh studio thật."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    w, h = size
    created: list[Path] = []
    for mid in VALID_MANNEQUINS:
        base_path = root / f"{mid}.png"
        person = Image.new("RGB", (w, h), (242, 240, 236))
        draw = ImageDraw.Draw(person)
        # Vẽ bóng silhouette trung tâm để dễ phân biệt khi kiểm thử
        draw.ellipse((w * 0.42, h * 0.06, w * 0.58, h * 0.18), fill=(210, 200, 192))
        draw.rounded_rectangle((w * 0.30, h * 0.20, w * 0.70, h * 0.54), radius=30, fill=(185, 192, 204))
        draw.rounded_rectangle((w * 0.33, h * 0.54, w * 0.67, h * 0.90), radius=20, fill=(165, 174, 188))
        person.save(base_path, format="PNG")
        created.append(base_path)

        regions = {
            "upper": (int(w * 0.28), int(h * 0.19), int(w * 0.72), int(h * 0.55)),
            "lower": (int(w * 0.30), int(h * 0.53), int(w * 0.70), int(h * 0.91)),
            "overall": (int(w * 0.28), int(h * 0.19), int(w * 0.72), int(h * 0.91)),
        }
        for ct, box in regions.items():
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rectangle(box, fill=255)
            mask_path = root / f"{mid}_mask_{ct}.png"
            mask.save(mask_path, format="PNG")
            created.append(mask_path)
    return created
