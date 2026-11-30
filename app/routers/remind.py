"""Օրական հիշեցում (opt-in). օգտատերը միացնում է հավելվածում, իսկ GitHub Actions-ը ժամանակ առ ժամանակ կանչում է /api/cron/remind-ը։

Cron endpoint-ը գաղտնի բանալի չի պահանջում, քանի որ անվնաս է. նա ուղարկում է հիշեցում միայն համաձայնած օգտատերերին,
միայն երեկոյան ժամերին (Երևանի ժամանակով) և օրը առավելագույնը մեկ անգամ։
"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Reminder, User
from ..security import get_current_user

log = logging.getLogger("remind")
router = APIRouter(tags=["remind"])
HOUR_FROM, HOUR_TO = 18, 22  # Երևանի ժամանակ
BATCH = 200


class RemindIn(BaseModel):
    enabled: bool


@router.get("/api/remind")
def get_remind(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.scalar(select(Reminder).where(Reminder.telegram_id == user.telegram_id))
    return {"enabled": bool(r and r.enabled)}


@router.put("/api/remind")
def put_remind(body: RemindIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.scalar(select(Reminder).where(Reminder.telegram_id == user.telegram_id))
    if r is None:
        db.add(Reminder(telegram_id=user.telegram_id, enabled=body.enabled))
    else:
        r.enabled = body.enabled
    db.commit()
    return {"enabled": body.enabled}


def _text(user: User) -> str:
    if user.streak_days >= 2:
        return f"🔥 Քո շարքը {user.streak_days} օր է։ Այսօր դեռ քեյս չես լուծել. մի կորցրու շարքը, մեկ քեյսը 2 րոպե է։"
    return "🩺 Այսօրվա քեյսը քեզ է սպասում։ Մեկ քեյսը 2 րոպե է, բացիր և շարունակիր սովորել։"


@router.post("/api/cron/remind")
def cron_remind(db: Session = Depends(get_db)):
    from .bot import WEBAPP_URL, tg_call
    tz = ZoneInfo(get_settings().timezone)
    now = datetime.now(tz)
    if not (HOUR_FROM <= now.hour < HOUR_TO):
        return {"sent": 0, "skipped": "outside_hours"}
    today = now.date()
    rows = db.execute(
        select(Reminder, User).join(User, User.telegram_id == Reminder.telegram_id)
        .where(Reminder.enabled.is_(True))
        .where((Reminder.last_sent.is_(None)) | (Reminder.last_sent != today))
        .where((User.last_active_date.is_(None)) | (User.last_active_date != today))
        .limit(BATCH)
    ).all()
    sent = 0
    for rem, user in rows:
        rem.last_sent = today
        try:
            tg_call("sendMessage", {
                "chat_id": rem.telegram_id, "text": _text(user),
                "reply_markup": {"inline_keyboard": [[{"text": "🩺 Բացել քվիզը", "web_app": {"url": WEBAPP_URL}}]]},
            })
            sent += 1
        except Exception as e:  # բոտը արգելափակված է և այլն՝ այլևս չենք փորձում
            log.info("remind failed for %s: %s", rem.telegram_id, e)
            if "403" in str(e) or "400" in str(e):
                rem.enabled = False
    db.commit()
    return {"sent": sent}
