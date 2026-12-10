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


def test_pharm_duel_flow(client):
    a, b = init_headers(9201), init_headers(9202)
    d = client.post("/api/duels/pharm", json={"seed": 12345}, headers=a).json()
    assert d["kind"] == "pharm" and d["case_ids"] == ["pharm:12345"]
    code = d["code"]
    assert client.post(f"/api/duels/{code}/join", headers=b).status_code == 200
    # առանց start-ի կամ շատ շուտ՝ չի ընդունվում
    assert client.post(f"/api/duels/{code}/result_pharm", json={"ok": 5, "wrong": 1}, headers=a).status_code == 400
    client.post(f"/api/duels/{code}/start", headers=a)
    assert client.post(f"/api/duels/{code}/result_pharm", json={"ok": 5, "wrong": 1}, headers=a).status_code == 400
    assert client.post("/api/duels/pharm", json={"seed": 0}, headers=a).status_code == 422


def test_pharm_duel_result_and_winner(client, monkeypatch):
    from app.routers import duels
    monkeypatch.setattr(duels, "PHARM_SECONDS", -100)
    a, b = init_headers(9203), init_headers(9204)
    code = client.post("/api/duels/pharm", json={"seed": 77}, headers=a).json()["code"]
    client.post(f"/api/duels/{code}/join", headers=b)
    for h in (a, b):
        client.post(f"/api/duels/{code}/start", headers=h)
    assert client.post(f"/api/duels/{code}/result_pharm", json={"ok": 10, "wrong": 2}, headers=a).json()["my_score"] == 8
    r = client.post(f"/api/duels/{code}/result_pharm", json={"ok": 9, "wrong": 0}, headers=b).json()
    assert r["status"] == "done" and r["result"] == "lose"
    assert client.post(f"/api/duels/{code}/result_pharm", json={"ok": 1, "wrong": 0}, headers=b).status_code == 409
