"""Օգտատերերի Telegram պրոֆիլի նկարները (փոքր չափ)՝ աղյուսակի և հավելվածի համար։

URL-ը ստորագրված է (uid + HMAC), որ հնարավոր չլինի հերթով բոլոր օգտատերերի նկարները վերցնել։
Բոտի token-ը երբեք չի հասնում client-ին. նկարը բեռնում և պահում է սերվերը։
"""
import hashlib
import hmac
import json
import logging
import time
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import User
from ..security import get_current_user

log = logging.getLogger("avatar")
router = APIRouter(tags=["avatar"])
TTL_OK, TTL_NONE, MAX_ITEMS = 24 * 3600, 6 * 3600, 2000
_cache: dict[int, tuple[float, bytes | None]] = {}


def _sig(uid: int) -> str:
    return hmac.new(("av:" + get_settings().bot_token).encode(), str(uid).encode(), hashlib.sha256).hexdigest()[:16]


def avatar_url(uid: int) -> str:
    return f"/api/avatar/{uid}-{_sig(uid)}.jpg"


def avatar_url_tg(telegram_id: int | None) -> str | None:
    """Նույնը՝ Telegram ID-ով (օր.՝ դուելի մասնակիցների համար)։"""
    if not telegram_id:
        return None
    k = f"t{telegram_id}"
    return f"/api/avatar/{k}-{_sig_s(k)}.jpg"


def _sig_s(k: str) -> str:
    return hmac.new(("av:" + get_settings().bot_token).encode(), k.encode(), hashlib.sha256).hexdigest()[:16]


def _fetch(telegram_id: int) -> bytes | None:
    from .bot import tg_call
    r = tg_call("getUserProfilePhotos", {"user_id": telegram_id, "limit": 1})
    photos = (r.get("result") or {}).get("photos") or []
    if not photos:
        return None
    sizes = sorted(photos[0], key=lambda s: s.get("width", 0))
    pick = next((s for s in sizes if s.get("width", 0) >= 150), sizes[-1])
    f = tg_call("getFile", {"file_id": pick["file_id"]}).get("result") or {}
    if not f.get("file_path"):
        return None
    url = f"https://api.telegram.org/file/bot{get_settings().bot_token}/{f['file_path']}"
    with urllib.request.urlopen(url, timeout=10) as resp:
        data = resp.read(300_000)
    return data or None


def get_photo(uid: int, telegram_id: int) -> bytes | None:
    now = time.time()
    hit = _cache.get(uid)
    if hit and now - hit[0] < (TTL_OK if hit[1] else TTL_NONE):
        return hit[1]
    try:
        data = _fetch(telegram_id)
    except Exception as e:
        log.info("avatar fetch failed for %s: %s", uid, e)
        data = hit[1] if hit else None
    if len(_cache) >= MAX_ITEMS:
        _cache.pop(next(iter(_cache)))
    _cache[uid] = (now, data)
    return data


@router.get("/api/avatar/me")
def my_avatar(user: User = Depends(get_current_user)):
    return {"url": avatar_url(user.id)}


@router.get("/api/avatar/{token}.jpg")
def avatar(token: str, db: Session = Depends(get_db)):
    uid_s, _, sig = token.partition("-")
    if uid_s.startswith("t") and uid_s[1:].isdigit():
        if not hmac.compare_digest(sig, _sig_s(uid_s)):
            raise HTTPException(404)
        tid = int(uid_s[1:])
        data = get_photo(-tid, tid)  # բացասական բանալի՝ cache-ում չխառնվի ներքին id-ների հետ
        if not data:
            return Response(status_code=404, headers={"Cache-Control": "public, max-age=21600"})
        return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    if not uid_s.isdigit() or not hmac.compare_digest(sig, _sig(int(uid_s))):
        raise HTTPException(404)
    user = db.get(User, int(uid_s))
    if user is None:
        raise HTTPException(404)
    data = get_photo(user.id, user.telegram_id)
    if not data:
        return Response(status_code=404, headers={"Cache-Control": "public, max-age=21600"})
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
