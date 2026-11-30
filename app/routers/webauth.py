"""Մուտք կայք-հավելվածից (PWA) Telegram-ի միջոցով, առանց երրորդ կողմի.
1) հավելվածը կանչում է /start → ստանում է code և բոտի հղումը
2) օգտատերը բացում է հղումը, բոտը հարցնում է «Հաստատե՞լ», և նա սեղմում է կոճակը
3) հավելվածը polling է անում /poll → ստանում է նիստի token (պահվում է միայն hash-ը)
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, WebLogin, WebSession

router = APIRouter(prefix="/api/auth/web", tags=["webauth"])
TTL = timedelta(minutes=10)


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@router.post("/start")
def start(db: Session = Depends(get_db)):
    import os
    # հին չօգտագործված գրառումների մաքրում
    for old in db.scalars(select(WebLogin).where(WebLogin.created_at < datetime.now(timezone.utc) - timedelta(hours=1)).limit(200)):
        db.delete(old)
    code = secrets.token_urlsafe(18)
    db.add(WebLogin(code=code))
    db.commit()
    bot = os.getenv("BOT_USERNAME", "ArmMedQuiz_bot")
    return {"code": code, "link": f"https://t.me/{bot}?start=login_{code}"}


@router.get("/poll")
def poll(code: str, db: Session = Depends(get_db)):
    row = db.scalar(select(WebLogin).where(WebLogin.code == code))
    if row is None or datetime.now(timezone.utc) - _aware(row.created_at) > TTL:
        raise HTTPException(404, "expired")
    if row.telegram_id is None or row.consumed:
        return {"pending": True}
    row.consumed = True
    token = secrets.token_urlsafe(32)
    db.add(WebSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), telegram_id=row.telegram_id))
    u = db.scalar(select(User).where(User.telegram_id == row.telegram_id))
    db.commit()
    return {"token": token, "first_name": (u.first_name if u else "") or ""}


def confirm(db: Session, code: str, telegram_id: int, first_name: str) -> bool:
    """Կանչվում է բոտից՝ երբ օգտատերը սեղմեց «Հաստատել»։"""
    row = db.scalar(select(WebLogin).where(WebLogin.code == code))
    if row is None or row.consumed or row.telegram_id is not None or datetime.now(timezone.utc) - _aware(row.created_at) > TTL:
        return False
    row.telegram_id = telegram_id
    u = db.scalar(select(User).where(User.telegram_id == telegram_id))
    if u is None:
        db.add(User(telegram_id=telegram_id, first_name=(first_name or "")[:128]))
    db.commit()
    return True
