"""Telegram-բոտի ողջույնը՝ /start-ին պատասխանում է հաղորդագրությամբ և «Բացել» կոճակով։

Webhook-ը գրանցվում է ինքնաբերաբար սերվերի մեկնարկի ժամանակ (setWebhook)։
"""
import hashlib
import hmac
import json
import logging
import os
import threading
import urllib.request

from fastapi import APIRouter, Header, HTTPException, Request

from ..config import get_settings

log = logging.getLogger("bot")
router = APIRouter()

WEBAPP_URL = os.getenv("WEBAPP_URL", "https://vahagn755.github.io/QUIZ-ARMMED/")
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://armmed-api.onrender.com")

WELCOME = (
    "Բարև! Սա ARMMEDQUIZBOT-ն է 🩺\n"
    "Բժշկական քեյս-քվիզներ ուսանողների և բժիշկների համար. սրտաբանություն, նյարդաբանություն, "
    "թոքաբանություն, շտապ օգնություն և այլ ուղղություններ։\n\n"
    "Սեղմիր «Բացել քվիզը» կոճակը ներքևում՝ կամ ընտրացանկի կոճակը այս չաթի ներքևում։"
)


SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "")  # օր.՝ @your_username (Render-ում կարելի է դնել)
PAYSUPPORT = (
    "💳 Վճարումներ և վերադարձ\n\n"
    "• Վճարումը կատարվում է Telegram Stars-ով։ Հասանելիությունը բացվում է անմիջապես։\n"
    "• Եթե վճարեցիր, բայց բաժինը չբացվեց, կամ պատահաբար գնեցիր, գրիր այստեղ՝ պատասխանելով այս հաղորդագրությանը կամ գրիր ադմինին"
    + (f" ({SUPPORT_CONTACT})" if SUPPORT_CONTACT else "") + "։\n"
    "• Վերադարձ հնարավոր է գնումից հետո 7 օրվա ընթացքում, եթե օգտվածությունը աննշան է։ Վերադարձվելու դեպքում հասանելիությունը ավտոմատ փակվում է։\n"
    "• Plus-ի ամսական բաժանորդագրությունը չեղարկելու համար՝ Telegram → Կարգավորումներ → Բաժանորդագրություններ։"
)
TERMS = (
    "📄 Պայմաններ\n\n"
    "• Հավելվածը ուսումնական նպատակով է և չի փոխարինում պրոտոկոլներին, բժշկի որոշմանը կամ պաշտոնական ուսումնական նյութերին։\n"
    "• Հարցերի և պատասխանների մի մասը (հատկապես լիցենզիայի քննության բաժինը) նախնական է և կարող է սխալներ պարունակել։ Սխալ նկատելու դեպքում գրիր մեզ։\n"
    "• Վճարովի հասանելիությունը անձնական է և չի փոխանցվում։\n"
    "• Աղյուսակում ցուցադրվում է քո անունը. կարող ես թաքցնել քեզ հավելվածի աղյուսակի բաժնում։"
)
HELP = "🩺 /start՝ բացել քվիզը\n💳 /paysupport՝ վճարումներ և վերադարձ\n📄 /terms՝ պայմաններ"


def _secret() -> str:
    # webhook-ի գաղտնի նշան՝ ստացվում է բոտի token-ից (նոր env փոփոխական պետք չէ)
    return hashlib.sha256(("wh:" + get_settings().bot_token).encode()).hexdigest()[:48]


def tg_call(method: str, payload: dict) -> dict:
    url = f"https://api.telegram.org/bot{get_settings().bot_token}/{method}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode() or "{}")


_call = tg_call


_OWNER_ID: int | None = None


def _owner_id() -> int | None:
    """Տիրոջ Telegram ID. ADMIN_ID env-ից, կամ ալիքի ստեղծողից (բոտը ալիքում ադմին է)։"""
    global _OWNER_ID
    if _OWNER_ID:
        return _OWNER_ID
    env = os.getenv("ADMIN_ID", "").strip()
    if env.lstrip("-").isdigit():
        _OWNER_ID = int(env)
        return _OWNER_ID
    try:
        from .channel import CHANNEL
        r = _call("getChatAdministrators", {"chat_id": CHANNEL})
        for a in r.get("result", []):
            if a.get("status") == "creator":
                _OWNER_ID = int(a["user"]["id"])
                return _OWNER_ID
    except Exception as e:
        log.warning("owner lookup failed: %s", e)
    return None


def notify_owner(text: str) -> None:
    def run():
        oid = _owner_id()
        if not oid:
            return
        try:
            _call("sendMessage", {"chat_id": oid, "text": text})
        except Exception as e:
            log.warning("owner notify failed: %s", e)
    threading.Thread(target=run, daemon=True).start()


def notify_owner_msg(payload: dict) -> None:
    """Ինչպես notify_owner, բայց ամբողջական sendMessage payload-ով (HTML, կոճակներ)։"""
    def run():
        oid = _owner_id()
        if not oid:
            return
        try:
            _call("sendMessage", dict(payload, chat_id=oid))
        except Exception as e:
            log.warning("owner notify failed: %s", e)
    threading.Thread(target=run, daemon=True).start()


def _esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


ADMIN_CMDS = ("/users", "/top", "/find", "/stats", "/admin", "/reports")
ADMIN_HELP = ("👑 Ադմին հրամաններ (միայն քեզ համար)\n"
              "/users — վերջին ակտիվ մասնակիցները (/users 2 — հաջորդ էջը)\n"
              "/top — ամենաշատ միավորներով\n"
              "/find անուն կամ @username կամ ID — որոնում\n"
              "/stats — ընդհանուր թվեր\n"
              "/reports — ամենաշատ «սխալ է» նշված քեյսերը\n\n"
              "Անվան վրա սեղմելով բացվում է մասնակցի Telegram պրոֆիլը (եթե նրա գաղտնիության կարգավորումները թույլ են տալիս)։")


def _admin_reply(cmd: str, arg: str) -> str:
    from datetime import date, datetime, timedelta, timezone
    from sqlalchemy import func, or_, select
    from ..database import SessionLocal
    from ..models import User
    from ..services.entitlements import user_has_plus
    db = SessionLocal()
    try:
        if cmd == "/admin":
            return ADMIN_HELP
        if cmd == "/reports":
            from ..models import Report
            from .report import case_text
            rows = db.execute(select(Report.case_id, func.count(Report.id)).group_by(Report.case_id)
                              .order_by(func.count(Report.id).desc()).limit(15)).all()
            if not rows:
                return "Դեռ ոչ մի նշում չկա։"
            return "⚠️ Ամենաշատ նշված քեյսերը\n" + "\n".join(
                f"{n}× <code>{_esc(c)}</code> — {_esc(case_text(c)[:90])}" for c, n in rows)
        if cmd == "/stats":
            today = date.today()
            tot = db.scalar(select(func.count(User.id))) or 0
            act1 = db.scalar(select(func.count(User.id)).where(User.last_active_date >= today - timedelta(days=1))) or 0
            act7 = db.scalar(select(func.count(User.id)).where(User.last_active_date >= today - timedelta(days=7))) or 0
            played = db.scalar(select(func.count(User.id)).where(User.total_score > 0)) or 0
            new7 = db.scalar(select(func.count(User.id)).where(User.created_at >= datetime.now(timezone.utc) - timedelta(days=7))) or 0
            from ..models import Referral
            refs = db.scalar(select(func.count(Referral.id)).where(Referral.status == "rewarded")) or 0
            return (f"📊 Ընդհանուր\nՀրավերով պարգևատրված՝ {refs}\nՄասնակիցներ՝ {tot}\nԽաղացել են (միավոր >0)՝ {played}\n"
                    f"Ակտիվ վերջին 24 ժ՝ {act1}\nԱկտիվ վերջին 7 օր՝ {act7}\nՆոր՝ վերջին 7 օր՝ {new7}")
        q = select(User)
        page = 1
        if cmd == "/users":
            page = int(arg) if arg.isdigit() and int(arg) > 0 else 1
            q = q.order_by(User.updated_at.desc())
            title = f"🕘 Վերջին ակտիվները (էջ {page})"
        elif cmd == "/top":
            q = q.order_by(User.total_score.desc())
            title = "🏆 Ամենաշատ միավորներով"
        else:
            a = arg.lstrip("@").strip()
            if not a:
                return "Գրիր՝ /find անուն, @username կամ ID"
            conds = [User.first_name.ilike(f"%{a}%"), User.username.ilike(f"%{a}%")]
            if a.isdigit():
                conds.append(User.telegram_id == int(a))
            q = q.where(or_(*conds)).order_by(User.total_score.desc())
            title = f"🔎 «{_esc(a)}»"
        users = list(db.scalars(q.offset((page - 1) * 25).limit(25)))
        if not users:
            return title + "\nՈչինչ չգտնվեց։"
        lines = [title]
        for i, u in enumerate(users, (page - 1) * 25 + 1):
            name = _esc(u.first_name or u.username or "Անանուն")
            un = f" @{_esc(u.username)}" if u.username else ""
            plus = " ⭐Plus" if user_has_plus(db, u.telegram_id) else ""
            last = u.last_active_date.strftime("%d.%m") if u.last_active_date else "—"
            lines.append(f'{i}. <a href="tg://user?id={u.telegram_id}">{name}</a>{un}{plus}\n'
                         f"   ID <code>{u.telegram_id}</code> · {u.total_score}⭐ · {u.cases_solved} քեյս · վերջին՝ {last}")
        if cmd == "/users" and len(users) == 25:
            lines.append(f"\nՀաջորդ էջ՝ /users {page + 1}")
        return "\n".join(lines)
    finally:
        db.close()


def _who(u: dict) -> str:
    name = (u.get("first_name") or "") + (" " + u["last_name"] if u.get("last_name") else "")
    return (name.strip() or "Օգտատեր") + (f" (@{u['username']})" if u.get("username") else "") + f" · id {u.get('id')}"


def register_webhook() -> None:
    def run():
        try:
            _call("setWebhook", {
                "url": PUBLIC_URL.rstrip("/") + "/telegram/webhook",
                "secret_token": _secret(),
                "allowed_updates": ["message", "pre_checkout_query", "callback_query"],
            })
            log.info("Telegram webhook registered")
            _call("setMyCommands", {"commands": [
                {"command": "start", "description": "Բացել քվիզը"},
                {"command": "paysupport", "description": "Վճարումներ և վերադարձ"},
                {"command": "terms", "description": "Պայմաններ"},
            ]})
        except Exception as e:  # սերվերը չպետք է ընկնի
            log.warning("setWebhook failed: %s", e)
    threading.Thread(target=run, daemon=True).start()


def _parse_payload(payload: str, payer):
    """'plus:{id}' (հին) կամ 'plus:{id}:{plan}' → (id, plan|None); սխալ դեպքում՝ None։"""
    from ..services.entitlements import PLANS
    parts = payload.split(":")
    if len(parts) < 2 or parts[0] != "plus" or not payer or parts[1] != str(payer):
        return None
    if len(parts) == 2:
        return (parts[1], None)
    return (parts[1], parts[2]) if parts[2] in PLANS else None


def _parse_gift_payload(payload: str, payer):
    """'gift:{buyer_id}:{plan}' → plan | None։"""
    from ..services.entitlements import PLANS
    parts = payload.split(":")
    if len(parts) == 3 and parts[0] == "gift" and payer and parts[1] == str(payer) and parts[2] in PLANS:
        return parts[2]
    return None


def _parse_lic_payload(payload: str, payer):
    """'lic:{buyer_id}:{spec}' → spec | None։"""
    from ..services.entitlements import LIC_SPECS
    parts = payload.split(":")
    if len(parts) == 3 and parts[0] == "lic" and payer and parts[1] == str(payer) and parts[2] in LIC_SPECS:
        return parts[2]
    return None


PLAN_LABEL = {"1m": "1 ամիս", "3m": "3 ամիս", "12m": "12 ամիս"}
BOT_USERNAME = os.getenv("BOT_USERNAME", "ArmMedQuiz_bot")


def _open_btn():
    return {"inline_keyboard": [[{"text": "🩺 Բացել քվիզը", "web_app": {"url": WEBAPP_URL}}]]}


def _handle_gift_start(chat: int, user_id: int, code: str) -> None:
    from ..database import SessionLocal
    from ..services.entitlements import redeem_gift
    db = SessionLocal()
    try:
        status, g = redeem_gift(db, code, int(user_id))
        buyer, plan = (g.buyer_id, g.plan) if g else (None, None)
    finally:
        db.close()
    try:
        if status == "ok":
            _call("sendMessage", {"chat_id": chat, "reply_markup": _open_btn(),
                                  "text": f"🎁 Դու նվեր ստացար՝ QuizMD Plus {PLAN_LABEL.get(plan, '')}։ Բոլոր քեյսերը բաց են։ Բարի ուսում 🩺"})
            if buyer and int(buyer) != int(user_id):
                try:
                    _call("sendMessage", {"chat_id": buyer, "text": "🎉 Քո նվերն ընդունվեց։ Շնորհակալություն, որ կիսվեցիր։"})
                except Exception as e:
                    log.warning("buyer notify failed: %s", e)
        elif status == "used":
            _call("sendMessage", {"chat_id": chat, "text": "Այս նվերն արդեն օգտագործվել է։"})
        else:
            _call("sendMessage", {"chat_id": chat, "text": "Նվերի հղումը սխալ է կամ չի գտնվել։"})
    except Exception as e:
        log.warning("gift start reply failed: %s", e)


@router.post("/telegram/webhook")
async def webhook(request: Request, x_telegram_bot_api_secret_token: str = Header(default="")):
    if not hmac.compare_digest(x_telegram_bot_api_secret_token, _secret()):
        raise HTTPException(403, "forbidden")
    update = await request.json()

    pcq = update.get("pre_checkout_query")
    if pcq:  # Stars վճարումից առաջ պետք է հաստատել 10 վայրկյանում
        payer = (pcq.get("from") or {}).get("id")
        ipl = str(pcq.get("invoice_payload", ""))
        ok = (_parse_payload(ipl, payer) is not None or _parse_gift_payload(ipl, payer) is not None
              or _parse_lic_payload(ipl, payer) is not None) and pcq.get("currency") == "XTR"
        try:
            payload = {"pre_checkout_query_id": pcq["id"], "ok": ok}
            if not ok:
                payload["error_message"] = "Վճարումը չի կարող կատարվել"
            _call("answerPreCheckoutQuery", payload)
        except Exception as e:
            log.warning("answerPreCheckoutQuery failed: %s", e)
        return {"ok": True}

    cbq = update.get("callback_query")
    if cbq:  # «Հաստատել մուտքը» կոճակ (կայք-հավելվածի մուտք)
        data = str(cbq.get("data") or "")
        who = cbq.get("from") or {}
        ok = False
        if data.startswith("lg:") and who.get("id"):
            from ..database import SessionLocal
            from .webauth import confirm
            db = SessionLocal()
            try:
                ok = confirm(db, data[3:], int(who["id"]), who.get("first_name") or "")
            finally:
                db.close()
        try:
            _call("answerCallbackQuery", {"callback_query_id": cbq["id"], "text": "✅ Մուտքը հաստատվեց" if ok else "Հղումը ժամկետանց է, փորձիր նորից"})
            m = cbq.get("message") or {}
            if m.get("chat") and m.get("message_id"):
                _call("editMessageText", {"chat_id": m["chat"]["id"], "message_id": m["message_id"],
                                          "text": "✅ Մուտքը հաստատվեց։ Վերադարձիր հավելված։" if ok else "Հղումը ժամկետանց է։ Սեղմիր «Մուտք» հավելվածում նորից։"})
        except Exception as e:
            log.warning("login confirm reply failed: %s", e)
        return {"ok": True}

    msg = update.get("message") or {}
    rp = msg.get("refunded_payment")
    if rp:  # Stars-ի վերադարձ. հանում ենք հասանելիությունը
        notify_owner(f"↩️ Վերադարձ՝ {int(rp.get('total_amount', 0))} ⭐\n{_who(msg.get('from') or {})}")
        from ..database import SessionLocal
        from ..services.entitlements import revoke_charge
        db = SessionLocal()
        try:
            revoke_charge(db, str(rp.get("telegram_payment_charge_id")))
        finally:
            db.close()
        return {"ok": True}
    sp = msg.get("successful_payment")
    if sp and sp.get("currency") == "XTR":
        payer = (msg.get("from") or {}).get("id")
        ipl0 = str(sp.get("invoice_payload", ""))
        what = ("Լիցենզիա · " + ipl0.split(":")[2]) if ipl0.startswith("lic:") else ("🎁 Նվեր Plus" if ipl0.startswith("gift:") else "⭐ Plus")
        if sp.get("is_recurring") and not sp.get("is_first_recurring"):
            what += " (ավտոերկարացում)"
        notify_owner(f"💰 Նոր գնում՝ {int(sp.get('total_amount', 0))} ⭐\n{what}\n{_who(msg.get('from') or {})}")
        lspec = _parse_lic_payload(str(sp.get("invoice_payload", "")), payer)
        if lspec:
            from ..database import SessionLocal
            from ..services.entitlements import record_lic_purchase
            db = SessionLocal()
            try:
                new = record_lic_purchase(db, int(payer), lspec, str(sp.get("telegram_payment_charge_id")), int(sp.get("total_amount", 0)))
            finally:
                db.close()
            if new:
                try:
                    _call("sendMessage", {"chat_id": msg["chat"]["id"], "reply_markup": _open_btn(),
                                          "text": "✅ Շնորհակալություն։ Ուղղության բոլոր հարցերը բացվեցին։ Բարի ուսում 🩺"})
                except Exception as e:
                    log.warning("lic thanks failed: %s", e)
            return {"ok": True}
        gplan = _parse_gift_payload(str(sp.get("invoice_payload", "")), payer)
        if gplan:
            from ..database import SessionLocal
            from ..services.entitlements import create_gift
            db = SessionLocal()
            try:
                g, new = create_gift(db, int(payer), gplan, str(sp.get("telegram_payment_charge_id")), int(sp.get("total_amount", 0)))
                code = g.code
            finally:
                db.close()
            if new:
                link = f"https://t.me/{BOT_USERNAME}?start=gift_{code}"
                from urllib.parse import urlencode
                share = "https://t.me/share/url?" + urlencode({"url": link, "text": "🎁 Նվեր քեզ՝ QuizMD Plus!"})
                try:
                    _call("sendMessage", {
                        "chat_id": msg["chat"]["id"],
                        "text": f"🎁 Նվերդ պատրաստ է՝ QuizMD Plus {PLAN_LABEL.get(gplan, '')}։\nՈւղարկիր այս հղումը ընկերոջդ. երբ նա բացի այն, Plus-ը կմիանա իր հաշվին։\n\n{link}",
                        "reply_markup": {"inline_keyboard": [[{"text": "📤 Ուղարկել ընկերոջը", "url": share}]]},
                    })
                except Exception as e:
                    log.warning("gift msg failed: %s", e)
            return {"ok": True}
        parsed = _parse_payload(str(sp.get("invoice_payload", "")), payer)
        if payer and parsed is not None:
            from datetime import datetime, timezone
            from ..database import SessionLocal
            from ..services.entitlements import record_purchase
            plan = parsed[1]
            exp = None
            if sp.get("subscription_expiration_date"):
                exp = datetime.fromtimestamp(int(sp["subscription_expiration_date"]), tz=timezone.utc)
            db = SessionLocal()
            try:
                new = record_purchase(db, int(payer), str(sp.get("telegram_payment_charge_id")),
                                      int(sp.get("total_amount", 0)), plan=plan, expires_at=exp)
            finally:
                db.close()
            renewal = bool(sp.get("is_recurring")) and not sp.get("is_first_recurring")
            if new and not renewal:
                try:
                    _call("sendMessage", {"chat_id": msg["chat"]["id"], "text": "✅ Շնորհակալություն։ QuizMD Plus-ը միացված է։ Բացիր քվիզը և շարունակիր 🩺"})
                except Exception as e:
                    log.warning("thanks failed: %s", e)
        return {"ok": True}

    text = (msg.get("text") or "").strip()
    chat = (msg.get("chat") or {}).get("id")
    cmd = text.split("@")[0].split()[0] if text.startswith("/") else ""
    if chat and msg.get("chat", {}).get("type") == "private" and cmd in ADMIN_CMDS:
        uid0 = (msg.get("from") or {}).get("id")
        if uid0 and _owner_id() == int(uid0):
            try:
                _call("sendMessage", {"chat_id": chat, "text": _admin_reply(cmd, text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else "")[:4000],
                                      "parse_mode": "HTML", "disable_web_page_preview": True})
            except Exception as e:
                log.warning("admin reply failed: %s", e)
            return {"ok": True}
    if chat and msg.get("chat", {}).get("type") == "private" and cmd in ("/paysupport", "/terms", "/help", "/myid"):
        try:
            _call("sendMessage", {"chat_id": chat, "text": PAYSUPPORT if cmd == "/paysupport" else TERMS if cmd == "/terms" else HELP if cmd == "/help" else "Քո Telegram ID-ն՝ " + str((msg.get("from") or {}).get("id"))})
        except Exception as e:
            log.warning("info reply failed: %s", e)
        return {"ok": True}
    if chat and msg.get("chat", {}).get("type") == "private" and text.startswith("/start"):
        arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
        uid = (msg.get("from") or {}).get("id")
        if arg.startswith("login_") and uid:
            try:
                _call("sendMessage", {"chat_id": chat, "text": "🔐 Մուտք MedQuiz Armenia կայք-հավելված։\nՍեղմիր «Հաստատել» միայն եթե հենց դու սեղմեցիր «Մուտք Telegram-ով» քո սարքում։ Այլապես անտեսիր այս հաղորդագրությունը։",
                                      "reply_markup": {"inline_keyboard": [[{"text": "✅ Հաստատել մուտքը", "callback_data": "lg:" + arg[6:]}]]}})
            except Exception as e:
                log.warning("login prompt failed: %s", e)
            return {"ok": True}
        if arg.startswith("gift_") and uid:
            _handle_gift_start(chat, uid, arg[5:])
            return {"ok": True}
        try:
            _call("sendMessage", {
                "chat_id": chat,
                "text": WELCOME,
                "reply_markup": {"inline_keyboard": [[{"text": "🩺 Բացել քվիզը", "web_app": {"url": WEBAPP_URL}}]]},
            })
        except Exception as e:
            log.warning("sendMessage failed: %s", e)
    return {"ok": True}
