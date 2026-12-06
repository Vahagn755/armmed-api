"""Օրական քվիզ-հարցում Telegram ալիքում։ GitHub Actions-ը 10 րոպեն մեկ կանչում է /api/cron/channel-ը.
Սերվերն ինքն է որոշում ժամը (Երևանի ժամանակով), և յուրաքանչյուր ժամի համար գրառումը կատարվում է միայն մեկ անգամ։
Օգտագործվում են միայն ՆԵՐԿԱ ԱՆՎՃԱՐ քեյսերը (ոչ լիցենզիայի նախնական պատասխաններ)։
"""
import json
import logging
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import ChannelPost, SolvedCase, User
from ..services.entitlements import is_plus_case

log = logging.getLogger("channel")
router = APIRouter(tags=["channel"])
CHANNEL = os.getenv("CHANNEL_ID", "@high_medical_arm")
HOURS = sorted({int(h) for h in os.getenv("CHANNEL_HOURS", "11").split(",") if h.strip().isdigit()})
CATCH_UP = 3  # ժամ՝ եթե cron-ը ուշացել է
APP_LINK = "https://t.me/ArmMedQuiz_bot/MED_Quiz"


def _pool() -> list[dict]:
    out = []
    for path in sorted(Path(get_settings().cases_dir).glob("cases_*.json")):
        for c in json.loads(path.read_text(encoding="utf-8")):
            if is_plus_case(c["id"]) or not c.get("explanation") or c["id"].startswith("ecg_"):  # ԷԿԳ-ն առանց նկարի իմաստ չունի
                continue
            if len(c["question"]) <= 270 and 2 <= len(c["options"]) <= 10 and all(len(o) <= 100 for o in c["options"]):
                out.append(c)
    return out


def _poll(c: dict) -> dict:
    return {
        "chat_id": CHANNEL, "type": "quiz", "is_anonymous": True,
        "question": "🩺 Օրվա հարց՝ " + c["question"],
        "options": c["options"], "correct_option_id": c["correctOptionIndex"],
        "explanation": c["explanation"][:195],
        "reply_markup": {"inline_keyboard": [[{"text": "🩺 Շարունակիր հավելվածում", "url": APP_LINK}]]},
    }


@router.post("/api/cron/channel")
def cron_channel(db: Session = Depends(get_db)):
    from .bot import tg_call
    now = datetime.now(ZoneInfo(get_settings().timezone))
    slot = next((h for h in HOURS if h <= now.hour < h + CATCH_UP and now.hour >= h), None)
    if slot is None:
        return {"posted": 0, "skipped": "no_slot"}
    if db.scalar(select(ChannelPost).where(ChannelPost.slot_date == now.date(), ChannelPost.slot_hour == slot)):
        return {"posted": 0, "skipped": "already"}
    pool = _pool()
    used = set(db.scalars(select(ChannelPost.case_id)))
    fresh = [c for c in pool if c["id"] not in used]
    if not fresh:  # շրջանը ավարտվեց՝ սկսում ենք նորից
        fresh = pool
    if not fresh:
        return {"posted": 0, "skipped": "empty"}
    c = random.choice(fresh)
    row = ChannelPost(slot_date=now.date(), slot_hour=slot, case_id=c["id"])
    db.add(row)
    try:
        db.commit()  # անհրաժեշտության դեպքում բազան արգելափակում է կրկնակի գրառումը
    except IntegrityError:
        db.rollback()
        return {"posted": 0, "skipped": "race"}
    try:
        tg_call("sendPoll", _poll(c))
    except Exception as e:  # օրինակ՝ բոտը ալիքի ադմին չէ
        log.warning("channel post failed: %s", e)
        db.delete(row)
        db.commit()
        return {"posted": 0, "error": str(e)[:120]}
    return {"posted": 1, "case": c["id"]}



WEEKLY_HOUR = int(os.getenv("WEEKLY_HOUR", "20"))   # կիրակի, Երևանի ժամանակով


def weekly_text(rows: list) -> str:
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    lines = ["🏆 Շաբաթվա լավագույնները", ""]
    for i, (name, pts) in enumerate(rows):
        lines.append(f"{medals[i]} {name} — {pts} միավոր")
    lines += ["", "Դու էլ կարող ես հայտնվել այստեղ՝ սովորիր ամեն օր 👇"]
    return "\n".join(lines)


@router.post("/api/cron/weekly")
def cron_weekly(db: Session = Depends(get_db)):
    """Կիրակի երեկոյան՝ վերջին 7 օրվա լավագույն 5-ը (թաքնված օգտատերերը չեն ներառվում)։"""
    from .bot import tg_call
    now = datetime.now(ZoneInfo(get_settings().timezone))
    if now.weekday() != 6 or not (WEEKLY_HOUR <= now.hour < WEEKLY_HOUR + CATCH_UP):
        return {"posted": 0, "skipped": "no_slot"}
    if db.scalar(select(ChannelPost).where(ChannelPost.slot_date == now.date(), ChannelPost.slot_hour == WEEKLY_HOUR)):
        return {"posted": 0, "skipped": "already"}
    since = now.astimezone(timezone.utc) - timedelta(days=7)
    pts = func.sum(SolvedCase.points)
    top = db.execute(select(User.first_name, User.username, pts).join(SolvedCase, SolvedCase.user_id == User.id)
                     .where(SolvedCase.solved_at >= since, User.is_hidden.is_(False))
                     .group_by(User.id).order_by(pts.desc()).limit(5)).all()
    rows = [((fn or un or "Անանուն"), int(p)) for fn, un, p in top if p and p > 0]
    if len(rows) < 3:
        return {"posted": 0, "skipped": "too_few"}
    row = ChannelPost(slot_date=now.date(), slot_hour=WEEKLY_HOUR, case_id="weekly")
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"posted": 0, "skipped": "race"}
    try:
        tg_call("sendMessage", {"chat_id": CHANNEL, "text": weekly_text(rows),
                                "reply_markup": {"inline_keyboard": [[{"text": "🩺 Բացել QuizMD", "url": APP_LINK}]]}})
    except Exception as e:
        log.warning("weekly post failed: %s", e)
        db.delete(row)
        db.commit()
        return {"posted": 0, "error": str(e)[:120]}
    return {"posted": 1, "top": len(rows)}
