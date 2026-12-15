"""Add demo ratings and reviews through the real purchase flow. Safe to rerun.

    uv run --locked --env-file .env python -m scripts.seed_demo_reviews

Reviews are only valid from the buyer of a delivered order (REQ-19), so the script does not insert
reviews directly. Each demo reviewer goes through the cash-on-delivery flow: add to cart, check out
with COD, the shop's seller confirms, dispatches, and records the cash collection, the reviewer
confirms receipt, and only then posts the review. Every step calls the same service functions as the
API, so stock, order states, notifications, outbox events, and audit records stay consistent. Only
the HTTP layer (tokens, origin check, rate limits) is skipped.

The plan is deterministic for a given ``--seed``: a rerun skips reviews that already exist, so it
creates nothing new. Side effects to expect on the demo database:

* each review costs one unit of stock and creates a delivered COD order;
* sellers and reviewers receive the usual order notifications for those orders;
* ``cart.item_added`` events count toward Popular once the relay and homepage worker run;
* reviewer accounts ``demo.reviewer01@example.com`` … use the demo password and can sign in to
  see, edit, or remove their reviews.
"""

import argparse
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory
from backend.app.errors import ApiError
from backend.commerce.accounts import queries as account_queries
from backend.commerce.accounts.authentication import CurrentBuyer, CurrentUser, hash_password, new_refresh_token
from backend.commerce.accounts.models import SessionRecord, User
from backend.commerce.cart import queries as cart_queries
from backend.commerce.cart.service import CartConflict, add_item
from backend.commerce.catalog.models import Category, Product, Shop, ShopMember
from backend.commerce.orders.schemas import CheckoutConfirmation
from backend.commerce.orders.service import CheckoutConflict, OrderConflict, confirm_buyer_receipt, confirm_checkout
from backend.commerce.reviews.models import Review
from backend.commerce.reviews.schemas import ReviewCreate
from backend.commerce.reviews.service import create_review
from backend.commerce.sellers.service import confirm_cod_order, dispatch_order, record_cod_collection
from scripts.seed_demo_accounts import DEFAULT_PASSWORD

REVIEWERS = (
    "Linh Nguyen", "Minh Tran", "An Pham", "Hoa Le", "Quang Vo", "Thao Dang",
    "Emily Carter", "James Walker", "Sofia Martinez", "Daniel Kim", "Olivia Brown", "Lucas Silva",
    "Mai Hoang", "Tuan Bui", "Lan Do", "Khoa Ngo", "Ngoc Duong", "Huy Ly",
    "Grace Lee", "Noah Wilson", "Ava Thompson", "Ethan Clark", "Mia Lopez", "Liam Turner",
    "Chloe Adams", "Ryan Scott", "Zoe Mitchell", "Owen Harris", "Ella Young", "Jack Allen",
)
# Share of products that receive 1, 2, … reviews. Every product gets at least one; the cap of 10 keeps
# every listing in stock (the catalog seed starts each product with at least 17 units).
REVIEWS_PER_PRODUCT = {1: 6, 2: 12, 3: 16, 4: 16, 5: 14, 6: 12, 7: 9, 8: 7, 10: 8}
BATCH = 10  # products per checkout
ACTION_ERRORS = (CartConflict, CheckoutConflict, OrderConflict, ApiError, HTTPException)
PROVINCES = ("HN", "HCM", "DN", "HP", "CT")

ASPECTS = {
    "Phones & Accessories": ("fits my phone", "charging", "protection"),
    "Audio Equipment": ("sound quality", "battery life", "comfort"),
    "Computers & Accessories": ("setup", "performance", "build quality"),
    "Clothing": ("fit", "fabric", "sizing"),
    "Shoes": ("comfort", "sizing", "grip"),
    "Bags & Accessories": ("stitching", "storage space", "straps"),
    "Kitchenware": ("cleaning", "sturdiness", "heat handling"),
    "Home Décor": ("look", "color", "finish"),
    "Household Goods": ("durability", "ease of use", "value"),
    "Books": ("story", "writing", "print quality"),
    "School Supplies": ("durability", "ease of use", "value"),
    "Stationery": ("writing feel", "paper quality", "value"),
}
DEFAULT_ASPECTS = ("quality", "ease of use", "value")
OPENINGS = {
    5: ("Excellent purchase.", "Exactly what I wanted.", "Really happy with this.", "Would buy again."),
    4: ("Good overall.", "Pretty happy with it.", "Works well for the price.", "Solid choice."),
    3: ("It's okay.", "Average, does the job.", "Mixed feelings.", "Fine but nothing special."),
    2: ("Disappointed.", "Not as described.", "Below my expectations.", "Wouldn't buy again."),
    1: ("Very poor.", "Stopped working quickly.", "Not worth the money.", "Do not recommend."),
}
ASPECT_LINES = {
    5: "The {aspect} is great.", 4: "The {aspect} is good, with small flaws.",
    3: "The {aspect} is acceptable.", 2: "The {aspect} is weak.", 1: "The {aspect} is bad.",
}
CLOSINGS = ("Delivery was quick.", "Packaging was fine.", "Matches the photos.", "")


@dataclass(frozen=True)
class PlannedReview:
    reviewer: int  # index into REVIEWERS
    product_id: int
    rating: int
    body: str


def reviewer_email(index: int) -> str:
    return f"demo.reviewer{index + 1:02d}@example.com"


def top_level_names(session: Session) -> dict[int, str]:
    categories = {category.id: category for category in session.scalars(select(Category))}

    def root(category: Category) -> str:
        while category.parent_id is not None:
            category = categories[category.parent_id]
        return category.name
    return {category_id: root(category) for category_id, category in categories.items()}


def rating_for(rng: random.Random, quality: float) -> int:
    weights = [math.exp(-((star - quality) ** 2) / (2 * 0.8**2)) for star in range(1, 6)]
    return rng.choices(range(1, 6), weights=weights)[0]


def product_quality(rng: random.Random) -> float:
    """Most listings are liked, some are average, a few are poor, so averages spread from 1 to 5."""
    kind = rng.random()
    if kind < 0.7:
        return rng.uniform(4.0, 4.9)
    if kind < 0.9:
        return rng.uniform(3.0, 4.0)
    return rng.uniform(1.6, 3.0)


def review_text(rng: random.Random, rating: int, category: str) -> str:
    if rng.random() < 0.25:
        return ""  # Many buyers leave stars only.
    aspect = rng.choice(ASPECTS.get(category, DEFAULT_ASPECTS))
    parts = [rng.choice(OPENINGS[rating]), ASPECT_LINES[rating].format(aspect=aspect), rng.choice(CLOSINGS)]
    return " ".join(part for part in parts if part)


def plan_reviews(session: Session, products: int, reviewers: int, seed: int) -> list[PlannedReview]:
    rng = random.Random(seed)
    roots = top_level_names(session)
    # Pick from active listings only, not by stock: buying lowers stock, and the plan must stay the same on reruns.
    # A listing that runs out is skipped when the reviewer adds it to the cart.
    rows = session.execute(
        select(Product.id, Product.category_id).where(Product.status == "active").order_by(Product.id)
    ).all()
    by_category: dict[str, list[int]] = defaultdict(list)
    for product_id, category_id in rows:
        by_category[roots[category_id]].append(product_id)
    # 0 means every active product; otherwise spread the products evenly over the top-level categories.
    chosen: list[tuple[int, str]] = []
    names = sorted(by_category)
    share = max(1, products // max(1, len(names)))
    for name in names:
        candidates = by_category[name]
        take = len(candidates) if products == 0 else min(share, len(candidates))
        chosen += [(product_id, name) for product_id in rng.sample(candidates, take)]
    counts, weights = zip(*REVIEWS_PER_PRODUCT.items(), strict=True)
    plan = []
    for product_id, category in sorted(chosen):
        quality = product_quality(rng)
        count = min(rng.choices(counts, weights=weights)[0], reviewers)
        for reviewer in rng.sample(range(reviewers), count):
            rating = rating_for(rng, quality)
            plan.append(PlannedReview(reviewer, product_id, rating, review_text(rng, rating, category)))
    return plan


def ensure_reviewers(sessions: sessionmaker[Session], count: int) -> list[int]:
    password_hash = hash_password(os.environ.get("EMARKET_DEMO_PASSWORD", DEFAULT_PASSWORD))
    with sessions.begin() as session:
        for index in range(count):
            session.execute(insert(User).values(email=reviewer_email(index), full_name=REVIEWERS[index], role="buyer",
                                                password_hash=password_hash)
                            .on_conflict_do_nothing(index_elements=[User.email]))
        users = {user.email: user for user in session.scalars(
            select(User).where(User.email.in_([reviewer_email(index) for index in range(count)])))}
        wrong = [email for email, user in users.items() if user.role != "buyer"]
        if wrong:
            raise SystemExit(f"These reviewer accounts exist but are not buyers: {', '.join(wrong)}")
        return [users[reviewer_email(index)].id for index in range(count)]


def open_session(session: Session, user_id: int) -> int:
    """A short-lived session row, as a sign-in would create. The service layer checks it like a JWT."""
    _, digest = new_refresh_token()
    row = account_queries.add_session(session, user_id, digest, datetime.now(UTC) + timedelta(hours=1))
    session.commit()
    return row.id


def shop_sellers(session: Session) -> dict[int, int]:
    rows = session.execute(
        select(ShopMember.shop_id, func.min(User.id)).join(User, User.id == ShopMember.user_id)
        .where(User.role == "seller").group_by(ShopMember.shop_id)
    ).all()
    return dict(rows)


def buy_and_review(session: Session, buyer: CurrentBuyer, sellers: dict[int, CurrentUser], delivery: dict[str, str],
                   batch: list[PlannedReview], stats: Counter) -> None:
    # A reviewer's cart only ever holds the current batch, so checkout confirms exactly these items.
    cart_queries.clear_cart(session, buyer.user_id)
    session.commit()
    added = []
    for review in batch:
        try:
            add_item(session, buyer, review.product_id, 1)
            added.append(review)
        except ACTION_ERRORS as error:
            session.rollback()
            stats[f"skipped: {type(error).__name__} when adding to cart"] += 1
    if not added:
        return
    rows = session.execute(select(Product.id, Product.unit_price, Shop.id, Shop.cod_shipping_fee_vnd)
                           .join(Shop, Shop.id == Product.shop_id)
                           .where(Product.id.in_([review.product_id for review in added]))).all()
    fees = {shop_id: fee for _, _, shop_id, fee in rows}
    confirmation = CheckoutConfirmation(
        confirmation_key=uuid4(), payment_method="cod", delivery=delivery,
        items=[{"product_id": str(product_id), "quantity": 1, "unit_price_vnd": str(price)}
               for product_id, price, _, _ in rows],
        shipping_fees=[{"shop_id": str(shop_id), "shipping_fee_vnd": str(fee)} for shop_id, fee in fees.items()],
    )
    try:
        receipt, _ = confirm_checkout(session, buyer, confirmation)
    except ACTION_ERRORS as error:
        session.rollback()
        stats[f"skipped: {type(error).__name__} at checkout"] += len(added)
        return
    stats["orders"] += len(receipt.orders)
    order_of = {}
    for order in receipt.orders:
        shop_id, order_id = int(order.shop_id), int(order.shop_order_id)
        seller = sellers.get(shop_id)
        if seller is None:
            stats["skipped: shop has no seller account"] += len(order.items)
            continue
        # COD lifecycle: placed -> confirmed -> shipping (+ cash collected) -> delivered by the buyer.
        confirm_cod_order(session, seller, shop_id, order_id)
        dispatch_order(session, seller, shop_id, order_id)
        record_cod_collection(session, seller, shop_id, order_id)
        confirm_buyer_receipt(session, buyer, order_id)
        for item in order.items:
            order_of[int(item.product_id)] = order_id
    for review in added:
        if review.product_id not in order_of:
            continue
        try:
            create_review(session, buyer, ReviewCreate(order_id=str(order_of[review.product_id]),
                                                       product_id=str(review.product_id),
                                                       rating=review.rating, body=review.body))
            stats["reviews"] += 1
        except ACTION_ERRORS as error:
            session.rollback()
            stats[f"skipped: {type(error).__name__} when reviewing"] += 1


def report(session: Session, reviewer_ids: list[int]) -> None:
    ratings = session.execute(
        select(Review.product_id, Review.rating).where(Review.status == "published", Review.buyer_id.in_(reviewer_ids))
    ).all()
    by_product: dict[int, list[int]] = defaultdict(list)
    for product_id, rating in ratings:
        by_product[product_id].append(rating)
    stars = Counter(rating for _, rating in ratings)
    print(f"\nDemo reviews in the database: {len(ratings)} on {len(by_product)} products")
    print("  stars: " + ", ".join(f"{star}★ {stars[star]}" for star in range(5, 0, -1)))
    averages = {product_id: sum(values) / len(values) for product_id, values in by_product.items()}
    for threshold in (4, 3, 2, 1):
        print(f"  products shown by the '{threshold}★ & up' filter: "
              f"{sum(average >= threshold for average in averages.values())}")
    if averages:
        best = max(averages, key=lambda product_id: (averages[product_id], len(by_product[product_id])))
        worst = min(averages, key=lambda product_id: (averages[product_id], -len(by_product[product_id])))
        print(f"  try a highly rated product: /products/{best} ({averages[best]:.2f}, {len(by_product[best])} reviews)")
        print(f"  try a poorly rated product: /products/{worst} ({averages[worst]:.2f}, {len(by_product[worst])} reviews)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Add demo ratings and reviews through the purchase flow")
    parser.add_argument("--products", type=int, default=0, help="products to review (default 0 = every active product)")
    parser.add_argument("--reviewers", type=int, default=len(REVIEWERS),
                        help=f"demo reviewer accounts, at most {len(REVIEWERS)} (default all)")
    parser.add_argument("--seed", type=int, default=2026, help="random seed for a repeatable plan")
    parser.add_argument("--dry-run", action="store_true", help="print the plan without changing the database")
    args = parser.parse_args()
    if not 1 <= args.reviewers <= len(REVIEWERS) or args.products < 0:
        parser.error(f"--reviewers must be 1–{len(REVIEWERS)} and --products 0 or more")
    if not (database_url := os.environ.get("DATABASE_URL")):
        print("Set DATABASE_URL (run with --env-file .env).", file=sys.stderr)
        return 1
    sessions = get_session_factory(database_url)

    with sessions() as session:
        plan = plan_reviews(session, args.products, args.reviewers, args.seed)
        sellers_by_shop = shop_sellers(session)
    stars = Counter(review.rating for review in plan)
    print(f"Plan: {len(plan)} reviews on {len({review.product_id for review in plan})} products by "
          f"{args.reviewers} reviewers ({', '.join(f'{star}★ {stars[star]}' for star in range(5, 0, -1))})")
    if args.dry_run:
        return 0

    reviewer_ids = ensure_reviewers(sessions, args.reviewers)
    with sessions() as session:
        done = set(session.execute(select(Review.buyer_id, Review.product_id)
                                   .where(Review.buyer_id.in_(reviewer_ids))).all())
    todo = [review for review in plan if (reviewer_ids[review.reviewer], review.product_id) not in done]
    print(f"Already present: {len(plan) - len(todo)}. To create: {len(todo)}.")

    stats: Counter = Counter()
    started = time.monotonic()
    opened: list[int] = []
    with sessions() as session:
        try:
            sellers = {}
            for shop_id, user_id in sellers_by_shop.items():
                session_id = open_session(session, user_id)
                opened.append(session_id)
                sellers[shop_id] = CurrentUser(user_id, session_id, "seller")
            by_reviewer: dict[int, list[PlannedReview]] = defaultdict(list)
            for review in todo:
                by_reviewer[review.reviewer].append(review)
            for index, reviews in sorted(by_reviewer.items()):
                session_id = open_session(session, reviewer_ids[index])
                opened.append(session_id)
                buyer = CurrentBuyer(reviewer_ids[index], session_id)
                delivery = {"recipient_name": REVIEWERS[index], "recipient_phone": f"09{index:08d}",
                            "address_line": f"{index + 1} Demo Street", "ward": "Demo Ward", "district": "Demo District",
                            "province_code": PROVINCES[index % len(PROVINCES)]}
                for start in range(0, len(reviews), BATCH):
                    buy_and_review(session, buyer, sellers, delivery, reviews[start:start + BATCH], stats)
                print(f"  {REVIEWERS[index]:<15} {stats['reviews']:5d} reviews so far")
        finally:
            session.rollback()
            # The script's own session rows end with the run.
            if opened:
                session.execute(update(SessionRecord).where(SessionRecord.id.in_(opened))
                                .values(revoked_at=func.now()))
                session.commit()

    print(f"\nCreated {stats['reviews']} reviews and {stats['orders']} delivered COD orders "
          f"in {time.monotonic() - started:.0f} s.")
    for reason, count in sorted(stats.items()):
        if reason.startswith("skipped"):
            print(f"  {reason}: {count}")
    with sessions() as session:
        report(session, reviewer_ids)
    print("\nRun the relay and homepage worker so the cart activity also reaches Popular and Recommended.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
