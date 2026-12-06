import os

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..security import get_current_user
from ..services import referral as ref_svc

router = APIRouter(prefix="/api/referral", tags=["referral"])
BOT_USERNAME = os.getenv("BOT_USERNAME", "ArmMedQuiz_bot")
APP_NAME = os.getenv("MINIAPP_NAME", "MED_Quiz")


@router.get("/me")
def me(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    out = ref_svc.my_status(db, user)
    out["link"] = f"https://t.me/{BOT_USERNAME}/{APP_NAME}?startapp=ref_{user.telegram_id}"
    return out


@router.post("/claim")
def claim(body: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Հավելվածը կանչում է մեկ անգամ, երբ բացվել է ref_<id> հղումով։"""
    raw = str(body.get("ref") or "")
    if raw.startswith("ref_"):
        raw = raw[4:]
    if not raw.isdigit() or len(raw) > 15:
        return {"result": "bad"}
    return {"result": ref_svc.claim(db, user, int(raw))}
