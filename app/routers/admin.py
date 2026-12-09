from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import LicPurchase, Purchase, Referral, Report, User
from ..security import get_current_user
from ..services.entitlements import owner_ids, user_has_plus
from .report import case_text

router = APIRouter(prefix="/api/admin", tags=["admin"])


def is_owner(tg_id: int) -> bool:
    from .bot import _owner_id
    return str(tg_id) in owner_ids() or _owner_id() == tg_id


def owner_only(user: User = Depends(get_current_user)) -> User:
    if not is_owner(user.telegram_id):
        raise HTTPException(403, "owner_only")
    return user


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"owner": is_owner(user.telegram_id)}


@router.get("/overview")
def overview(db: Session = Depends(get_db), _: User = Depends(owner_only)):
    now = datetime.now(timezone.utc)
    today = date.today()
    cnt = lambda q: db.scalar(q) or 0  # noqa: E731
    stars_rows = db.execute(select(func.coalesce(func.sum(Purchase.stars), 0))).scalar() or 0
    lic_stars = db.execute(select(func.coalesce(func.sum(LicPurchase.stars), 0))).scalar() or 0
    top = db.execute(select(Report.case_id, func.count(Report.id).label("n")).group_by(Report.case_id)
                     .order_by(func.count(Report.id).desc()).limit(15)).all()
    recent = db.execute(select(Purchase).where(Purchase.stars > 0).order_by(Purchase.id.desc()).limit(10)).scalars().all()
    users = db.execute(select(User).order_by(User.updated_at.desc()).limit(15)).scalars().all()
    return {
        "users": cnt(select(func.count(User.id))),
        "played": cnt(select(func.count(User.id)).where(User.total_score > 0)),
        "active1": cnt(select(func.count(User.id)).where(User.last_active_date >= today - timedelta(days=1))),
        "active7": cnt(select(func.count(User.id)).where(User.last_active_date >= today - timedelta(days=7))),
        "new7": cnt(select(func.count(User.id)).where(User.created_at >= now - timedelta(days=7))),
        "plus_stars": int(stars_rows), "lic_stars": int(lic_stars),
        "lic_buyers": cnt(select(func.count(LicPurchase.id))),
        "referrals": cnt(select(func.count(Referral.id)).where(Referral.status == "rewarded")),
        "reports_total": cnt(select(func.count(Report.id))),
        "reports": [{"case_id": c, "n": n, "q": (case_text(c) or c)[:160]} for c, n in top],
        "purchases": [{"tg": p.telegram_id, "stars": p.stars, "plan": p.plan or "—",
                       "at": p.created_at.isoformat() if p.created_at else None} for p in recent],
        "recent_users": [{"name": u.first_name or u.username or "Անանուն", "tg": u.telegram_id, "score": u.total_score,
                          "plus": user_has_plus(db, u.telegram_id)} for u in users],
    }
