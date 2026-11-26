"""Phân loại slot mặc lên thân (CatVTON) vs phụ kiện (2D overlay) và tính hash cache chuẩn hóa.

Quy tắc cốt lõi để tiết kiệm chi phí GPU:
- Chỉ quần/áo/váy (WEARABLE_SLOTS) được đưa vào `bundle_hash` và gửi sang CatVTON.
- Túi xách, giày, balo, phụ kiện (ACCESSORY_SLOTS) KHÔNG nằm trong hash và hiển thị dạng thẻ 2D cạnh ảnh người mẫu.
- Sắp xếp chuẩn theo `(region, slot, product_id)` để đổi thứ tự gửi lên vẫn trùng 100% cache.
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Iterable, Mapping

HASH_SCHEMA_VERSION = "v1"

# Khớp bộ 25 slot của package ml/recommendation (fashion_reco.schemas) + 3 vùng tổng quát của CatVTON.
UPPER_SLOTS: frozenset[str] = frozenset({
    "upper_body",
    "men_shirts",
    "men_tshirts",
    "men_polos",
    "men_blazers",
    "men_jackets",
    "men_sweaters",
    "men_linen_shirts",
    "women_blouses",
    "women_shirts",
    "women_tshirts",
    "women_blazers",
    "women_jackets",
})

LOWER_SLOTS: frozenset[str] = frozenset({
    "lower_body",
    "men_trousers",
    "men_jeans",
    "men_shorts",
    "men_khaki",
    "women_skirts",
    "women_trousers",
    "women_jeans",
})

OVERALL_SLOTS: frozenset[str] = frozenset({
    "overall",
    "dresses",
    "women_dresses",
    "women_party_dresses",
    "women_maxi_dresses",
    "women_office_dresses",
    "men_suits",
})

WEARABLE_SLOTS: frozenset[str] = UPPER_SLOTS | LOWER_SLOTS | OVERALL_SLOTS

ACCESSORY_SLOTS: frozenset[str] = frozenset({
    "women_bags",
    "men_bags",
    "women_shoes",
    "men_shoes",
    "backpacks_suitcases",
    "fashion_accessories",
})

ALL_SUPPORTED_SLOTS: frozenset[str] = WEARABLE_SLOTS | ACCESSORY_SLOTS


def catvton_cloth_type(slot: str) -> str | None:
    """Ánh xạ slot thời trang sang cloth_type của CatVTON (`upper`, `lower`, `overall`)."""
    normalized = slot.strip().lower()
    if normalized in OVERALL_SLOTS:
        return "overall"
    if normalized in UPPER_SLOTS:
        return "upper"
    if normalized in LOWER_SLOTS:
        return "lower"
    return None


def is_wearable_slot(slot: str) -> bool:
    return slot.strip().lower() in WEARABLE_SLOTS


def split_items(items: Iterable[Mapping[str, object]]) -> tuple[list[dict], list[dict]]:
    """Tách danh sách món thành `(wearable_items, accessory_items)` và khử trùng lặp theo `(slot, product_id)`."""
    wearable: list[dict] = []
    accessories: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw in items:
        slot = str(raw["slot"]).strip().lower()
        pid = str(uuid.UUID(str(raw["product_id"])))
        key = (slot, pid)
        if key in seen:
            continue
        seen.add(key)
        entry = {"slot": slot, "product_id": pid}
        if is_wearable_slot(slot):
            entry["cloth_type"] = catvton_cloth_type(slot)
            wearable.append(entry)
        else:
            accessories.append(entry)
    wearable.sort(key=lambda x: (str(x["cloth_type"]), x["slot"], x["product_id"]))
    accessories.sort(key=lambda x: (x["slot"], x["product_id"]))
    return wearable, accessories


def compute_bundle_hash(mannequin_id: str, wearable_items: Iterable[Mapping[str, object]]) -> str:
    """Tính SHA-256 chuẩn hóa cho tổ hợp (người mẫu + các món mặc lên thân)."""
    canonical_parts = sorted(
        f"{catvton_cloth_type(str(item['slot']))}:{str(item['slot']).strip().lower()}:{uuid.UUID(str(item['product_id']))}"
        for item in wearable_items
        if is_wearable_slot(str(item["slot"]))
    )
    if not canonical_parts:
        raise ValueError("Cần ít nhất một món mặc lên thân để tính bundle_hash.")
    payload = f"{HASH_SCHEMA_VERSION}|{mannequin_id.strip().lower()}|" + ",".join(canonical_parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
