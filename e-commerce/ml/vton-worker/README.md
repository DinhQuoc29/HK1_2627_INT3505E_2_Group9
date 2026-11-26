# CatVTON Serverless GPU Worker (Modal L4, scale-to-zero, ~$0.001/ảnh)

Worker độc lập thực thi bước mặc thử AI khi người dùng bấm nút **"Mặc thử AI"** trên giao diện. Tách riêng hoàn toàn khỏi Backend API để GPU tự tắt về **$0** sau 60 giây nhàn rỗi (`scaledown_window=60`).

## Kiến trúc tối ưu chi phí
1. **Pre-computed Mannequin Masks**: 4 người mẫu chuẩn (`female_party_01`, `female_office_01`, `male_formal_01`, `male_casual_01`) được tính sẵn ảnh mask `upper`, `lower`, `overall` 1 lần trên Modal Volume → tiết kiệm ~40% thời gian GPU mỗi request.
2. **FP16 + 30 steps trên NVIDIA L4**: ~2.5–3 giây/ảnh (~$0.001/ảnh). Modal tặng sẵn **$30/tháng miễn phí** cho tài khoản developer (~25.000 ảnh Try-On/tháng).
3. **WebP + Cloudflare R2**: Ảnh kết quả nén định dạng `.webp` (nhẹ hơn PNG ~70%) và upload thẳng lên R2 (`tryon/{bundle_hash}.webp`) với `Cache-Control: immutable` ($0 phí băng thông tải ra).

## Bước 1: Chuẩn bị 4 ảnh người mẫu chuẩn + mask
Trong thư mục `mannequins/`, đặt đủ 16 file (4 người mẫu × 4 file):
- `{id}.png` (768×1024, RGB)
- `{id}_mask_upper.png`, `{id}_mask_lower.png`, `{id}_mask_overall.png` (768×1024, ảnh xám trắng=255 vùng thay đồ, đen=0 vùng giữ nguyên)

*(Để tạo nhanh bộ placeholder test end-to-end trước khi chụp ảnh thật)*:
```powershell
python -c "from pathlib import Path; from mannequin_store import generate_placeholder_mannequins; generate_placeholder_mannequins(Path('mannequins'))"
```

## Bước 2: Deploy lên Modal (Production / Đồ án $0 với gói free $30/tháng)
```powershell
pip install modal
modal setup

# 1. Tạo secret chứa cấu hình R2 và token bảo vệ webhook
modal secret create tryon-secrets `
  TRYON_WORKER_TOKEN="<random-secret>" `
  TRYON_WEBHOOK_SECRET="<same-as-backend-TRYON_WEBHOOK_SECRET>" `
  R2_ENDPOINT_URL="https://<account-id>.r2.cloudflarestorage.com" `
  R2_BUCKET="ecommerce-fashion-assets" `
  R2_ACCESS_KEY_ID="..." `
  R2_SECRET_ACCESS_KEY="..." `
  R2_PUBLIC_BASE_URL="https://assets.yourdomain.com"

# 2. Đẩy 4 bộ người mẫu + mask lên Modal Volume 1 lần duy nhất
modal volume create catvton-weights-and-mannequins
modal volume put catvton-weights-and-mannequins ./mannequins /mannequins

# 3. Deploy worker -> lấy URL endpoint dán vào TRYON_WORKER_URL trong e-commerce/.env
modal deploy modal_app.py
```

## Bước 3: Nối vào Backend
Trong `e-commerce/.env`, điền:
```env
TRYON_WORKER_URL=https://<your-modal-app>--catvtonservice-web-app.modal.run/render
TRYON_WORKER_TOKEN=<random-secret>
TRYON_WEBHOOK_SECRET=<same-as-modal>
TRYON_DAILY_QUOTA=5
```
Khi chưa điền `TRYON_WORKER_URL`, Backend tự động chạy `DisabledVtonWorkerClient` và trả `fallback_to_2d: true` mà **không trừ quota** của người dùng.
