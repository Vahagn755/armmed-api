import os
import re
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..cases import load_lic_answers
from ..config import get_settings
from ..database import get_db
from ..models import User
from ..security import get_current_user
from ..services import entitlements as plus_svc
from .bot import tg_call

router = APIRouter(prefix="/api/plus", tags=["plus"])

PLAN_TITLES = {"1m": "QuizMD Plus · 1 ամիս", "3m": "QuizMD Plus · 3 ամիս", "12m": "QuizMD Plus · 12 ամիս"}


@router.get("/me")
def me(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    st = plus_svc.plus_status(db, user.telegram_id)
    return {
        "is_plus": st["active"],
        "lifetime": st["lifetime"],
        "until": st["until"].isoformat() if st["until"] else None,
        "price_stars": plus_svc.PRICE_1M,
        "plans": [{"id": k, "days": v["days"], "stars": v["stars"], "recurring": v["recurring"]} for k, v in plus_svc.PLANS.items()],
        "free_per_specialty": plus_svc.FREE_PER_SPECIALTY,
    }


@router.post("/invoice")
def invoice(body: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Ստեղծում է Telegram Stars (XTR) հաշիվ-հղում. հավելվածը բացում է այն tg.openInvoice-ով։"""
    plan = str(body.get("plan") or "1m")
    if plan not in plus_svc.PLANS:
        raise HTTPException(400, "unknown plan")
    st = plus_svc.plus_status(db, user.telegram_id)
    if st["lifetime"]:
        return {"already": True}
    cfg = plus_svc.PLANS[plan]
    payload = {
        "title": PLAN_TITLES[plan],
        "description": "Բոլոր քեյսերը, սխալների վրա աշխատանք, քննական ռեժիմ և նոր ուղղություններ։",
        "payload": f"plus:{user.telegram_id}:{plan}",
        "provider_token": "",
        "currency": "XTR",
        "prices": [{"label": PLAN_TITLES[plan], "amount": cfg["stars"]}],
    }
    if cfg["recurring"]:
        payload["subscription_period"] = plus_svc.SUBSCRIPTION_PERIOD
    try:
        res = tg_call("createInvoiceLink", payload)
    except Exception:
        raise HTTPException(502, "Telegram invoice failed")
    return {"already": False, "link": res.get("result"), "plan": plan}


BOT_USERNAME = os.getenv("BOT_USERNAME", "ArmMedQuiz_bot")


def _gift_link(code: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=gift_{code}"


@router.post("/gift-invoice")
def gift_invoice(body: dict = Body(default={}), user: User = Depends(get_current_user)):
    """Նվերի հաշիվ (մեկանգամյա վճարում, առանց ավտոերկարացման)։"""
    plan = str(body.get("plan") or "3m")
    if plan not in plus_svc.PLANS:
        raise HTTPException(400, "unknown plan")
    cfg = plus_svc.PLANS[plan]
    try:
        res = tg_call("createInvoiceLink", {
            "title": "🎁 Նվեր՝ " + PLAN_TITLES[plan],
            "description": "Plus նվեր ընկերոջդ. վճարումից հետո կստանաս հղում, որը կարող ես ուղարկել նրան։",
            "payload": f"gift:{user.telegram_id}:{plan}",
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": "🎁 " + PLAN_TITLES[plan], "amount": cfg["stars"]}],
        })
    except Exception:
        raise HTTPException(502, "Telegram invoice failed")
    return {"link": res.get("result"), "plan": plan}


@router.get("/gifts")
def my_gifts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"gifts": [
        {"code": g.code, "plan": g.plan, "link": _gift_link(g.code), "redeemed": g.redeemed_by is not None,
         "created_at": g.created_at.isoformat() if g.created_at else None}
        for g in plus_svc.list_gifts(db, user.telegram_id)
    ]}


# ---------- Լիցենզիայի ուղղությունների առանձին գնում ----------
_lic_cache: dict[str, dict] = {}


@router.get("/lic/me")
def lic_me(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"owned": plus_svc.lic_owned(db, user.telegram_id), "price_stars": plus_svc.LIC_PRICE_STARS,
            "free": plus_svc.LIC_FREE, "plus_unlocks": False,
            "all": plus_svc.lic_all_access(db, user.telegram_id)}


@router.post("/lic/invoice")
def lic_invoice(body: dict = Body(default={}), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    spec = str(body.get("spec") or "")
    if spec not in plus_svc.LIC_SPECS:
        raise HTTPException(400, "unknown spec")
    if spec in plus_svc.lic_owned(db, user.telegram_id):
        return {"already": True}
    title = "Լիցենզիայի քննություն · ամբողջ ուղղությունը"
    try:
        res = tg_call("createInvoiceLink", {
            "title": title,
            "description": "Այս ուղղության բոլոր հարցերը՝ ճիշտ պատասխաններով, մեկանգամյա վճարով, ընդմիշտ։",
            "payload": f"lic:{user.telegram_id}:{spec}",
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": title, "amount": plus_svc.LIC_PRICE_STARS}],
        })
    except Exception:
        raise HTTPException(502, "Telegram invoice failed")
    return {"already": False, "link": res.get("result"), "spec": spec}


@router.get("/lic/answers/{spec}")
def lic_answers(spec: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Ճիշտ պատասխանները տրվում են միայն սերվերից և միայն իրավասու օգտատիրոջը (գնած կամ հին Plus-ով)։"""
    if spec not in plus_svc.LIC_SPECS:
        raise HTTPException(404, "unknown spec")
    if not (plus_svc.lic_all_access(db, user.telegram_id) or spec in plus_svc.lic_owned(db, user.telegram_id)):
        raise HTTPException(403, "lic_required")
    if spec not in _lic_cache:
        _lic_cache[spec] = load_lic_answers(get_settings().cases_dir, spec)
    return {"answers": _lic_cache[spec]}


_plus_ans_cache: dict | None = None


@router.get("/answers")
def plus_answers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Plus քեյսերի (ուղղության առաջին 5-ից հետո) ճիշտ պատասխանները և բացատրությունները՝ միայն Plus-ի համար։
    Հավելվածի HTML-ում այս պատասխանները չկան, որպեսզի հանրային ֆայլից չկարդացվեն։"""
    global _plus_ans_cache
    if not plus_svc.user_has_plus(db, user.telegram_id):
        raise HTTPException(403, "plus_required")
    if _plus_ans_cache is None:
        import json
        out = {}
        for path in sorted(Path(get_settings().cases_dir).glob("*.json")):
            if path.name.startswith("lic_"):
                continue
            for c in json.loads(path.read_text(encoding="utf-8")):
                if plus_svc.is_plus_case(c["id"]):
                    out[c["id"]] = {"c": c["correctOptionIndex"], "why": c.get("explanation") or ""}
        _plus_ans_cache = out
    return {"answers": _plus_ans_cache}


# ---------- Բժշկական անգլերեն. 2–6-րդ դասերի ձայնը՝ միայն Plus-ի համար ----------
_ENG_DIR = Path(__file__).resolve().parents[2] / "audio_eng"


@router.get("/eng/audio/{name}")
def eng_audio(name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not re.fullmatch(r"[2-6]_\d{2}\.mp3", name):
        raise HTTPException(404, "not found")
    if not plus_svc.user_has_plus(db, user.telegram_id):
        raise HTTPException(403, "plus_required")
    path = _ENG_DIR / name
    if not path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})
