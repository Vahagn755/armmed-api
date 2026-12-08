from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

import json

from fastapi import HTTPException
from sqlalchemy import select

from ..database import get_db
from ..models import Progress, User
from ..schemas import MyStats, PlayerRow, TopResponse, VisibilityIn
from ..security import get_current_user
from ..services import leaderboard as lb
from .avatar import avatar_url

from datetime import datetime, timedelta, timezone


def _live_streak(u) -> int:
    """Շարքը հաշվվում է միայն եթե վերջին ակտիվությունը այսօր կամ երեկ է։"""
    if not u.last_active_date:
        return 0
    return u.streak_days if u.last_active_date >= (datetime.now(timezone.utc) + timedelta(hours=4)).date() - timedelta(days=1) else 0


router = APIRouter(prefix="/api/leaderboard", tags=["leaderboard"])


def _my_stats(db: Session, user: User) -> MyStats:
    return MyStats(
        rank=lb.get_rank(db, user),
        total_players=lb.total_players(db),
        first_name=user.first_name,
        username=user.username,
        total_score=user.total_score,
        cases_solved=user.cases_solved,
        streak_days=_live_streak(user),
        is_hidden=user.is_hidden,
        avatar=avatar_url(user.id),
    )


@router.get("/top", response_model=TopResponse)
def top_players(
    limit: int = Query(50, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Լավագույն 50 խաղացողները + ընթացիկ օգտատիրոջ դիրքը։"""
    rows = lb.get_top(db, limit)
    players = [
        PlayerRow(
            uid=u.id,
            rank=i,
            name=u.first_name or u.username or "Անանուն",
            username=u.username,
            total_score=u.total_score,
            cases_solved=u.cases_solved,
            streak_days=_live_streak(u),
            is_me=(u.id == user.id),
            avatar=avatar_url(u.id),
        )
        for i, u in enumerate(rows, start=1)
    ]
    return TopResponse(
        updated_at=datetime.now(timezone.utc),
        total_players=lb.total_players(db),
        players=players,
        me=_my_stats(db, user),
    )


@router.get("/me", response_model=MyStats)
def my_rank(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """«Դիրք #42՝ 1500 խաղացողից» + անձնական վիճակագրություն։"""
    return _my_stats(db, user)


@router.patch("/me/visibility", response_model=MyStats)
def set_visibility(body: VisibilityIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Թույլ է տալիս օգտատիրոջը թաքնվել ընդհանուր աղյուսակից։"""
    user.is_hidden = body.is_hidden
    db.commit()
    return _my_stats(db, user)


def _int(v, hi=10**7) -> int:
    try:
        return max(0, min(int(v), hi))
    except (TypeError, ValueError):
        return 0


@router.get("/user/{uid}")
def public_profile(uid: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Այլ խաղացողի հանրային պրոֆիլ։ Թաքցրածները (is_hidden) չեն երևում, բացի իրենցից։"""
    u = db.get(User, uid)
    if u is None or (u.is_hidden and u.id != user.id):
        raise HTTPException(404, "not_found")
    prog = db.scalar(select(Progress).where(Progress.telegram_id == u.telegram_id))
    data = {}
    if prog:
        try:
            data = json.loads(prog.data) or {}
        except ValueError:
            data = {}
    total = _int(data.get("totalAns"))
    ok = min(_int(data.get("totalOk")), total)
    ach = data.get("ach") if isinstance(data.get("ach"), dict) else {}
    return {
        "uid": u.id,
        "name": u.first_name or u.username or "Անանուն",
        "username": u.username,
        "avatar": avatar_url(u.id),
        "rank": lb.get_rank(db, u) if not u.is_hidden else None,
        "total_players": lb.total_players(db),
        "total_score": u.total_score,
        "cases_solved": u.cases_solved,
        "streak_days": _live_streak(u),
        "answered": total,
        "correct": ok,
        "ach": [k for k in list(ach)[:60] if isinstance(k, str) and len(k) < 40],
        "is_me": u.id == user.id,
    }
