"""Danh mục cố định 4 người mẫu chuẩn của sàn.

Cố định số lượng người mẫu giúp tính sẵn DensePose/mask 1 lần trên worker CatVTON
và tối đa hóa tỷ lệ trùng cache trên Cloudflare R2 ($0 cho lượt xem lại).
"""
from __future__ import annotations

from dataclasses import dataclass

from common.r2_storage import ObjectStorage, mannequin_key


@dataclass(frozen=True)
class MannequinSpec:
    id: str
    name: str
    gender: str  # "female" | "male"
    style: str   # "party" | "office" | "formal" | "casual"


MANNEQUINS: tuple[MannequinSpec, ...] = (
    MannequinSpec(id="female_party_01", name="Nữ — Dự tiệc / Thanh lịch", gender="female", style="party"),
    MannequinSpec(id="female_office_01", name="Nữ — Công sở / Dạo phố", gender="female", style="office"),
    MannequinSpec(id="male_formal_01", name="Nam — Lịch sự / Công sở", gender="male", style="formal"),
    MannequinSpec(id="male_casual_01", name="Nam — Năng động / Thường ngày", gender="male", style="casual"),
)

MANNEQUIN_BY_ID: dict[str, MannequinSpec] = {m.id: m for m in MANNEQUINS}


def get_mannequin(mannequin_id: str) -> MannequinSpec | None:
    return MANNEQUIN_BY_ID.get(mannequin_id)


def list_mannequins_with_urls(storage: ObjectStorage) -> list[dict]:
    return [
        {
            "id": m.id,
            "name": m.name,
            "gender": m.gender,
            "style": m.style,
            "preview_url": storage.public_url(mannequin_key(m.id, "preview")),
        }
        for m in MANNEQUINS
    ]
