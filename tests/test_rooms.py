from conftest import init_headers


def test_room_flow(client, monkeypatch):
    from app.routers import rooms
    a, b, c = init_headers(9301), init_headers(9302), init_headers(9303)
    r = client.post("/api/rooms", json={"seed": 5, "hours": 24}, headers=a).json()
    code = r["code"]
    assert r["my_state"] == "none" and not r["closed"] and r["total"] == 0
    assert client.post(f"/api/rooms/{code}/result", json={"ok": 3, "wrong": 0}, headers=b).status_code == 400  # not started
    assert client.post(f"/api/rooms/{code}/start", headers=b).json()["seed"] == 5
    assert client.post(f"/api/rooms/{code}/start", headers=b).status_code == 409  # already started
    assert client.post(f"/api/rooms/{code}/result", json={"ok": 3, "wrong": 0}, headers=b).status_code == 400  # too early
    monkeypatch.setattr(rooms, "ROUND_SECONDS", -100)
    assert client.post(f"/api/rooms/{code}/result", json={"ok": 10, "wrong": 3}, headers=b).json()["my_rank"] == 1
    assert client.post(f"/api/rooms/{code}/start", headers=b).status_code == 409  # already played
    client.post(f"/api/rooms/{code}/start", headers=c)
    v = client.post(f"/api/rooms/{code}/result", json={"ok": 9, "wrong": 0}, headers=c).json()
    assert v["my_rank"] == 1 and v["total"] == 2 and v["entries"][0]["score"] == 9
    assert client.get(f"/api/rooms/{code}", headers=a).json()["my_state"] == "none"
    assert client.post("/api/rooms", json={"seed": 0}, headers=a).status_code == 422
    assert client.get("/api/rooms/nope", headers=a).status_code == 404


def test_weekly_room_same_for_all_and_bounds(client):
    from datetime import datetime, timezone
    from app.routers import rooms
    a, b = init_headers(9311), init_headers(9312)
    r1 = client.get("/api/rooms/weekly", headers=a).json()
    r2 = client.get("/api/rooms/weekly", headers=b).json()
    assert r1["code"] == r2["code"] and r1["seed"] == r2["seed"] and r1["weekly"] and not r1["closed"]
    assert r1["secs_left"] > 0
    st, en = rooms._week_bounds(datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc))
    assert st.weekday() == 0 and (en - st).days == 7 and rooms._week_code(st) == "w202650"


def test_first_contest_is_extended(client, monkeypatch):
    from datetime import datetime, timezone
    from app.routers import rooms
    a = init_headers(9321)
    monkeypatch.setattr(rooms, "_now", lambda: datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc))
    v1 = client.get("/api/rooms/weekly", headers=a).json()
    assert v1["code"] == "w202650" and 13 * 86400 < v1["secs_left"] < 14 * 86400
    monkeypatch.setattr(rooms, "_now", lambda: datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc))  # հաջորդ շաբաթ, դեռ երկար մրցույթի մեջ
    assert client.get("/api/rooms/weekly", headers=a).json()["code"] == "w202650"
    monkeypatch.setattr(rooms, "_now", lambda: datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc))  # ավարտից հետո՝ նոր շաբաթական
    assert client.get("/api/rooms/weekly", headers=a).json()["code"] == "w202652"


def test_delete_my_entry_owner_only(client):
    h = init_headers(9331)
    code = client.get("/api/rooms/weekly", headers=h).json()["code"]
    assert client.delete(f"/api/rooms/{code}/my-entry", headers=h).status_code == 403
