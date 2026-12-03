from decimal import Decimal


def find(rows, **kw):
    return next(r for r in rows if all(r[k] == v for k, v in kw.items()))


def test_ap_aging_and_control_rights(client, login):
    kim, jlee = login("kwilliams"), login("jlee")
    aging = client.get("/api/ap/aging?as_of=2026-12-02", headers=kim).json()
    assert Decimal(aging["totals"]["total"]) > 0 and Decimal(aging["totals"]["Over 90"]) > 0
    draft = find(client.get("/api/ap/documents?status=Draft", headers=kim).json(), doc_no="LL-5832")
    assert client.post(f"/api/ap/documents/{draft['id']}/post", headers=kim).status_code == 403
    assert client.get("/api/ar/documents", headers=kim).status_code == 403
    r = client.post(f"/api/ap/documents/{draft['id']}/post", headers=jlee)
    assert r.status_code == 200 and r.json()["balance"] == "2180.00"


def test_ap_payment_flow_and_overpayment_blocked(client, login):
    kim, jlee = login("kwilliams"), login("jlee")
    vendors = client.get("/api/ap/parties", headers=kim).json()
    metro = find(vendors, code="METROEQ")
    inv = find(client.get(f"/api/ap/documents?party_id={metro['id']}&open_only=true", headers=kim).json(), doc_no="ME-934")
    bank = client.get("/api/bank/accounts", headers=kim).json()[0]
    body = {"party_id": metro["id"], "bank_account_id": bank["id"], "pay_date": "2026-12-01",
            "applications": [{"document_id": inv["id"], "amount": "5000"}]}
    p = client.post("/api/ap/payments", headers=kim, json=body).json()
    r = client.post(f"/api/ap/payments/{p['id']}/post", headers=jlee)
    assert r.status_code == 422
    body["applications"][0]["amount"] = "3100"
    client.put(f"/api/ap/payments/{p['id']}", headers=kim, json=body)
    r = client.post(f"/api/ap/payments/{p['id']}/post", headers=jlee)
    assert r.status_code == 200 and r.json()["reference"].isdigit()   # check number assigned
    assert find(client.get(f"/api/ap/documents?party_id={metro['id']}", headers=kim).json(), doc_no="ME-934")["balance"] == "0.00"


def test_ar_billing_flows_to_job_and_gl_balances(client, login):
    jlee = login("jlee")
    before = find(client.get("/api/jc/profitability", headers=jlee).json(), code="J-1002")
    draft = find(client.get("/api/ar/documents?status=Draft", headers=jlee).json(), party_code="OAKLINE")
    assert client.post(f"/api/ar/documents/{draft['id']}/post", headers=jlee).status_code == 200
    after = find(client.get("/api/jc/profitability", headers=jlee).json(), code="J-1002")
    assert Decimal(after["billed_to_date"]) - Decimal(before["billed_to_date"]) == 28000
    tb = client.get("/api/gl/trial-balance?fiscal_year=2026&period_no=12", headers=jlee).json()
    assert tb["balanced"]


def test_job_cost_entry_needs_right(client, login):
    pm, clerk = login("rsmith"), login("mgarcia")
    job = find(client.get("/api/jc/jobs", headers=pm).json(), code="J-1003")
    code = find(client.get("/api/jc/cost-codes", headers=pm).json(), code="01")
    body = {"job_id": job["id"], "cost_code_id": code["id"], "txn_date": "2026-12-01",
            "description": "Crew hours", "amount": "1500"}
    assert client.post("/api/jc/costs", headers=clerk, json=body).status_code == 403
    assert client.post("/api/jc/costs", headers=pm, json=body).status_code == 201


def test_bank_reconciliation_must_balance(client, login):
    from app.db import SessionLocal
    from app.seed_modules import training_statement_balance
    jlee = login("jlee")
    oper = find(client.get("/api/bank/accounts", headers=jlee).json(), code="OPER")
    txns = client.get(f"/api/bank/transactions?bank_account_id={oper['id']}&unreconciled_only=true", headers=jlee).json()
    cleared = [t["id"] for t in txns if t["date"] <= "2026-11-30" and t["reference"] != "ACH-1115"]
    with SessionLocal() as db:
        stmt = str(training_statement_balance(db))
    body = {"bank_account_id": oper["id"], "statement_date": "2026-11-30",
            "statement_balance": str(Decimal(stmt) + 1), "transaction_ids": cleared}
    assert client.post("/api/bank/reconciliations", headers=jlee, json=body).status_code == 422
    body["statement_balance"] = stmt
    assert client.post("/api/bank/reconciliations", headers=jlee, json=body).status_code == 201
