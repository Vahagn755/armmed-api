"""Դեղատան մրցույթ՝ մեկ հղում, շատ մասնակից։ Ամեն մեկը խաղում է մեկ անգամ՝ 60 վրկ, նույն դեղերը (seed)։
Միավոր = ճիշտ − սխալ, ոչ-ոքիի դեպքում՝ քիչ սխալ։"""
import os
import secrets
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import PharmRoom, PharmRoomEntry, User
from ..security import get_current_user
from .admin import owner_only
from .avatar import avatar_url_tg

router = APIRouter(prefix="/api/rooms", tags=["rooms"])
BOT_USERNAME = os.getenv("BOT_USERNAME", "ArmMedQuiz_bot")
MINIAPP_SHORT = os.getenv("MINIAPP_SHORT_NAME", "MED_Quiz")
ROUND_SECONDS = 60
RESTART_AFTER = 90  # եթե սկսել է, բայց 90 վրկ-ից հետո էլ չի ավարտել (փակել է հավելվածը), թույլ ենք տալիս նորից


class RoomCreate(BaseModel):
    seed: int = Field(ge=1, le=2**31 - 1)
    hours: int = Field(default=24, ge=1, le=168)


class RoomResult(BaseModel):
    ok: int = Field(ge=0, le=60)
    wrong: int = Field(ge=0, le=120)


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _now():
    return datetime.now(timezone.utc)


def _get(db: Session, code: str) -> PharmRoom:
    r = db.scalar(select(PharmRoom).where(PharmRoom.code == code))
    if r is None:
        raise HTTPException(404, "room_not_found")
    return r


def _view(db: Session, r: PharmRoom, tid: int) -> dict:
    rows = db.scalars(select(PharmRoomEntry).where(PharmRoomEntry.room_id == r.id, PharmRoomEntry.score.is_not(None))).all()
    rows.sort(key=lambda e: (-e.score, e.wrong))
    mine = db.scalar(select(PharmRoomEntry).where(PharmRoomEntry.room_id == r.id, PharmRoomEntry.telegram_id == tid))
    closed = _aware(r.ends_at) <= _now()
    state = "none" if mine is None else ("done" if mine.score is not None else "started")
    return {
        "code": r.code, "kind": "room", "weekly": r.code.startswith("w") and r.creator_id == 0, "seed": r.seed, "closed": closed,
        "link": f"https://t.me/{BOT_USERNAME}/{MINIAPP_SHORT}?startapp=room_{r.code}",
        "ends_at": _aware(r.ends_at).isoformat(), "secs_left": max(0, int((_aware(r.ends_at) - _now()).total_seconds())),
        "creator": r.creator_name, "total": len(rows), "my_state": state,
        "my_rank": next((i + 1 for i, e in enumerate(rows) if e.telegram_id == tid), None),
        "entries": [{"name": e.name or "Անանուն", "avatar": avatar_url_tg(e.telegram_id), "score": e.score, "wrong": e.wrong,
                     "me": e.telegram_id == tid} for e in rows[:50]],
    }


@router.post("")
def create_room(body: RoomCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = PharmRoom(code=secrets.token_urlsafe(6).replace("-", "a").replace("_", "b"), creator_id=user.telegram_id,
                  creator_name=user.first_name or "", seed=body.seed, ends_at=_now() + timedelta(hours=body.hours))
    db.add(r)
    db.commit()
    return _view(db, r, user.telegram_id)


YER = ZoneInfo("Asia/Yerevan")


def _week_bounds(now=None):
    """Շաբաթը սկսվում է երկուշաբթի 00:00-ին (Երևանի ժամով)։"""
    n = (now or _now()).astimezone(YER)
    start = (n - timedelta(days=n.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=7)


# Առաջին մրցույթը երկար է (2 շաբաթ)՝ կոդ → ավարտի ժամանակ (Երևանի ժամով)
EXTEND_UNTIL = {"w202650": datetime(2026, 12, 24, 0, 0, tzinfo=ZoneInfo("Asia/Yerevan"))}


def _extended_active(db: Session, code_now: str):
    """Եթե ընթացքի մեջ է երկարաձգված մրցույթ, որի կոդը ընթացիկ շաբաթվանից հին է՝ վերադարձնում է նրա կոդը։"""
    for code, end in EXTEND_UNTIL.items():
        if code < code_now and _now() < end.astimezone(timezone.utc):
            return code
    return None


def _week_code(start: datetime) -> str:
    y, w, _ = start.isocalendar()
    return f"w{y}{w:02d}"


def _weekly_room(db: Session, start: datetime, end: datetime, create: bool) -> PharmRoom | None:
    code = _week_code(start)
    if code in EXTEND_UNTIL:
        end = EXTEND_UNTIL[code]
    r = db.scalar(select(PharmRoom).where(PharmRoom.code == code))
    if r is not None and code in EXTEND_UNTIL and _aware(r.ends_at) != end.astimezone(timezone.utc):
        r.ends_at = end.astimezone(timezone.utc)
        db.commit()
    if r is None and create:
        y, w, _ = start.isocalendar()
        r = PharmRoom(code=code, creator_id=0, creator_name="MedQuiz", seed=(y * 100 + w) * 7919 % (2**31 - 1) + 1,
                      ends_at=end.astimezone(timezone.utc))
        db.add(r)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            r = db.scalar(select(PharmRoom).where(PharmRoom.code == code))
    return r


@router.get("/weekly")
def weekly(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Շաբաթական ընդհանուր մրցույթ. ամեն երկուշաբթի նոր դեղեր և դատարկ աղյուսակ։"""
    start, end = _week_bounds()
    ext = _extended_active(db, _week_code(start))
    if ext:  # երկարաձգված առաջին մրցույթը դեռ ընթանում է
        y, w = int(ext[1:5]), int(ext[5:])
        from datetime import date as _d
        mon = datetime.combine(_d.fromisocalendar(y, w, 1), datetime.min.time(), tzinfo=YER)
        start, end = mon, mon + timedelta(days=7)
    r = _weekly_room(db, start, end, True)
    v = _view(db, r, user.telegram_id)
    v["weekly"] = True
    prev = _weekly_room(db, start - timedelta(days=7), start, False)
    if prev is not None:
        pv = _view(db, prev, user.telegram_id)
        v["prev"] = {"code": prev.code, "total": pv["total"], "top": pv["entries"][:3]}
    return v


@router.get("/{code}")
def get_room(code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _view(db, _get(db, code), user.telegram_id)


@router.post("/{code}/start")
def start_room(code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = _get(db, code)
    if _aware(r.ends_at) <= _now():
        raise HTTPException(409, "room_closed")
    e = db.scalar(select(PharmRoomEntry).where(PharmRoomEntry.room_id == r.id, PharmRoomEntry.telegram_id == user.telegram_id))
    if e is None:
        db.add(PharmRoomEntry(room_id=r.id, telegram_id=user.telegram_id, name=user.first_name or "", started_at=_now()))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "already_started")
    elif e.score is not None:
        raise HTTPException(409, "already_played")
    elif (_now() - _aware(e.started_at)).total_seconds() > RESTART_AFTER:
        e.started_at = _now()
        db.commit()
    else:
        raise HTTPException(409, "already_started")
    return {"ok": True, "seed": r.seed}


@router.post("/{code}/result")
def room_result(code: str, body: RoomResult, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = _get(db, code)
    e = db.scalar(select(PharmRoomEntry).where(PharmRoomEntry.room_id == r.id, PharmRoomEntry.telegram_id == user.telegram_id))
    if e is None:
        raise HTTPException(400, "not_started")
    if e.score is not None:
        raise HTTPException(409, "already_played")
    if (_now() - _aware(e.started_at)).total_seconds() < ROUND_SECONDS - 5:
        raise HTTPException(400, "too_early")
    e.score, e.wrong = body.ok - body.wrong, body.wrong
    db.commit()
    return _view(db, r, user.telegram_id)


@router.delete("/{code}/my-entry")
def delete_my_entry(code: str, db: Session = Depends(get_db), user: User = Depends(owner_only)):
    """Միայն սեփականատիրոջ համար՝ ջնջել իր արդյունքը (թեստերից հետո)։"""
    r = _get(db, code)
    e = db.scalar(select(PharmRoomEntry).where(PharmRoomEntry.room_id == r.id, PharmRoomEntry.telegram_id == user.telegram_id))
    if e is not None:
        db.delete(e)
        db.commit()
    return _view(db, r, user.telegram_id)
