-- Use English category names in catalog text and product embeddings.
-- Match the original seed names so custom category names are preserved.
BEGIN;

UPDATE categories AS category
SET name = translation.english_name,
    updated_at = now()
FROM (VALUES
    ('dien-tu', 'Điện tử', 'Electronics'),
    ('thoi-trang', 'Thời trang', 'Fashion'),
    ('nha-cua-va-doi-song', 'Nhà cửa và đời sống', 'Home and Living'),
    ('sach-va-van-phong-pham', 'Sách và văn phòng phẩm', 'Books and Stationery'),
    ('dien-thoai-va-phu-kien', 'Điện thoại và phụ kiện', 'Phones and Accessories'),
    ('thiet-bi-am-thanh', 'Thiết bị âm thanh', 'Audio Equipment'),
    ('may-tinh-va-phu-kien', 'Máy tính và phụ kiện', 'Computers and Accessories'),
    ('quan-ao', 'Quần áo', 'Clothing'),
    ('giay-dep', 'Giày dép', 'Footwear'),
    ('tui-va-phu-kien', 'Túi và phụ kiện', 'Bags and Accessories'),
    ('do-dung-nha-bep', 'Đồ dùng nhà bếp', 'Kitchenware'),
    ('trang-tri-nha-cua', 'Trang trí nhà cửa', 'Home Decor'),
    ('do-gia-dung', 'Đồ gia dụng', 'Household Goods'),
    ('sach', 'Sách', 'Books'),
    ('dung-cu-hoc-tap', 'Dụng cụ học tập', 'School Supplies'),
    ('van-phong-pham', 'Văn phòng phẩm', 'Stationery')
) AS translation(slug, vietnamese_name, english_name)
WHERE category.slug = translation.slug
  AND category.name = translation.vietnamese_name;

COMMIT;
