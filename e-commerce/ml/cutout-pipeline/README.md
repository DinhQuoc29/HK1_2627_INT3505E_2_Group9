# Cutout Pipeline — Tách nền PNG 1 lần ($0 cho bảng phối 2D)

Pipeline chạy offline (1 lần khi nhập catalog Tiki hoặc chạy định kỳ đồng bộ với PostgreSQL) để tách nền sản phẩm bằng `rembg` (`u2net_cloth_seg` / `birefnet-general`), cắt sát viền trong suốt, nén PNG và tải lên Cloudflare R2 dưới prefix `cutouts/{product_id}.png`.

## Cài đặt
```powershell
cd e-commerce/ml/cutout-pipeline
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

## 1. Test cục bộ trên snapshot Tiki (chưa cần tài khoản R2)
```powershell
.\.venv\Scripts\python.exe batch_rembg.py `
  --source catalog `
  --catalog-json ../recommendation/artifacts/colab-15652/workspace/catalog.json `
  --slots women_dresses,women_bags,women_shoes `
  --limit 50 `
  --local-out ./out_assets `
  --manifest ./out_assets/cutout-manifest.jsonl
```

## 2. Đồng bộ trực tiếp PostgreSQL → Cloudflare R2 (Production)
Đặt các biến môi trường `DATABASE_URL`, `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_PUBLIC_BASE_URL`, sau đó chạy:
```powershell
.\.venv\Scripts\python.exe batch_rembg.py --source db --limit 500
```
Pipeline tự so sánh `source_image_hash` trong bảng `product_cutout_assets`: sản phẩm đã `ready` và chưa đổi ảnh gốc sẽ được bỏ qua hoàn toàn.
