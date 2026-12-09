"""Խաղերի (ախտորոշում, դեղատուն, արյան հոսք, հյուսվածաբանություն) բովանդակության սխալների նշումներ
և «Ախտորոշում» խաղի չճանաչված պատասխանների գրանցում։"""
import logging
from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DiagMiss, Report, User
from ..security import get_current_user
from ..services.entitlements import now_utc
from .admin import owner_only

log = logging.getLogger("feedback")
router = APIRouter(prefix="/api", tags=["feedback"])
KINDS = {"diag", "drug", "pulse", "hist"}


def _esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@router.post("/feedback")
def feedback(body: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    kind = str(body.get("kind") or "")
    if kind not in KINDS:
        raise HTTPException(400, "bad_kind")
    item = str(body.get("item") or "").strip()[:50]
    note = str(body.get("note") or "").strip()[:300]
    if not item:
        raise HTTPException(400, "item_required")
    if len(note) < 5:
        raise HTTPException(400, "note_required")
    cid = f"{kind}:{item}"[:64]
    day_ago = now_utc() - timedelta(days=1)
    if (db.scalar(select(func.count(Report.id)).where(Report.telegram_id == user.telegram_id,
                                                      Report.created_at >= day_ago)) or 0) >= 20:
        raise HTTPException(429, "too_many")
    db.add(Report(telegram_id=user.telegram_id, case_id=cid, note=note))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"ok": True, "dup": True}
    n = db.scalar(select(func.count(Report.id)).where(Report.case_id == cid)) or 0
    if n in (1, 3, 10):
        from .bot import notify_owner_msg
        who = _esc(user.first_name or user.username or "Անանուն")
        notify_owner_msg({"text": f"⚠️ <b>Խաղի սխալ ({n})</b> · <code>{_esc(cid)}</code>\n👤 {who} · ID <code>{user.telegram_id}</code>\n💬 {_esc(note)}",
                          "parse_mode": "HTML"})
    return {"ok": True}


@router.post("/diag/miss")
def diag_miss(body: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    dx = str(body.get("dx") or "").strip()[:80]
    text = str(body.get("text") or "").strip()[:80]
    if not dx or len(text) < 3:
        return {"ok": False}
    day_ago = now_utc() - timedelta(days=1)
    if (db.scalar(select(func.count(DiagMiss.id)).where(DiagMiss.telegram_id == user.telegram_id,
                                                        DiagMiss.created_at >= day_ago)) or 0) >= 60:
        return {"ok": False}
    db.add(DiagMiss(telegram_id=user.telegram_id, dx=dx, text=text))
    db.commit()
    return {"ok": True}


@router.get("/admin/diag-misses")
def diag_misses(db: Session = Depends(get_db), _: User = Depends(owner_only)):
    rows = db.execute(select(DiagMiss.dx, DiagMiss.text, func.count(DiagMiss.id).label("n"))
                      .group_by(DiagMiss.dx, DiagMiss.text).order_by(func.count(DiagMiss.id).desc()).limit(60)).all()
    return {"items": [{"dx": d, "text": t, "n": n} for d, t, n in rows]}
