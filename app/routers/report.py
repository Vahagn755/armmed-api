import json
import logging
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Report, User
from ..security import get_current_user
from ..services.entitlements import now_utc

log = logging.getLogger("report")
router = APIRouter(prefix="/api/report", tags=["report"])
MAX_PER_DAY = 20

_text_cache: dict[str, str] = {}


def case_text(case_id: str) -> str:
    """Քեյսի հարցի տեքստը (ադմինի համար). առաջին կանչին կարդում է cases/*.json-ը։"""
    if not _text_cache:
        for path in Path(get_settings().cases_dir).glob("*.json"):
            try:
                for c in json.loads(path.read_text(encoding="utf-8")):
                    _text_cache[c["id"]] = c.get("question", "")
            except Exception:
                continue
    return _text_cache.get(case_id, "")


@router.post("")
def report(request: Request, body: dict = Body(default={}), db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    cid = str(body.get("case_id") or "")[:64]
    if cid not in request.app.state.answer_key:
        raise HTTPException(404, "unknown case")
    note = str(body.get("note") or "").strip()[:300]
    day_ago = now_utc() - timedelta(days=1)
    if (db.scalar(select(func.count(Report.id)).where(Report.telegram_id == user.telegram_id,
                                                      Report.created_at >= day_ago)) or 0) >= MAX_PER_DAY:
        raise HTTPException(429, "too_many")
    db.add(Report(telegram_id=user.telegram_id, case_id=cid, note=note))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"ok": True, "dup": True}
    n = db.scalar(select(func.count(Report.id)).where(Report.case_id == cid)) or 0
    if n in (1, 3, 10):  # տիրոջը ծանուցում ենք միայն առաջին, երրորդ և տասներորդ նշումի դեպքում
        from .bot import notify_owner
        notify_owner(f"⚠️ Սխալի նշում ({n}) · {cid}\n{case_text(cid)[:300]}" + (f"\n💬 {note}" if note else ""))
    return {"ok": True}
