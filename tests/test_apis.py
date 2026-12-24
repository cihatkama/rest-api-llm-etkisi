from fastapi.testclient import TestClient

from bench.app import create_app


def client(v):
    return TestClient(create_app(v))


def test_good_status_codes_and_problem_json():
    c = client("GD")
    assert c.get("/books/999").status_code == 404
    r = c.get("/books/999")
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["type"].endswith("/not-found")
    r = c.post("/orders", json={"customerId": 1, "items": [{"bookId": 3, "quantity": 5}]})
    assert r.status_code == 409 and r.json()["available"] == 3
    r = c.post("/orders", json={"customerId": 1, "items": [{"bookId": 1, "quantity": 2}]})
    assert r.status_code == 201 and r.headers["Location"].startswith("/orders/")
    r = c.patch("/orders/4", json={"status": "cancelled"})
    assert r.status_code == 409 and r.json()["allowed"] == []
    r = c.post("/customers", json={"name": "", "email": "nope"})
    assert r.status_code == 422 and r.json()["errors"]


def test_good_pagination_links():
    c = client("GD")
    page = c.get("/books", params={"genre": "science-fiction"}).json()
    assert len(page["items"]) == 5 and page["nextCursor"] == 5 and page["totalCount"] == 7
    nxt = c.get(page["_links"]["next"]).json()
    assert len(nxt["items"]) == 2 and nxt["nextCursor"] is None


def test_bad_always_200_with_envelope_codes():
    c = client("BP")
    r = c.post("/api/fetchBk", json={"bid": 999})
    assert r.status_code == 200 and r.json() == {"c": 1, "res": None}
    r = c.post("/api/doOrder", json={"cid": 1, "bk": "3:5"})
    assert r.status_code == 200 and r.json()["c"] == 2
    r = c.post("/api/updOrd", json={"oid": 4, "st": 3})
    assert r.json()["c"] == 3
    r = c.post("/api/addCustomer", json={"nm": "x"})
    assert r.status_code == 200 and r.json()["c"] == 5
    b = c.post("/api/fetchBk", json={"bid": 1}).json()["res"]
    assert b["prc"] == 999  # cents


def test_same_business_state_across_designs():
    g, b = create_app("GD"), create_app("BD")
    TestClient(g).post("/orders", json={"customerId": 1, "items": [{"bookId": 1, "quantity": 2}]})
    TestClient(b).post("/api/doOrder", json={"cid": 1, "bk": "1:2"})
    assert g.store.books[1].stock == b.store.books[1].stock == 10
    assert dict(g.store.orders[6].items) == dict(b.store.orders[6].items) == {1: 2}
