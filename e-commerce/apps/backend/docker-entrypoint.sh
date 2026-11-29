#!/bin/sh
# Áp migration còn thiếu rồi chạy API. Đặt RUN_MIGRATIONS=false nếu migration được chạy bởi job riêng.
set -e
if [ "${RUN_MIGRATIONS}" = "true" ]; then
  python scripts/migrate.py
fi
cd src
exec uvicorn app:create_app --factory --host 0.0.0.0 --port "${PORT}" --workers "${WEB_CONCURRENCY}" \
  --proxy-headers --forwarded-allow-ips="*" --no-access-log
