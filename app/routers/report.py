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

_case_cache: dict[str, dict] = {}


def case_full(case_id: str) -> dict:
    """Քեյսը ամբողջությամբ (ադմինի համար). առաջին կանչին կարդում է cases/*.json-ը։"""
    if not _case_cache:
        for path in Path(get_settings().cases_dir).glob("*.json"):
            try:
                for c in json.loads(path.read_text(encoding="utf-8")):
                    _case_cache[c["id"]] = c
            except Exception:
                continue
    return _case_cache.get(case_id, {})


def case_text(case_id: str) -> str:
    return case_full(case_id).get("question", "")


def _esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


APP_LINK = "https://t.me/ArmMedQuiz_bot/MED_Quiz"


def report_message(n: int, cid: str, user: User, note: str) -> dict:
    """Տիրոջ ծանուցումը. ով է նշել (սեղմելի), ամբողջ հարցը, տարբերակները՝ ճիշտը նշված, բացատրությունը և կոճակ՝ հավելվածում բացելու։"""
    c = case_full(cid)
    who = _esc(user.first_name or user.username or "Անանուն")
    un = f" @{_esc(user.username)}" if user.username else ""
    lines = [f"⚠️ <b>Սխալի նշում ({n})</b> · <code>{_esc(cid)}</code>",
             f'👤 <a href="tg://user?id={user.telegram_id}">{who}</a>{un} · ID <code>{user.telegram_id}</code>']
    if note:
        lines.append(f"💬 {_esc(note)}")
    lines += ["", _esc(c.get("question", ""))[:1500], ""]
    for i, o in enumerate(c.get("options", [])):
        mark = "✅" if i == c.get("correctOptionIndex") else "▫️"
        lines.append(f"{mark} {_esc(o)}")
    if c.get("explanation"):
        lines += ["", "📖 " + _esc(c["explanation"])[:1200]]
    if c.get("source"):
        lines.append("📚 " + _esc(c["source"])[:200])
    return {"text": "\n".join(lines)[:4000], "parse_mode": "HTML", "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": [[{"text": "🔎 Բացել հավելվածում", "url": f"{APP_LINK}?startapp=case_{cid}"}]]}}


@router.post("")
def report(request: Request, body: dict = Body(default={}), db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    cid = str(body.get("case_id") or "")[:64]
    if cid not in request.app.state.answer_key:
        raise HTTPException(404, "unknown case")
    note = str(body.get("note") or "").strip()[:300]
    if len(note) < 5:
        raise HTTPException(400, "note_required")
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
        from .bot import notify_owner_msg
        notify_owner_msg(report_message(n, cid, user, note))
    return {"ok": True}
