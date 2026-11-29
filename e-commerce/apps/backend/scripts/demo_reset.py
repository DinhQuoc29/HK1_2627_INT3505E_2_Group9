"""Dựng lại môi trường demo bằng một lệnh (T14: "dữ liệu mẫu có thể khôi phục").

    cd apps/backend
    .venv/bin/python scripts/demo_reset.py            # migrate + nạp dữ liệu (giữ dữ liệu đang có)
    .venv/bin/python scripts/demo_reset.py --wipe     # XÓA SẠCH DB local rồi dựng lại từ đầu (~2-3 phút)

Các bước: migrate → catalog Tiki (seed_catalog.py, tải CSV lần đầu) → giả lập 45 ngày hoạt động
(simulate_activity.py) → tính độ phổ biến (compute_popularity.py) → tài khoản demo 3 vai trò (seed_demo_accounts.py).
Chỉ chạy với DB local.
"""
import argparse
import os
import pathlib
import subprocess
import sys

from dotenv import find_dotenv, load_dotenv

HERE = pathlib.Path(__file__).resolve().parent


def run(*args: str) -> None:
    print(f"\n==> {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, *args], cwd=HERE.parent, check=True)


def main() -> None:
    load_dotenv(find_dotenv())
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wipe", action="store_true", help="xóa toàn bộ dữ liệu trước khi dựng lại")
    ap.add_argument("--skip-activity", action="store_true", help="bỏ bước giả lập hoạt động (nhanh hơn)")
    args = ap.parse_args()
    if not os.getenv("DATABASE_URL"):
        sys.exit("Thiếu DATABASE_URL (xem e-commerce/.env)")
    run("scripts/migrate.py", *(["--reset"] if args.wipe else []))
    run("scripts/seed_catalog.py")
    if not args.skip_activity:
        run("scripts/simulate_activity.py", *(["--reset"] if not args.wipe else []))
    run("scripts/compute_popularity.py")
    run("scripts/seed_demo_accounts.py")
    print("\nXong. Đăng nhập: admin@test.com / seller@test.com / buyer@test.com, mật khẩu 123456.")


if __name__ == "__main__":
    main()
