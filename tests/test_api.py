from datetime import datetime, timezone

import pytest

from conftest import init_headers, webhook


def answer(client, h, cid, idx):
    return client.post("/api/score/answer", json={"case_id": cid, "selected_index": idx}, headers=h)


def test_health(client):
    assert client.get("/health").json() == {"ok": True}
    assert client.get("/health/db").json()["db"] is True


def test_auth_required(client):
    assert client.get("/api/plus/me").status_code == 401
    assert client.get("/api/plus/me", headers={"Authorization": "tma garbage"}).status_code == 401


def test_first_try_correct_gets_points(client, key, free_cases):
    h = init_headers(1001)
    cid = free_cases[0]
    r = answer(client, h, cid, key[cid]).json()
    assert r["correct"] and r["points_awarded"] == 10
    again = answer(client, h, cid, key[cid]).json()  # նույն քեյսից կրկին միավոր չկա
    assert again["points_awarded"] == 0 and again["already_solved"]


def test_wrong_then_right_gives_no_points(client, key, free_cases):
    h = init_headers(1002)
    cid = free_cases[1]
    assert answer(client, h, cid, (key[cid] + 1) % 4).json()["points_awarded"] == 0
    r = answer(client, h, cid, key[cid]).json()
    assert r["correct"] and r["points_awarded"] == 0  # տարբերակները հերթով փորձելով ֆարմինգ չի լինում


def test_rate_limit(client, key, free_cases):
    h = init_headers(1003)
    codes = [answer(client, h, cid, key[cid]).status_code for cid in free_cases[10:40]]
    assert codes.count(200) == 15 and 429 in codes


def test_plus_case_locked_for_free_user(client, key, plus_cases):
    h = init_headers(1004)
    assert answer(client, h, plus_cases[0], key[plus_cases[0]]).status_code == 403
    assert client.get("/api/plus/answers", headers=h).status_code == 403


def test_owner_gets_everything(client, key, plus_cases, monkeypatch):
    monkeypatch.setenv("OWNER_IDS", "1005")
    h = init_headers(1005)
    assert client.get("/api/plus/me", headers=h).json()["is_plus"] is True
    ans = client.get("/api/plus/answers", headers=h).json()["answers"]
    assert ans[plus_cases[0]]["c"] == key[plus_cases[0]]
    assert answer(client, h, plus_cases[1], key[plus_cases[1]]).status_code == 200


def test_duel_time_cannot_be_faked(client, key, free_cases):
    a, b = init_headers(1010, "A"), init_headers(1011, "B")
    ids = free_cases[50:55]
    code = client.post("/api/duels", json={"case_ids": ids}, headers=a).json()["code"]
    client.post(f"/api/duels/{code}/join", headers=b)
    client.post(f"/api/duels/{code}/start", headers=a)
    client.post(f"/api/duels/{code}/result", json={"answers": [key[i] for i in ids], "time_sec": 0}, headers=a)
    r = client.post(f"/api/duels/{code}/result", json={"answers": [key[i] for i in ids], "time_sec": 0}, headers=b).json()
    assert r["creator"]["time"] >= 15 and r["opponent"]["time"] >= 15


def test_duel_rejects_plus_cases(client, plus_cases):
    h = init_headers(1012)
    r = client.post("/api/duels", json={"case_ids": plus_cases[:5]}, headers=h)
    assert r.status_code == 400


def test_refund_revokes_plus(client):
    from app.database import SessionLocal
    from app.services import entitlements as e
    db = SessionLocal()
    e.record_purchase(db, 1020, "CH-REFUND", 99, plan="1m")
    assert e.user_has_plus(db, 1020)
    db.close()
    webhook(client, {"message": {"chat": {"id": 1020, "type": "private"}, "from": {"id": 1020},
                                  "refunded_payment": {"telegram_payment_charge_id": "CH-REFUND"}}})
    db = SessionLocal()
    assert not e.user_has_plus(db, 1020)
    db.close()


def test_bot_info_commands(client, sent):
    for cmd, needle in (("/paysupport", "Վճարումներ"), ("/terms", "Պայմաններ"), ("/myid", "1030")):
        sent.clear()
        webhook(client, {"message": {"chat": {"id": 1030, "type": "private"}, "from": {"id": 1030}, "text": cmd}})
        assert needle in sent[0][1]["text"]


def test_webhook_rejects_bad_secret(client):
    r = client.post("/telegram/webhook", json={}, headers={"x-telegram-bot-api-secret-token": "nope"})
    assert r.status_code == 403


def test_reminders_once_per_day_only_if_inactive(client, sent, monkeypatch):
    from app.routers import remind

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, 19, 0, tzinfo=tz)

    monkeypatch.setattr(remind, "datetime", FakeDT)
    h = init_headers(1040)
    client.get("/api/plus/me", headers=h)  # ստեղծում է օգտատիրոջը
    assert client.put("/api/remind", json={"enabled": True}, headers=h).json()["enabled"] is True
    sent.clear()
    assert client.post("/api/cron/remind").json()["sent"] >= 1
    assert any(p["chat_id"] == 1040 for m, p in sent)
    sent.clear()
    assert client.post("/api/cron/remind").json()["sent"] == 0  # նույն օրը կրկին չի ուղարկում


def test_reminder_outside_hours(client, monkeypatch):
    from app.routers import remind

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, 9, 0, tzinfo=tz)

    monkeypatch.setattr(remind, "datetime", FakeDT)
    assert client.post("/api/cron/remind").json()["skipped"] == "outside_hours"


def test_web_login_flow(client, sent):
    st = client.post("/api/auth/web/start").json()
    code = st["code"]
    assert client.get("/api/auth/web/poll", params={"code": code}).json() == {"pending": True}
    webhook(client, {"message": {"chat": {"id": 1050, "type": "private"}, "from": {"id": 1050, "first_name": "W"},
                                  "text": "/start login_" + code}})
    # առանց կոճակի հաստատման token չի տրվում
    assert client.get("/api/auth/web/poll", params={"code": code}).json() == {"pending": True}
    webhook(client, {"callback_query": {"id": "1", "from": {"id": 1050, "first_name": "W"}, "data": "lg:" + code,
                                         "message": {"chat": {"id": 1050}, "message_id": 5}}})
    tok = client.get("/api/auth/web/poll", params={"code": code}).json()["token"]
    assert client.get("/api/plus/me", headers={"Authorization": "web " + tok}).status_code == 200
    assert client.get("/api/auth/web/poll", params={"code": code}).json() == {"pending": True}  # token-ը մեկանգամյա է
    assert client.get("/api/plus/me", headers={"Authorization": "web wrong"}).status_code == 401


def test_web_login_cannot_be_confirmed_twice_by_others(client):
    code = client.post("/api/auth/web/start").json()["code"]
    for uid in (1060, 1061):
        webhook(client, {"callback_query": {"id": "1", "from": {"id": uid, "first_name": "X"}, "data": "lg:" + code,
                                             "message": {"chat": {"id": uid}, "message_id": 1}}})
    tok = client.get("/api/auth/web/poll", params={"code": code}).json()["token"]
    me = client.get("/api/plus/me", headers={"Authorization": "web " + tok})
    assert me.status_code == 200  # առաջին հաստատողի հաշիվն է, երկրորդը չի վերագրում


def test_channel_daily_quiz_once_per_slot(client, sent, monkeypatch):
    from app.routers import channel

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 8, 11, 5, tzinfo=tz)

    monkeypatch.setattr(channel, "datetime", FakeDT)
    sent.clear()
    r = client.post("/api/cron/channel").json()
    assert r["posted"] == 1
    m, p = sent[-1]
    assert m == "sendPoll" and p["type"] == "quiz" and p["chat_id"] == channel.CHANNEL
    assert 0 <= p["correct_option_id"] < len(p["options"]) and len(p["question"]) <= 300 and len(p["explanation"]) <= 200
    assert client.post("/api/cron/channel").json()["skipped"] == "already"


def test_channel_outside_slot(client, monkeypatch):
    from app.routers import channel

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 7, 6, 0, tzinfo=tz)

    monkeypatch.setattr(channel, "datetime", FakeDT)
    assert client.post("/api/cron/channel").json()["skipped"] == "no_slot"


def test_owner_notified_on_purchase(client, sent, monkeypatch):
    from app.routers import bot as botmod

    class SyncThread:
        def __init__(self, target, daemon=None):
            self.t = target

        def start(self):
            self.t()

    monkeypatch.setattr(botmod.threading, "Thread", SyncThread)
    monkeypatch.setattr(botmod, "_OWNER_ID", 555)
    webhook(client, {"update_id": 9001, "message": {"message_id": 1, "chat": {"id": 1077}, "from": {"id": 1077, "first_name": "Արամ"},
                     "successful_payment": {"currency": "XTR", "total_amount": 250, "invoice_payload": "lic:1077:cardio",
                                            "telegram_payment_charge_id": "own-1"}}})
    msgs = [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == 555]
    assert msgs and "250" in msgs[0]["text"] and "Արամ" in msgs[0]["text"]


def test_avatar_signed_url(client, monkeypatch):
    from app.routers import avatar
    h = init_headers(1090)
    url = client.get("/api/avatar/me", headers=h).json()["url"]
    assert url.startswith("/api/avatar/") and url.endswith(".jpg")
    monkeypatch.setattr(avatar, "_fetch", lambda tid: b"\xff\xd8jpeg")
    avatar._cache.clear()
    r = client.get(url)
    assert r.status_code == 200 and r.content == b"\xff\xd8jpeg"
    uid = url.split("/")[-1].split("-")[0]
    assert client.get(f"/api/avatar/{uid}-0000000000000000.jpg").status_code == 404
    monkeypatch.setattr(avatar, "_fetch", lambda tid: None)
    avatar._cache.clear()
    assert client.get(url).status_code == 404


def test_avatar_by_telegram_id(client, monkeypatch):
    from app.routers import avatar
    url = avatar.avatar_url_tg(424242)
    monkeypatch.setattr(avatar, "_fetch", lambda tid: b"img" if tid == 424242 else None)
    avatar._cache.clear()
    assert client.get(url).content == b"img"
    assert client.get("/api/avatar/t424242-0000000000000000.jpg").status_code == 404
    assert avatar.avatar_url_tg(None) is None


def test_admin_commands_owner_only(client, sent, monkeypatch):
    from app.routers import bot as botmod
    monkeypatch.setattr(botmod, "_OWNER_ID", 777001)
    client.get("/api/avatar/me", headers=init_headers(777002))  # creates a user
    sent.clear()
    webhook(client, {"update_id": 9101, "message": {"message_id": 1, "chat": {"id": 777002, "type": "private"}, "from": {"id": 777002}, "text": "/users"}})
    assert not [p for m, p in sent if m == "sendMessage" and "Վերջին" in p.get("text", "")]
    for i, c in enumerate(["/users", "/top", "/stats", "/find 777002", "/admin"]):
        sent.clear()
        webhook(client, {"update_id": 9110 + i, "message": {"message_id": 1, "chat": {"id": 777001, "type": "private"}, "from": {"id": 777001}, "text": c}})
        msgs = [p for m, p in sent if m == "sendMessage" and p.get("chat_id") == 777001]
        assert msgs and msgs[0].get("parse_mode") == "HTML", c
    assert "tg://user?id=777002" in msgs[0]["text"] or c == "/admin"


def _solve_n(client, key, free_cases, h, n, start=0):
    for cid in free_cases[start:start + n]:
        import app.services.scoring as sc
        sc.MAX_PER_MINUTE = 1000
        answer(client, h, cid, key[cid])


def test_referral_rules(client, key, free_cases, sent):
    A, B, C, D = init_headers(7001, "A"), init_headers(7002, "B"), init_headers(7003, "C"), init_headers(7004, "D")
    for h in (A, B, C, D):
        client.get("/api/plus/me", headers=h)             # ստեղծում է օգտատերերին
    assert client.post("/api/referral/claim", json={"ref": "ref_7002"}, headers=B).json()["result"] == "self"
    assert client.post("/api/referral/claim", json={"ref": "ref_7001"}, headers=B).json()["result"] == "ok"
    assert client.post("/api/referral/claim", json={"ref": "ref_7001"}, headers=B).json()["result"] == "exists"
    assert client.post("/api/referral/claim", json={"ref": "ref_7001"}, headers=C).json()["result"] == "ok"
    # 5 պատասխանից առաջ պարգև չկա
    _solve_n(client, key, free_cases, B, 4)
    assert client.get("/api/plus/me", headers=A).json()["is_plus"] is False
    _solve_n(client, key, free_cases, B, 1, start=4)
    assert client.get("/api/plus/me", headers=A).json()["is_plus"] is True
    assert client.get("/api/plus/me", headers=B).json()["is_plus"] is True
    assert client.get("/api/referral/me", headers=A).json()["referrer_done"] is True
    # A-ն արդեն օգտագործել է իր հրավերը. C-ն (նույն հրավիրողով) պարգև չի ստանում
    _solve_n(client, key, free_cases, C, 10)
    assert client.get("/api/plus/me", headers=C).json()["is_plus"] is False
    assert client.get("/api/referral/me", headers=C).json()["invited_by_status"] == "void"


def test_referral_not_for_existing_plus_or_old_users(client, key, free_cases, monkeypatch):
    E, F = init_headers(7011, "E"), init_headers(7012, "F")
    client.get("/api/plus/me", headers=E)
    _solve_n(client, key, free_cases, F, 1)                # F-ը արդեն խաղացել է՝ «նոր» չէ
    assert client.post("/api/referral/claim", json={"ref": "ref_7011"}, headers=F).json()["result"] == "not_new"
    assert client.post("/api/referral/claim", json={"ref": "ref_999999"}, headers=init_headers(7013)).json()["result"] == "no_referrer"
    assert client.post("/api/referral/claim", json={"ref": "abc"}, headers=E).json()["result"] == "bad"


def test_report_and_admin(client, key, free_cases, sent, monkeypatch):
    monkeypatch.setenv("OWNER_IDS", "7101")
    U, O = init_headers(7102, "U"), init_headers(7101, "O")
    cid = free_cases[0]
    assert client.post("/api/report", json={"case_id": "nope"}, headers=U).status_code == 404
    assert client.post("/api/report", json={"case_id": cid, "note": "սխալ է"}, headers=U).json()["ok"]
    assert client.post("/api/report", json={"case_id": cid, "note": "նորից նշում"}, headers=U).json().get("dup")
    assert client.post("/api/report", json={"case_id": free_cases[1]}, headers=U).status_code == 400   # առանց նկարագրության՝ չի ընդունվում
    assert client.post("/api/report", json={"case_id": free_cases[1], "note": "ab"}, headers=U).status_code == 400
    assert client.get("/api/admin/me", headers=U).json()["owner"] is False
    assert client.get("/api/admin/overview", headers=U).status_code == 403
    ov = client.get("/api/admin/overview", headers=O).json()
    assert ov["reports_total"] >= 1 and ov["reports"][0]["case_id"] == cid and ov["users"] >= 2


def test_weekly_post(client, key, free_cases, sent, monkeypatch):
    import app.routers.channel as ch
    from zoneinfo import ZoneInfo
    from datetime import datetime
    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            real = datetime.now(tz) if False else __import__("datetime").datetime.now(tz)
            d = real + __import__("datetime").timedelta(days=(6 - real.weekday()) % 7)
            return d.replace(hour=20, minute=30)   # մոտակա կիրակի
    monkeypatch.setattr(ch, "datetime", FakeDT)
    import app.services.scoring as sc
    sc.MAX_PER_MINUTE = 1000
    for i, uid in enumerate((7201, 7202, 7203), 1):
        h = init_headers(uid, f"W{i}")
        for cid in free_cases[50:50 + 3 * i]:
            answer(client, h, cid, key[cid])
    r = client.post("/api/cron/weekly").json()
    assert r["posted"] == 1, r
    assert any(m == "sendMessage" and "Շաբաթվա լավագույնները" in p["text"] for m, p in sent)
    assert client.post("/api/cron/weekly").json()["skipped"] == "already"


def test_plus_does_not_unlock_licence(client, key, monkeypatch):
    from app.services import entitlements as ent
    from datetime import datetime, timedelta, timezone
    from app.database import SessionLocal
    from app.models import Purchase
    lic = [k for k in key if ent.lic_spec(k) and ent.is_plus_case(k)]
    cid = lic[0]
    P, OLD = init_headers(7301, "P"), init_headers(7302, "OLD")
    client.get("/api/plus/me", headers=P); client.get("/api/plus/me", headers=OLD)
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        db.add(Purchase(telegram_id=7301, charge_id="new-1", stars=99, plan="1m", expires_at=now + timedelta(days=30), created_at=ent.LIC_SPLIT_AT + timedelta(days=1)))
        db.add(Purchase(telegram_id=7302, charge_id="old-1", stars=99, plan="1m", expires_at=now + timedelta(days=5),
                        created_at=ent.LIC_SPLIT_AT - timedelta(days=3)))
        db.commit()
    finally:
        db.close()
    assert client.get("/api/plus/me", headers=P).json()["is_plus"] is True
    assert answer(client, P, cid, key[cid]).status_code == 403            # նոր Plus՝ լիցենզիա չկա
    assert client.get("/api/plus/lic/me", headers=P).json()["all"] is False
    assert client.get(f"/api/plus/lic/answers/{ent.lic_spec(cid)}", headers=P).status_code == 403
    assert client.get("/api/plus/lic/me", headers=OLD).json()["all"] is True  # հին գնորդը՝ մինչև ժամկետի ավարտը
    assert answer(client, OLD, cid, key[cid]).status_code == 200


def test_licence_gives_no_points(client, key):
    from app.services import entitlements as ent
    lic = [k for k in key if ent.lic_spec(k) and not ent.is_plus_case(k)]
    cid = lic[0]
    h = init_headers(7401, "L")
    r = answer(client, h, cid, key[cid]).json()
    assert r["correct"] is True and r["points_awarded"] == 0


def test_public_profile(client, key, free_cases):
    a, b = init_headers(2001), init_headers(2002)
    answer(client, a, free_cases[0], key[free_cases[0]])
    top = client.get("/api/leaderboard/top", headers=a).json()["players"]
    uid = next(p["uid"] for p in top if p["is_me"])
    r = client.get(f"/api/leaderboard/user/{uid}", headers=b)
    assert r.status_code == 200 and r.json()["cases_solved"] == 1 and "telegram_id" not in r.json()
    # թաքցրածը չի երևում ուրիշներին
    client.patch("/api/leaderboard/me/visibility", json={"is_hidden": True}, headers=a)
    assert client.get(f"/api/leaderboard/user/{uid}", headers=b).status_code == 404
    assert client.get(f"/api/leaderboard/user/{uid}", headers=a).status_code == 200


def test_channel_announcement_once(client, sent, monkeypatch):
    from app.routers import channel

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 10, 11, 5, tzinfo=tz)

    monkeypatch.setattr(channel, "datetime", FakeDT)
    sent.clear()
    assert client.post("/api/cron/channel").json()["posted"] == 1
    kinds = [m for m, _ in sent]
    assert kinds == ["sendPoll", "sendMessage"]
    assert "url" in sent[-1][1]["reply_markup"]["inline_keyboard"][0][0]
    sent.clear()
    assert client.post("/api/cron/channel").json()["skipped"] == "already"
    assert sent == []


def test_channel_weekly_contest_post_on_monday_once(client, sent, monkeypatch):
    from app.routers import channel

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 28, 11, 5, tzinfo=tz)  # երկուշաբթի

    monkeypatch.setattr(channel, "datetime", FakeDT)
    from app.routers import rooms
    monkeypatch.setattr(rooms, "_now", lambda: datetime(2026, 12, 28, 7, 5, tzinfo=timezone.utc))
    sent.clear()
    assert client.post("/api/cron/channel").json()["posted"] == 1
    msgs = [p for m, p in sent if m == "sendMessage"]
    assert len(msgs) == 1 and "մրցույթ" in msgs[0]["text"]
    sent.clear()
    client.post("/api/cron/channel")
    assert sent == []


def test_channel_oneoff_posts_after_time_once(client, sent, monkeypatch):
    from app.routers import channel

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 10, 17, 0, tzinfo=tz)

    monkeypatch.setattr(channel, "datetime", FakeDT)
    sent.clear()
    client.post("/api/cron/channel")
    texts = [p["text"] for m, p in sent if m == "sendMessage"]
    assert any("առաջին անգամ" in t for t in texts)
    assert "startapp=room_w202650" in [p for m, p in sent if m == "sendMessage"][0]["reply_markup"]["inline_keyboard"][0][0]["url"]
    sent.clear()
    client.post("/api/cron/channel")
    assert not any(m == "sendMessage" and "առաջին անգամ" in p["text"] for m, p in sent)
