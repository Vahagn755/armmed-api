import hashlib
import hmac
import json
import os
import sys
import time
import urllib.parse

import pytest

os.environ.update(BOT_TOKEN="123:TEST", DATABASE_URL="sqlite:///./test_quiz.db", CASES_DIR="cases")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
if os.path.exists("test_quiz.db"):
    os.remove("test_quiz.db")

from fastapi.testclient import TestClient  # noqa: E402

import app.routers.bot as bot  # noqa: E402

SENT: list = []
bot._call = lambda m, p: (SENT.append((m, p)) or {"ok": True, "result": {}})
bot.tg_call = bot._call

from app.main import app  # noqa: E402


def init_headers(uid: int, name: str = "T") -> dict:
    d = {"user": json.dumps({"id": uid, "first_name": name}), "auth_date": str(int(time.time()))}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sk = hmac.new(b"WebAppData", b"123:TEST", hashlib.sha256).digest()
    d["hash"] = hmac.new(sk, dcs.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": "tma " + urllib.parse.urlencode(d)}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def sent():
    SENT.clear()
    return SENT


@pytest.fixture(scope="session")
def key():
    return app.state.answer_key


@pytest.fixture(scope="session")
def free_cases(key):
    from app.services.entitlements import is_plus_case
    return [k for k in key if not is_plus_case(k)]


@pytest.fixture(scope="session")
def plus_cases(key):
    from app.services.entitlements import is_plus_case, lic_spec
    return [k for k in key if is_plus_case(k) and not lic_spec(k)]


def webhook(client, payload):
    return client.post("/telegram/webhook", json=payload, headers={"x-telegram-bot-api-secret-token": bot._secret()})
