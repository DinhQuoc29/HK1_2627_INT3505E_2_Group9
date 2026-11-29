"""Phần dùng chung cho các script nạp dữ liệu mẫu (seed_catalog.py, simulate_activity.py).

Nguồn sản phẩm: bộ dữ liệu Tiki công khai tại https://github.com/phamkhoa18/tiki-data-analysis
(crawl 10/2026: 2.307 sản phẩm, 315 nhà bán, 35.632 đánh giá). Dữ liệu thuộc về Tiki và các nhà bán;
chỉ dùng làm dữ liệu mẫu cho đồ án, không đưa file dữ liệu lên repo.
"""
import csv
import pathlib
import re
import sys
import unicodedata
import uuid
from urllib.parse import urlparse

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR / "src"))

DATA_DIR = BACKEND_DIR / "seed_data" / "tiki"
DATASET_BASE = "https://raw.githubusercontent.com/phamkhoa18/tiki-data-analysis/main/dataset/"
DATASET_FILES = {                       # tên file cục bộ -> đường dẫn trong repo nguồn
    "products.csv": "tiki_products_clean_full.csv",
    "sellers.csv": "raw/tiki_sellers.csv",
    "reviews.csv": "raw/tiki_reviews.csv",
}

# UUID cố định theo id Tiki: chạy lại script không tạo bản trùng.
SEED_NS = uuid.UUID("6f1c2d4e-9a7b-4c3d-8e5f-1a2b3c4d5e6f")


def seed_uuid(kind: str, key) -> uuid.UUID:
    return uuid.uuid5(SEED_NS, f"{kind}:{key}")


def require_local_db() -> None:
    from db import DATABASE_URL
    host = urlparse(DATABASE_URL.replace("postgresql+psycopg", "postgresql")).hostname
    if host not in ("localhost", "127.0.0.1", "::1", "db"):    # "db": Postgres trong docker compose
        sys.exit(f"Từ chối: DATABASE_URL trỏ tới {host!r}, script này chỉ dành cho DB local.")


def utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):      # Windows: in được tiếng Việt
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass


# ---------------------------------------------------------------------------------------------------
# Tải và đọc bộ dữ liệu
# ---------------------------------------------------------------------------------------------------
def ensure_dataset(force: bool = False) -> None:
    import requests
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for local, remote in DATASET_FILES.items():
        path = DATA_DIR / local
        if path.exists() and not force:
            continue
        url = DATASET_BASE + remote
        print(f"Tải {url}")
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        path.write_bytes(r.content)
        print(f"  -> {path} ({len(r.content) / 1e6:.1f} MB)")


def read_csv(name: str) -> list[dict]:
    with open(DATA_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------------------------------
# Xếp danh mục Tiki (cấp lá) vào 12 danh mục cấp 2 của hệ thống (migration 005)
# ---------------------------------------------------------------------------------------------------
def fold(text: str) -> str:
    """Chữ thường, bỏ dấu (giống catalog.text.normalize_name)."""
    text = unicodedata.normalize("NFD", (text or "").lower().replace("đ", "d"))
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


# Không đưa vào sàn: mỹ phẩm, thực phẩm, y tế, thể thao, sản phẩm người lớn... (không thuộc 12 danh mục)
EXCLUDE = re.compile(
    r"bao cao su|boi tron|sinh ly|goi cam|cosplay|ve sinh phu nu|bang ve sinh|^sua (rua|tam|duong|dau|"
    r"chua uong|tiet|dac|huong)|^kem |serum|^son |^phan |mat na|tay (te bao|trang|long)|duong (am|toc|the)|"
    r"dau (goi|xa|olive|dau)|goi xa|khu mui|nhuom toc|keo xit|toner|tinh dau|cham soc|lam dep|massage|"
    r"collagen|vitamin|magie|^kem|^tao$|^nghe$|ho tro|bo mat|thuc pham an|mi an|^gao|^duong$|ca phe hoa tan|"
    r"dien giai|hat giong|phan bon|y te|bong, gac|que thu|nha khoa|ban chai|kem danh rang|nuoc suc|"
    r"yoga|gym|ta doi|xa don|hit dat|dung cu tap|the thao khac|bida|pickleball|kinh boi|phao boi|giay patin|"
    r"da ngoai|ngoai troi|dan mun|xa phong|xa bong|tong do|cat toc|cao rau|uon toc|say toc|ep, duoi toc|tia long|"
    r"nhip|guong trang diem|lugc|luoc|giay tham dau|khan giay|xit thom|chuom|dinh hinh|nut bit tai|"
    r"thiet bi khac|lam thon|can suc khoe|may tam nuoc|hang mua vu|con$|cac loai con|zippo|mo(i|i) lua|"
    r"may cat co|phu kien nhac cu|^o khoa|bao ve nha cua|ton giao|lu tram|bat huong|huong, nhang"
)

# (slug, regex) theo thứ tự ưu tiên: luật đầu tiên khớp được dùng.
RULES = [
    ("trang-tri-nha-cua", r"ke sach|ke/tu giay|noi that"),
    ("thiet-bi-am-thanh", r"tai nghe|\bloa\b|microphone|cap am thanh|may nghe nhac|radio"),
    ("may-tinh-va-phu-kien", r"chuot|ban phim|ban di chuot|lot chuot|laptop|hub |hub$|hdmi|vga|cap song song|"
                             r"cap tin hieu|cac loai cap khac|bo chuyen doi|ve sinh may tinh|may choi game"),
    ("dien-thoai-va-phu-kien", r"dien thoai|op lung|bao da|dan man hinh|mieng dan|cap sac|cap usb|day cap|"
                               r"adapter sac|cu sac|sac du phong|the nho|sim |may tinh bang|dong ho thong minh|"
                               r"cap dong ho|day deo thay the|gay tu suong|gia do|dinh vi|phu kien di dong|"
                               r"but cam ung|sua chua dien thoai|tui bao ve|tui dung phu kien|may doc sach"),
    ("van-phong-pham", r"but trinh chieu|van phong pham|so tay|bia ho so|kep giay"),
    ("dung-cu-hoc-tap", r"but bi|but chi|to mau - luyen chu|luyen chu|hop but|thuoc ke"),
    ("sach", r"sach|truyen|tieu thuyet|kien thuc|bach khoa|luyen thi|tieng hoa|tieng anh|giao trinh|ngu phap|"
             r"tu vung|van hoc|tac pham|lich su|triet hoc|tieu su|hoi ky|but ky|tu truyen|danh nhan|bai hoc|"
             r"nghe thuat song|tai chinh ca nhan|dau tu|ky nang|light novel|cam nang|linh vuc khac|tan van|"
             r"ehon|dao duc|han ngu|ielts|hsk"),
    ("do-gia-dung", r"phoi quan ao|gio dung quan ao|say quan ao|giat ui|quat|ban ui|ban la|hut bui|"
                    r"loc khong khi|tao am|suoi|lau nha|chổi|choi, cay lau|cay lan bui|o cam|cong tac|pin tieu|"
                    r"loc nuoc|loi loc|vot muoi|con trung|tui dung rac|gia, moc|moc treo|ke nha tam|phong tam|"
                    r"thong tac|khan tam|ao mua|ro$"),
    ("do-dung-nha-bep", r"\bnoi (com|ap|chien|lau|da nang|tiem|hap|le|nau)|^noi |bo noi|chao|bep |bep$|binh dun|sieu toc|giu nhiet|^ly |ly |binh dung nuoc|"
                        r"may xay|may ep|danh trung|may lam sua|pha ca phe|xay ca phe|thot|dao cac loai|muong|"
                        r"^to$|hop dung|hop com|khay com|hu, lo|nha bep|gang tay nau|khuon lam banh|pha che|"
                        r"dung cu bep|lo vi song|lo nuong|quanh|vat cam|dung cu xay|tui zip|hut chan khong|"
                        r"lam sua chua|coc nuoc|ly, coc|thuy tinh dung|dung thuc pham"),
    ("trang-tri-nha-cua", r"den |den$|trang tri|rem|man cua|cay gia|dong ho treo|nen thom|tham|goi gon|"
                          r"bo ga|decal|lo hoa|khan trai ban|ke trang tri|nem|chieu|phong ngu|tu giay|"
                          r"ke sach|ghe cac loai|ban ghe|noi that"),
    ("giay-dep", r"giay (cau long|da banh|the thao|sneaker|tay|cao got)|giay nam|giay nu|dep |dep$|sandal|guoc"),
    ("tui-va-phu-kien", r"tui xach|balo|^vi |vi da|that lung|kinh mat|^o - du|o - du|khan da nang|vo the thao|"
                        r"dong ho deo|trang suc|mu |non "),
    ("quan-ao", r"^ao|ao |quan |^quan|dam |^dam|vay|do bo|do ngu|bo quan ao|bo do|bikini|do boi|corset|"
                r"bralette|bo trang phuc|thoi trang|do mac nha|do lot|lien quan|yem|legging|jogger|short"),
]
_RULES = [(slug, re.compile(rx)) for slug, rx in RULES]


def map_category(tiki_category_name: str) -> str | None:
    """Trả về slug danh mục cấp 2 của hệ thống, hoặc None nếu bỏ sản phẩm."""
    name = fold(tiki_category_name).strip()
    if EXCLUDE.search(name):
        return None
    for slug, rx in _RULES:
        if rx.search(name):
            return slug
    return None


# Tỉnh của shop: nhà bán tập trung ở TP lớn như thực tế
PROVINCE_WEIGHTS = {"79": 34, "01": 30, "48": 6, "31": 5, "92": 4, "75": 4, "24": 3, "56": 3, "38": 2,
                    "40": 2, "46": 2, "22": 1, "19": 1, "37": 1, "68": 1, "91": 1}
