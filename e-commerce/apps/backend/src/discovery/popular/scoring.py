"""Job tính danh sách Phổ biến (POP-1, SPEC-08): product_daily_stats -> product_popularity.

Chạy định kỳ (mặc định 15 phút, xem scripts/compute_popularity.py). Không dùng model, chỉ là SQL thuần.

Mỗi ngày (UTC), mỗi sản phẩm:
    tương_tác = 1·người_xem + 0.5·người_bấm + 3·người_thêm_giỏ + 10·đơn_hợp_lệ
  "người" = user_id, hoặc session_id nếu là khách; đếm khác nhau trong ngày, nên một phiên xem/bấm lặp
  hàng trăm lần (bot) chỉ tính 1. Đơn hợp lệ = paid/shipping/completed, theo ngày paid_at; đơn đã hủy không tính.
Điểm 30 ngày:
    score = Σ_ngày 0.5^(tuổi_ngày/7) · tương_tác · (1 + 0.1·(R − 3))
    R = (5·m + Σsao) / (5 + n)    Bayes: sản phẩm ít đánh giá được kéo về điểm trung bình toàn sàn m.
Event của người tắt cá nhân hóa vốn không được ghi (SPEC-10) nên tự động không tham gia.

Ghi đè trong MỘT transaction (DELETE + INSERT, không TRUNCATE): người đọc đang đọc vẫn thấy bản cũ
trọn vẹn cho tới khi commit. Bộ lọc còn bán/còn hàng/ngân sách áp lúc đọc (service.py), không áp ở đây,
vì tồn kho và giá thay đổi nhanh hơn chu kỳ job.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.engine import Connection

WINDOW_DAYS = 30
HALF_LIFE_DAYS = 7
PRIOR_WEIGHT = 5            # số "đánh giá ảo" ở mức trung bình toàn sàn
RATING_WEIGHT = 0.1
NEUTRAL_RATING = 3.0        # dùng khi toàn sàn chưa có đánh giá nào
W_VIEWER, W_CLICKER, W_CART, W_ORDER = 1.0, 0.5, 3.0, 10.0
VALID_ORDER_STATUSES = ("paid", "shipping", "completed")


@dataclass
class RefreshResult:
    stat_rows: int
    scored_products: int
    computed_at: datetime


def _utc_day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def refresh_daily_stats(conn: Connection, now: datetime, days: int = WINDOW_DAYS) -> int:
    """Tính lại `days` ngày gần nhất (tính cả hôm nay). Tính lại cả cửa sổ để đơn bị hủy sau đó được trừ ra."""
    today = now.astimezone(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    params = {"start": start, "start_ts": _utc_day_start(start), "now": now,
              "valid": list(VALID_ORDER_STATUSES)}
    conn.execute(text("DELETE FROM product_daily_stats WHERE stat_date >= :start"), params)
    result = conn.execute(text("""
        INSERT INTO product_daily_stats (product_id, stat_date, view_count, unique_viewers, click_count,
                                         unique_clickers, add_to_cart_count, unique_cart_adders,
                                         order_count, units_sold, updated_at)
        WITH ev AS (
            SELECT product_id, (occurred_at AT TIME ZONE 'UTC')::date AS d,
                   count(*) FILTER (WHERE event_type = 'product_view') AS views,
                   count(DISTINCT COALESCE(user_id, session_id)) FILTER (WHERE event_type = 'product_view') AS uv,
                   count(*) FILTER (WHERE event_type = 'click') AS clicks,
                   count(DISTINCT COALESCE(user_id, session_id)) FILTER (WHERE event_type = 'click') AS uc,
                   count(*) FILTER (WHERE event_type = 'add_to_cart') AS carts,
                   count(DISTINCT user_id) FILTER (WHERE event_type = 'add_to_cart') AS ua
              FROM behavior_events
             WHERE occurred_at >= :start_ts AND occurred_at <= :now
               AND product_id IS NOT NULL AND event_type IN ('product_view', 'click', 'add_to_cart')
             GROUP BY 1, 2
        ), od AS (
            SELECT oi.product_id, (o.paid_at AT TIME ZONE 'UTC')::date AS d,
                   count(DISTINCT o.id) AS orders, sum(oi.quantity) AS units
              FROM orders o JOIN order_items oi ON oi.order_id = o.id
             WHERE o.status = ANY(:valid) AND o.paid_at >= :start_ts AND o.paid_at <= :now
             GROUP BY 1, 2
        )
        SELECT COALESCE(ev.product_id, od.product_id), COALESCE(ev.d, od.d),
               COALESCE(ev.views, 0), COALESCE(ev.uv, 0), COALESCE(ev.clicks, 0), COALESCE(ev.uc, 0),
               COALESCE(ev.carts, 0), COALESCE(ev.ua, 0), COALESCE(od.orders, 0), COALESCE(od.units, 0), now()
          FROM ev FULL JOIN od ON od.product_id = ev.product_id AND od.d = ev.d
    """), params)
    return result.rowcount


def refresh_popularity(conn: Connection, now: datetime) -> int:
    today = now.astimezone(timezone.utc).date()
    params = {"today": today, "since": today - timedelta(days=WINDOW_DAYS - 1), "now": now,
              "half_life": float(HALF_LIFE_DAYS), "prior_w": PRIOR_WEIGHT, "rating_w": RATING_WEIGHT,
              "neutral": NEUTRAL_RATING, "wv": W_VIEWER, "wc": W_CLICKER, "wa": W_CART, "wo": W_ORDER}
    conn.execute(text("DELETE FROM product_popularity"))
    result = conn.execute(text("""
        INSERT INTO product_popularity (product_id, views_30d, unique_viewers_30d, clicks_30d, add_to_cart_30d,
                                        orders_30d, units_sold_30d, add_to_cart_rate, conversion_rate,
                                        rating_avg, rating_count, score, computed_at)
        WITH prior AS (
            SELECT COALESCE(sum(rating_avg * rating_count) / NULLIF(sum(rating_count), 0), :neutral) AS m
              FROM products
        ), agg AS (
            SELECT product_id,
                   sum(view_count) AS views, sum(unique_viewers) AS uv, sum(click_count) AS clicks,
                   sum(add_to_cart_count) AS carts, sum(order_count) AS orders, sum(units_sold) AS units,
                   sum(power(0.5, (:today - stat_date) / :half_life)
                       * (:wv * unique_viewers + :wc * unique_clickers + :wa * unique_cart_adders
                          + :wo * order_count)) AS raw
              FROM product_daily_stats
             WHERE stat_date BETWEEN :since AND :today
             GROUP BY product_id
        )
        SELECT a.product_id, a.views, a.uv, a.clicks, a.carts, a.orders, a.units,
               a.carts::float8 / GREATEST(a.views, 1), a.orders::float8 / GREATEST(a.views, 1),
               p.rating_avg, p.rating_count,
               a.raw * (1 + :rating_w * ((:prior_w * prior.m + p.rating_avg * p.rating_count)
                                         / (:prior_w + p.rating_count) - 3)),
               :now
          FROM agg a JOIN products p ON p.id = a.product_id CROSS JOIN prior
         WHERE a.raw > 0
    """), params)
    return result.rowcount


def refresh(conn: Connection, now: datetime | None = None, days: int = WINDOW_DAYS) -> RefreshResult:
    """Chạy cả hai bước trên connection đang mở; người gọi quyết định commit (engine.begin())."""
    now = now or datetime.now(timezone.utc)
    # Hai job chạy chồng nhau thì job sau đợi job trước, không ghi lẫn dữ liệu.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('product_popularity'))"))
    stats = refresh_daily_stats(conn, now, days)
    scored = refresh_popularity(conn, now)
    return RefreshResult(stat_rows=stats, scored_products=scored, computed_at=now)
