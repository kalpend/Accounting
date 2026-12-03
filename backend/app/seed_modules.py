"""Training data for AP, AR, Job Cost and Bank.

Everything is entered and posted through the same functions the API uses, so the GL,
job costs and bank register stay consistent with what users will see.
"""
from datetime import date
from decimal import Decimal as D

from sqlalchemy import select

from .models import BankAccount, BankTransaction, CostCode, Party
from .routers import bank as bk
from .routers import jobcost as jc
from .routers import subledger as sl

Y = 2026

VENDORS = [  # code, name, terms, 1099, default account no.
    ("SOSTEEL", "Southern Steel Supply", 30, False, "5100-300"),
    ("LAKELUM", "Lakeside Lumber Co.", 30, False, "5100-300"),
    ("GULFELEC", "Gulf Electric Services", 30, True, "5100-300"),
    ("METROEQ", "Metro Equipment Rentals", 30, False, "5100-300"),
    ("BRIGHTOF", "Bright Office Supply", 30, False, "6400-100"),
    ("SUNPOWER", "Sunshine Power & Light", 15, False, "6200-300"),
]
CUSTOMERS = [  # code, name, terms, credit limit, default account no.
    ("RIVERBEND", "Riverbend Apartments", 30, 100000, "4200-200"),
    ("OAKLINE", "Oakline Construction", 30, 150000, "4200-200"),
    ("PALMETTO", "Palmetto Restaurants LLC", 30, 50000, "4200-200"),
    ("BAYVIEW", "Bayview Hardware", 30, 25000, "4000-200"),
    ("SUNRISE", "Sunrise Property Group", 30, 20000, "4000-200"),
]
COST_CODES = [("01", "Labor"), ("02", "Materials"), ("03", "Subcontractors"),
              ("04", "Equipment rental")]
JOBS = [  # code, name, customer, contract, start, budgets by cost code
    ("J-1001", "Riverbend Apartments - storage shelving install", "RIVERBEND", 85000,
     date(Y, 8, 1), {"01": 22000, "02": 30000, "03": 12000, "04": 4000}),
    ("J-1002", "Oakline warehouse pallet racking", "OAKLINE", 140000,
     date(Y, 9, 1), {"01": 30000, "02": 55000, "03": 20000, "04": 8000}),
    ("J-1003", "Palmetto kitchen storage fit-out", "PALMETTO", 38000,
     date(Y, 11, 1), {"01": 9000, "02": 14000, "03": 5000, "04": 1000}),
]


def seed_modules(db, users, acct):
    jlee, kim, dana, ray = users["jlee"], users["kwilliams"], users["dbrown"], users["rsmith"]
    A = lambda no: acct[no].id  # noqa: E731

    # ---- bank accounts
    oper = BankAccount(code="OPER", name="Operating account", bank_name="First Coast Bank",
                       account_last4="4417", gl_account_id=A("1000"), next_check_no=5001,
                       reconciled_balance=D("212480.00"), reconciled_through=date(Y, 7, 31))
    payroll = BankAccount(code="PAYROLL", name="Payroll account", bank_name="First Coast Bank",
                          account_last4="9032", gl_account_id=A("1010"), next_check_no=9001,
                          reconciled_balance=D("15000.00"), reconciled_through=date(Y, 7, 31))
    db.add_all([oper, payroll])

    # ---- vendors, customers, cost codes, jobs
    party = {}
    for code, name, terms, is1099, acc in VENDORS:
        party[code] = Party(ledger="AP", code=code, name=name, terms_days=terms, is_1099=is1099,
                            default_account_id=A(acc),
                            email=f"billing@{code.lower()}.example")
    for code, name, terms, limit, acc in CUSTOMERS:
        party[code] = Party(ledger="AR", code=code, name=name, terms_days=terms,
                            credit_limit=D(limit), default_account_id=A(acc),
                            email=f"ap@{code.lower()}.example")
    db.add_all(party.values())
    cc = {c: CostCode(code=c, name=n) for c, n in COST_CODES}
    db.add_all(cc.values())
    db.commit()
    jobs = {}
    for code, name, cust, contract, start, budgets in JOBS:
        r = jc.create_job(jc.JobIn(code=code, name=name, customer_id=party[cust].id,
                                   contract_amount=D(contract), start_date=start,
                                   billing_type="Progress billing",
                                   budgets=[jc.BudgetIn(cost_code_id=cc[k].id, amount=D(v))
                                            for k, v in budgets.items()]), db, ray)
        jobs[code] = r["id"]

    def doc(ledger, who, pcode, no, when, lines, doc_type="Invoice", desc="", post=True):
        body = sl.DocumentIn(party_id=party[pcode].id, doc_type=doc_type, doc_no=no,
                             doc_date=when, description=desc, lines=[
            sl.DocLineIn(account_id=A(a), description=ld, amount=D(str(amt)),
                         job_id=jobs.get(job), cost_code_id=cc[c].id if c else None)
            for a, ld, amt, job, c in lines])
        r = sl.create_document(ledger, body, db, who)
        if post:
            r = sl.post_document(ledger, r["id"], db, jlee)
        return r["id"]

    def pay(ledger, who, pcode, when, apps, reference="", method="Check"):
        body = sl.PaymentIn(party_id=party[pcode].id, bank_account_id=oper.id, pay_date=when,
                            method=method, reference=reference,
                            applications=[sl.ApplicationIn(document_id=d, amount=D(str(a)))
                                          for d, a in apps])
        r = sl.create_payment(ledger, body, db, who)
        sl.post_payment(ledger, r["id"], db, jlee)

    # ---- AP: vendor invoices (job materials, subcontractors, rentals, overhead)
    ll1 = doc("ap", kim, "LAKELUM", "LL-5521", date(Y, 8, 14),
              [("5100-300", "Shelving uprights and decking", 9800, "J-1001", "02")])
    me1 = doc("ap", kim, "METROEQ", "ME-889", date(Y, 8, 28),
              [("5100-300", "Scissor lift, 2 weeks", 1450, "J-1001", "04")])
    ss1 = doc("ap", kim, "SOSTEEL", "SS-20931", date(Y, 9, 10),
              [("5100-300", "Racking beams and frames", 18600, "J-1002", "02")])
    doc("ap", kim, "GULFELEC", "GE-118", date(Y, 9, 22),
        [("5100-300", "Lighting and outlets for storage rooms", 6200, "J-1001", "03")])
    doc("ap", kim, "BRIGHTOF", "BO-7781", date(Y, 7, 20),
        [("6400-100", "Printer, paper and toner", 865.40, None, None)])
    doc("ap", kim, "SOSTEEL", "SS-21177", date(Y, 10, 5),
        [("5100-300", "Racking beams, second delivery", 22400, "J-1002", "02")])
    ge2 = doc("ap", kim, "GULFELEC", "GE-131", date(Y, 10, 18),
              [("5100-300", "Warehouse power drops", 9750, "J-1002", "03")])
    doc("ap", kim, "SOSTEEL", "SS-CR-301", date(Y, 10, 12),
        [("5100-300", "Returned damaged beams", 1200, "J-1002", "02")], doc_type="Credit")
    doc("ap", kim, "METROEQ", "ME-934", date(Y, 11, 3),
        [("5100-300", "Forklift rental, November", 3100, "J-1002", "04")])
    doc("ap", kim, "LAKELUM", "LL-5790", date(Y, 11, 12),
        [("5100-300", "Cabinet carcasses and hardware", 4650, "J-1003", "02")])
    doc("ap", kim, "SUNPOWER", "SP-1120", date(Y, 11, 20),
        [("6200-300", "Warehouse electricity, November", 2340.75, None, None)])
    doc("ap", kim, "LAKELUM", "LL-5832", date(Y, 11, 30),
        [("5100-300", "Stainless shelving", 2180, "J-1003", "02")], post=False)

    pay("ap", kim, "LAKELUM", date(Y, 9, 15), [(ll1, 9800)])
    pay("ap", kim, "METROEQ", date(Y, 9, 30), [(me1, 1450)])
    pay("ap", kim, "SOSTEEL", date(Y, 10, 15), [(ss1, 10000)])
    pay("ap", kim, "GULFELEC", date(Y, 11, 15), [(ge2, 9750)], method="ACH",
        reference="ACH-1115")

    # ---- Job cost: crew labor charged directly to jobs
    for job, code, when, amt, desc in [
        ("J-1001", "01", date(Y, 8, 31), 5200, "August crew hours"),
        ("J-1001", "01", date(Y, 9, 30), 7800, "September crew hours"),
        ("J-1001", "01", date(Y, 10, 31), 6400, "October crew hours"),
        ("J-1002", "01", date(Y, 9, 30), 4000, "September crew hours"),
        ("J-1002", "01", date(Y, 10, 31), 9500, "October crew hours"),
        ("J-1002", "01", date(Y, 11, 27), 11200, "November crew hours"),
        ("J-1003", "01", date(Y, 11, 27), 2300, "November crew hours"),
    ]:
        jc.post_cost(jc.CostEntryIn(job_id=jobs[job], cost_code_id=cc[code].id, txn_date=when,
                                    description=desc, reference=f"TS-{when:%m%d}", amount=D(amt)),
                     db, jlee)

    # ---- AR: progress billings on jobs + product sales
    rb1 = doc("ar", dana, "RIVERBEND", "", date(Y, 8, 31),
              [("4200-200", "Progress billing 1 (30%)", 25500, "J-1001", None)])
    rb2 = doc("ar", dana, "RIVERBEND", "", date(Y, 9, 30),
              [("4200-200", "Progress billing 2 (30%)", 25500, "J-1001", None)])
    ok1 = doc("ar", dana, "OAKLINE", "", date(Y, 9, 30),
              [("4200-200", "Progress billing 1 (25%)", 35000, "J-1002", None)])
    doc("ar", dana, "SUNRISE", "", date(Y, 7, 15),
        [("4000-200", "Mailroom shelving units", 3250, None, None)])
    doc("ar", dana, "BAYVIEW", "", date(Y, 8, 12),
        [("4000-200", "Display racks (24)", 6780, None, None)])
    doc("ar", dana, "RIVERBEND", "", date(Y, 10, 31),
        [("4200-200", "Progress billing 3 (20%)", 17000, "J-1001", None)])
    doc("ar", dana, "OAKLINE", "", date(Y, 10, 31),
        [("4200-200", "Progress billing 2 (30%)", 42000, "J-1002", None)])
    doc("ar", dana, "BAYVIEW", "", date(Y, 11, 5),
        [("4100-200", "Volume discount", 340, None, None)], doc_type="Credit")
    doc("ar", dana, "PALMETTO", "", date(Y, 11, 28),
        [("4200-200", "Deposit on fit-out (25%)", 9500, "J-1003", None)])
    doc("ar", dana, "OAKLINE", "", date(Y, 11, 30),
        [("4200-200", "Progress billing 3 (20%)", 28000, "J-1002", None)], post=False)

    pay("ar", dana, "RIVERBEND", date(Y, 9, 20), [(rb1, 25500)], reference="CHK 20417")
    pay("ar", dana, "OAKLINE", date(Y, 10, 20), [(ok1, 35000)], reference="ACH 7781")
    pay("ar", dana, "RIVERBEND", date(Y, 10, 25), [(rb2, 15000)], reference="CHK 20488")

    # ---- Bank: monthly fees and a payroll funding transfer
    for m in (8, 9, 10, 11):
        bk.bank_entry(bk.EntryIn(bank_account_id=oper.id, txn_date=date(Y, m, 28), kind="Fee",
                                 reference=f"FEE-{m:02d}", payee="First Coast Bank",
                                 description="Monthly service fee", amount=D("45.00"),
                                 offset_account_id=A("6600-100")), db, jlee)
    bk.transfer(bk.TransferIn(from_account_id=oper.id, to_account_id=payroll.id,
                              txn_date=date(Y, 11, 14), amount=D("60000"),
                              description="Fund payroll"), db, jlee)

    # Reconcile August and September; October-November is left for training.
    early = [t for t in db.scalars(select(BankTransaction).where(
        BankTransaction.bank_account_id == oper.id, BankTransaction.txn_date <= date(Y, 9, 30)))]
    stmt = oper.reconciled_balance + sum(t.amount for t in early)
    bk.reconcile(bk.ReconcileIn(bank_account_id=oper.id, statement_date=date(Y, 9, 30),
                                statement_balance=stmt, transaction_ids=[t.id for t in early]),
                 db, jlee)


def training_statement_balance(db) -> D:
    """Nov 30 statement for OPER: everything clears except the Nov 15 Gulf Electric ACH."""
    oper = db.scalar(select(BankAccount).where(BankAccount.code == "OPER"))
    txns = db.scalars(select(BankTransaction).where(
        BankTransaction.bank_account_id == oper.id, BankTransaction.reconciliation_id.is_(None),
        BankTransaction.txn_date <= date(Y, 11, 30), BankTransaction.reference != "ACH-1115"))
    return oper.reconciled_balance + sum((t.amount for t in txns), D(0))
