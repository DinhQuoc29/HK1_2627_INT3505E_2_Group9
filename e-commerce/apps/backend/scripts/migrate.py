"""Áp migration SQL theo thứ tự và ghi lại phiên bản đã chạy (bảng schema_migrations).

    cd apps/backend
    .venv/bin/python scripts/migrate.py                 # áp các migration còn thiếu vào DATABASE_URL
    .venv/bin/python scripts/migrate.py --status        # xem migration nào đã/chưa áp
    .venv/bin/python scripts/migrate.py --reset         # XÓA toàn bộ dữ liệu rồi áp lại từ đầu (chỉ DB local)
    .venv/bin/python scripts/migrate.py --database-url postgresql://.../ecommerce_test --create-db

Quy ước:
- Mỗi file migrations/NNN_ten.sql chạy đúng một lần, trong một transaction.
- Migration mới (từ 005) phải chạy lại được (IF NOT EXISTS / ON CONFLICT DO NOTHING), vì DB tạo bằng
  docker compose đã tự chạy mọi file *.sql lúc khởi tạo volume mà chưa ghi schema_migrations.
- DB cũ (đã có bảng users nhưng chưa có schema_migrations) được đánh dấu sẵn 001–004 là đã áp
  (các file này không chạy lại được), các file sau được áp lại một cách an toàn.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys
from urllib.parse import urlparse, urlunparse

import psycopg
from dotenv import find_dotenv, load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "migrations"
LEGACY_BASELINE = ("001", "002", "003", "004")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "postgres"}


def plain_url(url: str) -> str:
    """psycopg không hiểu tiền tố của SQLAlchemy."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def migration_files() -> list[pathlib.Path]:
    return sorted(p for p in MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))


def version_of(path: pathlib.Path) -> str:
    return path.name[:3]


def create_database_if_missing(url: str) -> None:
    parsed = urlparse(url)
    name = parsed.path.lstrip("/")
    admin_url = urlunparse(parsed._replace(path="/postgres"))
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{name}"')
            print(f"Đã tạo database {name}")


def ensure_local(url: str) -> None:
    host = urlparse(url).hostname
    if host not in LOCAL_HOSTS:
        sys.exit(f"Từ chối --reset: DATABASE_URL trỏ tới {host!r}, chỉ cho phép DB local.")


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")
    conn.commit()
    print("Đã xóa toàn bộ schema public")


def applied_versions(conn: psycopg.Connection) -> set[str]:
    created = conn.execute("SELECT to_regclass('public.schema_migrations') IS NULL").fetchone()[0]
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""")
    if created:
        legacy = conn.execute("SELECT to_regclass('public.users') IS NOT NULL").fetchone()[0]
        if legacy:
            for path in migration_files():
                if version_of(path) in LEGACY_BASELINE:
                    conn.execute("INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
                                 (version_of(path), path.name))
            print("DB có sẵn schema: đánh dấu 001–004 là đã áp")
    conn.commit()
    return {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}


def apply_pending(conn: psycopg.Connection) -> int:
    done = applied_versions(conn)
    count = 0
    for path in migration_files():
        if version_of(path) in done:
            continue
        sql = path.read_text(encoding="utf-8")
        # Các file tự có BEGIN/COMMIT; chạy nguyên khối rồi ghi phiên bản trong cùng kết nối.
        conn.execute(sql)
        conn.execute("INSERT INTO schema_migrations (version, name) VALUES (%s, %s)", (version_of(path), path.name))
        conn.commit()
        print(f"  áp {path.name}")
        count += 1
    return count


def migrate(url: str, *, reset: bool = False, create_db: bool = False, quiet: bool = False) -> int:
    url = plain_url(url)
    if create_db:
        create_database_if_missing(url)
    if reset:
        ensure_local(url)
    with psycopg.connect(url) as conn:
        if reset:
            reset_schema(conn)
        count = apply_pending(conn)
    if not quiet:
        print(f"Xong: {count} migration mới" if count else "Schema đã ở phiên bản mới nhất")
    return count


def status(url: str) -> None:
    with psycopg.connect(plain_url(url)) as conn:
        done = applied_versions(conn)
    for path in migration_files():
        print(f"{'[x]' if version_of(path) in done else '[ ]'} {path.name}")


def main() -> None:
    load_dotenv(find_dotenv())
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    ap.add_argument("--reset", action="store_true", help="xóa toàn bộ dữ liệu rồi áp lại (chỉ DB local)")
    ap.add_argument("--create-db", action="store_true", help="tạo database nếu chưa có")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    if not args.database_url:
        sys.exit("Thiếu DATABASE_URL")
    if args.status:
        status(args.database_url)
    else:
        migrate(args.database_url, reset=args.reset, create_db=args.create_db)


if __name__ == "__main__":
    main()
