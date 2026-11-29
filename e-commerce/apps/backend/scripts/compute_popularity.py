"""Tính lại danh sách Phổ biến (product_daily_stats -> product_popularity).

    cd apps/backend
    .venv/bin/python scripts/compute_popularity.py              # chạy một lần
    .venv/bin/python scripts/compute_popularity.py --every 15   # chạy mãi, 15 phút một lần (để cạnh backend)

Windows: thay .venv/bin/python bằng .venv\\Scripts\\python. Công thức ở src/discovery/popular/scoring.py.
"""
import argparse
import pathlib
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from db import engine  # noqa: E402
from discovery.popular import scoring  # noqa: E402


def run_once(days: int) -> None:
    started = time.perf_counter()
    with engine.begin() as conn:
        result = scoring.refresh(conn, datetime.now(timezone.utc), days)
    took = (time.perf_counter() - started) * 1000
    print(f"[{result.computed_at:%Y-%m-%d %H:%M:%S}Z] {result.stat_rows} dòng thống kê ngày, "
          f"{result.scored_products} sản phẩm có điểm ({took:.0f} ms)", flush=True)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(description="Tính lại danh sách Phổ biến.")
    ap.add_argument("--every", type=float, metavar="PHÚT", help="lặp lại sau mỗi PHÚT phút")
    ap.add_argument("--days", type=int, default=scoring.WINDOW_DAYS,
                    help="số ngày thống kê tính lại (mặc định cả cửa sổ 30 ngày)")
    args = ap.parse_args()
    while True:
        try:
            run_once(args.days)
        except Exception as exc:          # job lỗi một lần thì giữ bản cũ, lần sau chạy lại
            print(f"Lỗi khi tính Popular: {exc!r}", file=sys.stderr, flush=True)
            if not args.every:
                raise
        if not args.every:
            return
        time.sleep(args.every * 60)


if __name__ == "__main__":
    main()
