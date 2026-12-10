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
