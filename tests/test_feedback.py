from conftest import init_headers


def test_feedback_requires_note_and_dedups(client, sent):
    h = init_headers(9101)
    assert client.post("/api/feedback", json={"kind": "diag", "item": "Երիկամային կոլիկ", "note": "ab"}, headers=h).status_code == 400
    r = client.post("/api/feedback", json={"kind": "diag", "item": "Երիկամային կոլիկ", "note": "Սխալ է բացատրությունը"}, headers=h)
    assert r.status_code == 200 and r.json()["ok"]
    r2 = client.post("/api/feedback", json={"kind": "diag", "item": "Երիկամային կոլիկ", "note": "Սխալ է բացատրությունը"}, headers=h)
    assert r2.json().get("dup")
    assert client.post("/api/feedback", json={"kind": "zzz", "item": "x", "note": "abcdef"}, headers=h).status_code == 400


def test_diag_miss_and_admin_only(client):
    h = init_headers(9102)
    assert client.post("/api/diag/miss", json={"dx": "Երիկամային կոլիկ", "text": "քարեր"}, headers=h).json()["ok"]
    assert client.get("/api/admin/diag-misses", headers=h).status_code == 403


def test_progress_allows_game_keys(client):
    h = init_headers(9103)
    client.put("/api/progress", json={"data": {"g_pharm": {"best": 5}, "evil": 1}}, headers=h)
    d = client.get("/api/progress", headers=h).json()["data"]
    assert d == {"g_pharm": {"best": 5}}


def test_usage_log_and_admin_only(client):
    h = init_headers(9104)
    assert client.post("/api/usage", json={"act": "diag"}, headers=h).json()["ok"]
    assert client.post("/api/usage", json={"act": "diag"}, headers=h).json()["ok"]
    assert not client.post("/api/usage", json={"act": "BAD ACT!"}, headers=h).json()["ok"]
    assert client.get("/api/admin/usage", headers=h).status_code == 403
