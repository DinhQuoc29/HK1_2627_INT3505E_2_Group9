from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app.errors import ApiError, conflict
from backend.commerce.accounts.authentication import CurrentUser
from backend.commerce.accounts.models import User
from backend.commerce.audit import record_audit
from backend.commerce.catalog.models import Shop, ShopMember

from .models import SellerApplication
from .schemas import SellerApplicationCreate, SellerApplicationList, SellerApplicationOut


def _view(row: SellerApplication, user: User) -> SellerApplicationOut:
    return SellerApplicationOut(
        id=str(row.id), user_id=str(row.user_id), applicant_name=user.full_name,
        applicant_email=user.email, shop_name=row.shop_name, shop_slug=row.shop_slug,
        province_code=row.province_code, contact_phone=row.contact_phone,
        status=row.status, created_at=row.created_at, reviewed_at=row.reviewed_at,
        reviewed_by=str(row.reviewed_by) if row.reviewed_by is not None else None,
        rejection_reason=row.rejection_reason,
        shop_id=str(row.shop_id) if row.shop_id is not None else None,
    )


def list_mine(session: Session, user: CurrentUser) -> SellerApplicationList:
    rows = session.execute(select(SellerApplication, User).join(User, User.id == SellerApplication.user_id)
                           .where(SellerApplication.user_id == user.user_id)
                           .order_by(SellerApplication.id.desc())).all()
    return SellerApplicationList(items=[_view(row, applicant) for row, applicant in rows])


def apply(session: Session, user: CurrentUser, body: SellerApplicationCreate) -> SellerApplicationOut:
    applicant = session.get(User, user.user_id, with_for_update=True)
    if applicant is None:
        raise HTTPException(401, "Sign in to continue")
    if applicant.role != "buyer":
        raise ApiError(403, "buyer_required", "Only buyer accounts can apply to become sellers.")
    pending = session.scalar(select(SellerApplication.id).where(
        SellerApplication.user_id == user.user_id, SellerApplication.status == "pending"))
    if pending is not None:
        raise conflict("application_pending", "Your seller application is already pending.")
    if session.scalar(select(Shop.id).where(Shop.slug == body.shop_slug)) is not None:
        raise conflict("slug_taken", "Another shop already uses that slug.")
    row = SellerApplication(user_id=user.user_id, shop_name=body.shop_name, shop_slug=body.shop_slug,
                            province_code=body.province_code, contact_phone=body.contact_phone)
    session.add(row)
    session.flush()
    record_audit(session, user.user_id, "seller_application.submitted", "seller_application", row.id)
    result = _view(row, applicant)
    session.commit()
    return result


def list_admin(session: Session, status: str | None) -> SellerApplicationList:
    query = select(SellerApplication, User).join(User, User.id == SellerApplication.user_id)
    if status is not None:
        query = query.where(SellerApplication.status == status)
    rows = session.execute(query.order_by(SellerApplication.id.desc()).limit(100)).all()
    return SellerApplicationList(items=[_view(row, applicant) for row, applicant in rows])


def _pending(session: Session, application_id: int) -> tuple[SellerApplication, User]:
    row = session.get(SellerApplication, application_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Seller application not found")
    if row.status != "pending":
        raise conflict("application_reviewed", "This seller application has already been reviewed.")
    applicant = session.get(User, row.user_id, with_for_update=True)
    if applicant is None:
        raise HTTPException(404, "Applicant not found")
    return row, applicant


def approve(session: Session, admin: CurrentUser, application_id: int) -> SellerApplicationOut:
    row, applicant = _pending(session, application_id)
    if applicant.role != "buyer":
        raise conflict("applicant_role_changed", "This applicant is no longer a buyer.")
    reviewed_at = session.scalar(select(func.clock_timestamp()))
    shop = session.scalar(insert(Shop).values(slug=row.shop_slug, name=row.shop_name,
                                             province_code=row.province_code)
                          .on_conflict_do_nothing(index_elements=[Shop.slug]).returning(Shop))
    if shop is None:
        raise conflict("slug_taken", "Another shop already uses that slug.")
    session.add(ShopMember(shop_id=shop.id, user_id=applicant.id))
    applicant.role = "seller"
    row.status = "approved"
    row.shop_id = shop.id
    row.reviewed_by = admin.user_id
    row.reviewed_at = reviewed_at
    record_audit(session, admin.user_id, "seller_application.approved", "seller_application", row.id,
                 shop_id=shop.id, user_id=applicant.id)
    session.flush()
    result = _view(row, applicant)
    session.commit()
    return result


def reject(session: Session, admin: CurrentUser, application_id: int, reason: str) -> SellerApplicationOut:
    row, applicant = _pending(session, application_id)
    reviewed_at = session.scalar(select(func.clock_timestamp()))
    row.status = "rejected"
    row.rejection_reason = reason
    row.reviewed_by = admin.user_id
    row.reviewed_at = reviewed_at
    record_audit(session, admin.user_id, "seller_application.rejected", "seller_application", row.id)
    session.flush()
    result = _view(row, applicant)
    session.commit()
    return result
