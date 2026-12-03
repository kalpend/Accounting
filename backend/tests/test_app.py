import re

from sqlalchemy import text

from app.db import engine


def batch_id(client, h, description):
    rows = client.get("/api/gl/batches", headers=h).json()
    return next(b["id"] for b in rows if b["description"] == description)


def test_trial_balance_balances(client, login):
    h = login("jlee")
    tb = client.get("/api/gl/trial-balance?fiscal_year=2026&period_no=11", headers=h).json()
    assert tb["balanced"] and float(tb["total_debit"]) > 0


def test_bad_password_then_lockout(client):
    for _ in range(5):
        r = client.post("/api/auth/login", json={"username": "spatel", "password": "nope"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "spatel", "password": "Train2026!"})
    assert r.status_code == 423


def test_clerk_can_enter_but_not_post(client, login):
    h = login("mgarcia")
    assert "GL_BATCHES:post" not in client.get("/api/auth/me", headers=h).json()["rights"]
    bid = batch_id(client, h, "Dec accruals - ready for review")
    assert client.post(f"/api/gl/batches/{bid}/post", headers=h).status_code == 403
    assert client.get("/api/admin/users", headers=h).status_code == 403


def test_unbalanced_and_locked_period_are_rejected(client, login):
    h = login("jlee")
    r = client.post(f"/api/gl/batches/{batch_id(client, h, 'TRAINING: fix the unbalanced entry')}/post", headers=h)
    assert r.status_code == 422 and "out of balance" in str(r.json())
    r = client.post(f"/api/gl/batches/{batch_id(client, h, 'TRAINING: posting into a locked period')}/post", headers=h)
    assert r.status_code == 422 and "locked" in str(r.json())


def test_post_and_reverse(client, login):
    h = login("jlee")
    bid = batch_id(client, h, "Dec accruals - ready for review")
    r = client.post(f"/api/gl/batches/{bid}/post", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "Posted"
    r = client.post(f"/api/gl/batches/{bid}/reverse", headers=h, json={"reversal_date": "2026-12-31"})
    assert r.status_code == 201
    rev = r.json()
    assert rev["entries"][0]["lines"][0]["credit"] == "4500.00"
    assert client.post(f"/api/gl/batches/{rev['id']}/post", headers=h).status_code == 200
    tb = client.get("/api/gl/trial-balance?fiscal_year=2026&period_no=12", headers=h).json()
    assert tb["balanced"]


def test_posted_rows_are_immutable():
    with engine.connect() as conn:
        try:
            conn.execute(text("UPDATE gl_transaction SET debit = debit + 1 WHERE id = 1"))
            raise AssertionError("update should have failed")
        except Exception as e:
            assert "cannot be changed" in str(e)


def test_group_rights_are_grant_only_union(client, login):
    rights = client.get("/api/auth/me", headers=login("tnguyen")).json()["rights"]
    assert "ADMIN_AUDIT:view" in rights and "GL_BATCHES:add" not in rights


def test_forgot_and_reset_password(client, login):
    old = login("tnguyen")
    client.post("/api/auth/forgot", json={"username_or_email": "tnguyen@gatorsupply.test"})
    mail = client.get("/api/auth/dev-mailbox").json()[0]
    token = re.search(r"token=([\w-]+)", mail["body"]).group(1)
    r = client.post("/api/auth/reset", json={"token": token, "new_password": "short"})
    assert r.status_code == 400
    r = client.post("/api/auth/reset", json={"token": token, "new_password": "NewPass123"})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=old).status_code == 401   # old session ended
    assert client.post("/api/auth/reset", json={"token": token, "new_password": "Again1234"}).status_code == 400
    login("tnguyen", "NewPass123")
