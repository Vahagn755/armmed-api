"""Ընկերոջ հրավեր. երկուսն էլ ստանում են 3 օր Plus՝ առավելագույնը մեկ անգամ ամեն մարդու համար։"""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import CaseAttempt, Gift, Purchase, Referral, User
from .entitlements import now_utc, plus_status

log = logging.getLogger("referral")

BONUS_DAYS = 3
NEED_ANSWERS = 5           # հրավիրվածը պետք է պատասխանի այսքան հարցի, որ պարգևը տրվի
NEW_USER_HOURS = 48        # «նոր» է համարվում միայն վերջին 48 ժամում ստեղծված հաշիվը


def _had_trial_or_plus(db: Session, tg_id: int) -> bool:
    """Արդեն ունեցել է Plus (գնում, նվեր, նախորդ փորձնական)՝ երկրորդ անգամ չի ստանում։"""
    if db.scalar(select(Purchase.id).where(Purchase.telegram_id == tg_id).limit(1)):
        return True
    return bool(db.scalar(select(Gift.id).where(Gift.redeemed_by == tg_id).limit(1)))


def claim(db: Session, user: User, referrer_tg: int) -> str:
    """Գրանցում է հրավերը (սպասման մեջ)։ Վերադարձնում է՝ ok / self / not_new / had_plus / exists / no_referrer։"""
    if referrer_tg == user.telegram_id:
        return "self"
    if db.scalar(select(Referral.id).where(Referral.invited_id == user.telegram_id)):
        return "exists"
    if not db.scalar(select(User.id).where(User.telegram_id == referrer_tg)):
        return "no_referrer"
    created = user.created_at if user.created_at.tzinfo else user.created_at.replace(tzinfo=timezone.utc)
    if now_utc() - created > timedelta(hours=NEW_USER_HOURS) or user.cases_solved > 0:
        return "not_new"
    if _had_trial_or_plus(db, user.telegram_id):
        return "had_plus"
    db.add(Referral(referrer_id=referrer_tg, invited_id=user.telegram_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return "exists"
    return "ok"


def _grant(db: Session, tg_id: int, charge_id: str) -> None:
    st = plus_status(db, tg_id)
    if st["lifetime"]:
        return
    base = now_utc()
    if st["until"] and st["until"] > base:
        base = st["until"]
    db.add(Purchase(telegram_id=tg_id, charge_id=charge_id, stars=0, plan=None,
                    expires_at=base + timedelta(days=BONUS_DAYS)))


def maybe_reward(db: Session, user: User) -> dict | None:
    """Կանչվում է պատասխանից հետո. եթե հրավիրվածը հասել է 10 պատասխանի՝ երկուսին էլ տալիս է 3 օր Plus։
    Վերադարձնում է {'referrer': id, 'invited': id} պարգևատրման դեպքում, այլապես None։"""
    ref = db.scalar(select(Referral).where(Referral.invited_id == user.telegram_id, Referral.status == "pending"))
    if not ref:
        return None
    n = db.scalar(select(func.count(CaseAttempt.id)).where(CaseAttempt.user_id == user.id)) or 0
    if n < NEED_ANSWERS:
        return None
    # հրավիրողն արդեն պարգևատրվա՞ծ է (նա կարող էր հրավիրել միայն մեկին) կամ ինքը արդեն ունեցել է փորձնական՝ void
    already = db.scalar(select(Referral.id).where(Referral.referrer_id == ref.referrer_id, Referral.status == "rewarded"))
    was_invited_reward = db.scalar(select(Purchase.id).where(Purchase.charge_id == f"ref-out-{ref.referrer_id}"))
    if already or was_invited_reward or _had_trial_or_plus_for_invited(db, user.telegram_id):
        ref.status = "void"
        db.commit()
        return None
    _grant(db, user.telegram_id, f"ref-in-{user.telegram_id}")
    _grant(db, ref.referrer_id, f"ref-out-{ref.referrer_id}")
    ref.status = "rewarded"
    ref.rewarded_at = now_utc()
    try:
        db.commit()
    except IntegrityError:  # մրցավազք. մեկ այլ հարցում արդեն պարգևատրել է
        db.rollback()
        return None
    return {"referrer": ref.referrer_id, "invited": user.telegram_id}


def _had_trial_or_plus_for_invited(db: Session, tg_id: int) -> bool:
    """Հրավիրվածը սպասման ընթացքում արդեն գնել/ստացել է Plus՝ պարգև չկա։ Սեփական ref-in գրառումը հաշվի չի առնվում։"""
    return bool(db.scalar(select(Purchase.id).where(Purchase.telegram_id == tg_id,
                                                    ~Purchase.charge_id.like("ref-%")).limit(1))
                or db.scalar(select(Gift.id).where(Gift.redeemed_by == tg_id).limit(1)))


def my_status(db: Session, user: User) -> dict:
    sent = db.scalar(select(Referral).where(Referral.referrer_id == user.telegram_id, Referral.status == "rewarded"))
    pending = db.scalar(select(func.count(Referral.id)).where(Referral.referrer_id == user.telegram_id,
                                                              Referral.status == "pending")) or 0
    mine = db.scalar(select(Referral).where(Referral.invited_id == user.telegram_id))
    used_as_referrer = bool(sent) or bool(db.scalar(select(Purchase.id).where(Purchase.charge_id == f"ref-out-{user.telegram_id}")))
    return {
        "bonus_days": BONUS_DAYS,
        "need_answers": NEED_ANSWERS,
        "referrer_done": used_as_referrer,          # նա արդեն օգտագործել է իր 1 հրավերը
        "pending_friends": pending,
        "invited_by_status": mine.status if mine else None,   # նրան հրավիրել են՝ pending / rewarded / void
    }
