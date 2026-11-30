# Phòng phối đồ 2D & Mặc thử AI (Virtual Try-On)

Tài liệu kỹ thuật cho tính năng phối đồ theo ngân sách trực tiếp trên trình duyệt (**\$0**) kết hợp mặc thử AI bằng **CatVTON** chạy trên **Modal Serverless GPU L4**.

---

## 1. Kiến trúc 5 lớp tối ưu chi phí

```text
[Người dùng đổi đồ thoải mái trên Web]
        │
        ▼ (0ms, $0 — chạy hoàn toàn ở trình duyệt)
┌──────────────────────────────────────────────────────────┐
│  1. Bảng phối 2D: Lookbook PNG (mặc định) + Ma-nơ-canh   │
│     • Ảnh PNG tách nền 1 lần (ml/cutout-pipeline)        │
│     • Áo/váy căn tâm cổ/vai (topAnchorX), túi đeo tay,   │
│       giày mang trực tiếp lên 2 bàn chân                 │
└──────────────────────────────────────────────────────────┘
        │  Chỉ gọi server khi người dùng bấm "Mặc thử AI"
        ▼
┌──────────────────────────────────────────────────────────┐
│  2. Backend Try-On (/api/v1/tryon/jobs)                  │
│     • Chuẩn hóa bundle_hash = SHA-256(mannequin + đồ     │
│       mặc thân), bỏ qua phụ kiện (túi/giày)              │
│     • Cache HIT → trả ảnh ngay ($0, không trừ lượt)      │
│     • Cache MISS → kiểm tra quota (5 lượt/ngày/user)     │
│     • Lỗi GPU → fallback về 2D & hoàn lượt tự động       │
└──────────────────────────────────────────────────────────┘
        │  Chỉ chạy GPU khi Cache MISS
        ▼
┌──────────────────────────────────────────────────────────┐
│  3. Modal Serverless GPU L4 (ml/vton-worker)             │
│     • Pre-computed SegFormer masks trên Modal Volume     │
│     • CatVTON FP16 (mix-48k-1024, skip_safety_check)     │
│     • Nén WebP (~20 KB) → R2 hoặc Modal Volume + local   │
│     • Tự tắt về $0 sau 60 giây nhàn rỗi                  │
└──────────────────────────────────────────────────────────┘
```

---

## 2. Cây thư mục module Virtual Try-On

```text
├── apps/backend/
│   ├── migrations/006_outfit_tryon_and_cutouts.sql   # 3 bảng: cutouts, bundle cache, jobs
│   ├── scripts/seed_tryon_demo.py                    # Seed tài khoản + 24 SP Tiki mẫu
│   ├── src/common/r2_storage.py                      # Client Cloudflare R2 ($0 egress)
│   └── src/tryon/
│       ├── hasher.py                                 # SHA-256 bundle_hash (bỏ phụ kiện)
│       ├── mannequins.py                             # 4 người mẫu chuẩn (2 nữ, 2 nam)
│       ├── model.py / schema.py / repository.py      # ORM, Pydantic, truy vấn DB
│       ├── vton_client.py                            # HTTP client gọi Modal + fallback
│       ├── service.py                                # Cache-first, quota, local WebP mirror
│       └── routes.py                                 # Endpoint /api/v1/tryon/*
│
├── apps/web/
│   ├── public/cutouts/                               # 22 PNG tách nền Tiki + 5 đôi giày mang chân
│   ├── public/mannequins/                            # Ảnh ma-nơ-canh studio 3:4
│   └── src/buyer/outfit-studio/
│       ├── OutfitStudioPage.tsx                      # Trang /outfit-studio + thanh ngân sách live
│       ├── OutfitCanvas2D.tsx                        # Tab Lookbook PNG / Ma-nơ-canh 2D / Ảnh AI
│       ├── SlotCarousel.tsx                          # Chọn món theo slot + đánh dấu "Đã có sẵn"
│       ├── TryOnPanel.tsx                            # Chọn người mẫu AI + quota + cổng đăng nhập
│       ├── useOutfitTryOn.ts                         # State 2D + gọi/poll API AI Try-On
│       └── catalogPresets.ts                         # 3 kịch bản (Ăn cưới Nữ, Công sở Nữ/Nam)
│
└── ml/
    ├── cutout-pipeline/                              # Tách nền PNG 1 lần (rembg + lọc nhiễu + topAnchorX)
    └── vton-worker/                                  # CatVTON GPU L4 trên Modal + SegFormer masks
        ├── modal_app.py                              # App Modal (GPU L4, Volume, no-R2 fallback)
        ├── catvton_engine.py                         # Wrapper CatVTON FP16 + Stub CPU để test
        ├── worker_core.py                            # FastAPI contract /healthz, /render, /results
        ├── mannequin_store.py                        # Quản lý 4 người mẫu + 12 mask tính sẵn
        └── assets/models/                            # Ảnh người mẫu studio thật (768×1024)
```

---

## 3. API Endpoints (`/api/v1`)

| Method | Endpoint | Auth | Mô tả |
|---|---|---|---|
| `GET` | `/tryon/mannequins` | Công khai | Danh sách 4 người mẫu chuẩn |
| `GET` | `/tryon/cutouts?product_ids=...` | Công khai | Lấy hàng loạt URL ảnh PNG tách nền cho 2D |
| `GET` | `/tryon/quota` | Đăng nhập | Xem hạn mức lượt mặc thử AI còn lại trong ngày |
| `POST` | `/tryon/jobs` | Đăng nhập | Tạo lượt mặc thử AI (`200` nếu cache hit, `202` nếu queued, `429` nếu hết lượt) |
| `GET` | `/tryon/jobs/{job_id}` | Đăng nhập | Kiểm tra trạng thái & lấy `result_url` của job |
| `GET` | `/tryon/results/{bundle_hash}.webp` | Công khai | Phục vụ bản sao WebP cục bộ (dev khi chưa dùng R2) |
| `POST` | `/tryon/internal/callback` | Webhook Secret | Nhận kết quả bất đồng bộ từ GPU worker |

## 4. Cơ sở dữ liệu (Migration `006`)
- `product_cutout_assets`: lưu URL PNG tách nền theo `product_id` + `source_image_hash` (chống tách nền lặp lại).
- `tryon_bundle_cache`: cache toàn cục theo `bundle_hash` (`CHAR(64)`) + `hit_count` — mọi user chọn cùng bộ đều nhận lại ảnh cũ miễn phí.
- `tryon_jobs`: lịch sử yêu cầu theo `user_id`, dùng để đếm quota ngày (chỉ tính job `cache_hit = false` và không lỗi).

---

## 5. Deploy CatVTON lên Modal Free (\$30/tháng miễn phí)

```powershell
cd e-commerce/ml/vton-worker
pip install modal
modal setup

# 1. Tạo secret & volume (chạy được ngay không cần Cloudflare R2)
modal secret create tryon-secrets --force `
  TRYON_WORKER_TOKEN="<token-bi-mat>" `
  TRYON_WEBHOOK_SECRET="<webhook-secret>" `
  TRYON_PUBLIC_BASE_URL="https://<workspace>--ecommerce-catvton-worker-catvtonservice-web-app.us-east.modal.run"

modal volume create catvton-weights-and-mannequins
modal volume put --force catvton-weights-and-mannequins ./mannequins /mannequins

# 2. Sinh sẵn 12 mask SegFormer + pre-cache trọng số CatVTON (mix-48k-1024)
modal run modal_app.py::prepare_mannequin_masks

# 3. Deploy endpoint HTTPS GPU L4 (scale-to-zero sau 60s)
modal deploy modal_app.py
```

Sau khi deploy, dán URL nhận được vào `TRYON_WORKER_URL` trong `e-commerce/.env`.

### Benchmark thực tế (Modal NVIDIA L4, FP16, 30 steps)
- **Cold start (nạp trọng số từ Volume):** ~21 giây
- **Render 1-pass (váy liền `overall`):** ~20 giây · dung lượng WebP ~22 KB
- **Render 2-pass (áo `upper` → quần `lower`):** ~36 giây · dung lượng WebP ~19 KB
- **Cache hit:** ~2 ms (trả từ local/R2, **\$0 GPU**)

---

## 6. Chạy thử local & kiểm thử

```powershell
# 1. Bật Postgres & seed tài khoản mẫu + 24 SP Tiki
cd e-commerce
docker compose up -d --wait db
apps/backend/.venv/Scripts/python apps/backend/scripts/seed_tryon_demo.py

# 2. Chạy Backend (port 5000) & Frontend (port 5173)
cd apps/backend/src && ../.venv/Scripts/uvicorn app:create_app --factory --host 127.0.0.1 --port 5000
cd apps/web && npm run dev -- --host 127.0.0.1 --port 5173
```

- **Đăng nhập:** `http://127.0.0.1:5173/login` (`demo.buyer@example.com` / `Demo12345`)
- **Phòng phối đồ 2D & Mặc thử AI:** `http://127.0.0.1:5173/outfit-studio`

```powershell
# Chạy toàn bộ test phần Virtual Try-On
apps/backend/.venv/Scripts/python -m pytest apps/backend/tests/test_tryon_service.py apps/backend/tests/test_openapi_contract.py ml/cutout-pipeline/tests/ ml/vton-worker/tests/ -v
cd apps/web && npm run typecheck && npx vitest run src/buyer/outfit-studio/__tests__/outfitStudio.test.tsx
```
