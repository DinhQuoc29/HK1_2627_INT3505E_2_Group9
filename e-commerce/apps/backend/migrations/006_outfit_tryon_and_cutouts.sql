-- Ảnh tách nền PNG 1 lần (product_cutout_assets), cache toàn cục ảnh AI Try-On
-- (tryon_bundle_cache) và hàng đợi + quota theo user (tryon_jobs).
-- Chạy được nhiều lần (idempotent). DB tạo mới chạy 001..006 theo thứ tự tên file.

BEGIN;

-- 1. Lưu ảnh PNG tách nền 1 lần cho mỗi sản phẩm (dùng cho bảng phối 2D ở client = $0).
CREATE TABLE IF NOT EXISTS product_cutout_assets (
    product_id UUID PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    source_image_hash CHAR(64) NOT NULL,
    cutout_r2_key VARCHAR(255) NOT NULL,
    cutout_url VARCHAR(500) NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'failed')),
    error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_product_cutout_assets_status
    ON product_cutout_assets (status, updated_at DESC);

-- 2. Cache toàn cục ảnh AI Try-On theo SHA-256 của (mannequin_id + sorted wearable product_ids).
-- Phụ kiện (túi, giày, balo...) không nằm trong hash để tăng tỷ lệ trùng cache ($0 cho lượt xem trùng).
CREATE TABLE IF NOT EXISTS tryon_bundle_cache (
    bundle_hash CHAR(64) PRIMARY KEY,
    mannequin_id VARCHAR(64) NOT NULL,
    garment_items JSONB NOT NULL,
    result_r2_key VARCHAR(255) NOT NULL,
    result_url VARCHAR(500) NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1 CHECK (hit_count >= 1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_hit_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_tryon_bundle_cache_mannequin_hits
    ON tryon_bundle_cache (mannequin_id, hit_count DESC);

-- 3. Lịch sử job bất đồng bộ & kiểm soát quota GPU theo user mỗi ngày.
CREATE TABLE IF NOT EXISTS tryon_jobs (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    bundle_hash CHAR(64) NOT NULL,
    mannequin_id VARCHAR(64) NOT NULL,
    garment_items JSONB NOT NULL,
    accessory_items JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    cache_hit BOOLEAN NOT NULL DEFAULT FALSE,
    result_url VARCHAR(500),
    error_code VARCHAR(64),
    error_detail VARCHAR(500),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT ck_tryon_jobs_completed_result CHECK (
        status <> 'completed' OR (result_url IS NOT NULL AND completed_at IS NOT NULL)
    ),
    CONSTRAINT ck_tryon_jobs_failed_completed CHECK (
        status <> 'failed' OR completed_at IS NOT NULL
    )
);
-- Chỉ đếm vào quota ngày những lượt thật sự gọi GPU (cache_hit = false) và không bị lỗi hệ thống.
CREATE INDEX IF NOT EXISTS ix_tryon_jobs_user_quota
    ON tryon_jobs (user_id, created_at DESC)
    WHERE cache_hit = FALSE AND status <> 'failed';
CREATE INDEX IF NOT EXISTS ix_tryon_jobs_user_created
    ON tryon_jobs (user_id, created_at DESC, id DESC);

COMMIT;
