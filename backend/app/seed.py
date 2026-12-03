"""Load training data: users and groups, a company, FY2026 periods, a chart of accounts,
eleven months of posted history, and a few open batches for training exercises.

    python -m app.seed --reset     # drop everything and reload (asks no questions!)
"""
import argparse
import calendar
import random
from datetime import date
from decimal import Decimal

from sqlalchemy import select, text

from .catalog import sync_catalog
from .db import Base, SessionLocal, engine
from .main import init_db
from .models import (
    Account, Company, Department, FiscalPeriod, GLBatch, GLEntry, GLLine, Group,
    Permission, User,
)
from .posting import CENT, post_batch
from .security import hash_password

YEAR = 2026
TRAINING_PASSWORD = "Train2026!"

USERS = [  # username, full name, email, groups
    ("admin", "System Administrator", "admin@gatorsupply.test", ["Administrators"]),
    ("jlee", "Jordan Lee", "jlee@gatorsupply.test", ["Accountants"]),
    ("mgarcia", "Maria Garcia", "mgarcia@gatorsupply.test", ["GL Clerks"]),
    ("kwilliams", "Kim Williams", "kwilliams@gatorsupply.test", ["AP Clerks"]),
    ("dbrown", "Dana Brown", "dbrown@gatorsupply.test", ["AR Clerks"]),
    ("rsmith", "Ray Smith", "rsmith@gatorsupply.test", ["Project Managers"]),
    ("tnguyen", "Tom Nguyen", "tnguyen@gatorsupply.test", ["Auditors"]),
    ("spatel", "Sam Patel", "spatel@gatorsupply.test", ["GL Clerks", "Report Viewers"]),
]

ALL_VIEW = "view-all"   # marker: every screen's view (and print) right
GROUPS = {
    "Administrators": ("Every right on every screen", "*"),
    "Accountants": ("Run the books: post in every module, close periods, reconcile the bank", {
        "GL_ACCOUNTS": ["view", "add", "edit"], "GL_PERIODS": ["view", "edit"],
        "GL_BATCHES": ["view", "add", "edit", "delete", "post"],
        "GL_TRANSACTIONS": ["view", "print"], "GL_TRIAL_BALANCE": ["view", "print"],
        "AP_VENDORS": ["view", "add", "edit"], "AP_INVOICES": ["view", "add", "edit", "delete", "post"],
        "AP_PAYMENTS": ["view", "add", "edit", "delete", "post"], "AP_REPORTS": ["view", "print"],
        "AR_CUSTOMERS": ["view", "add", "edit"], "AR_INVOICES": ["view", "add", "edit", "delete", "post"],
        "AR_RECEIPTS": ["view", "add", "edit", "delete", "post"], "AR_REPORTS": ["view", "print"],
        "JC_JOBS": ["view"], "JC_COSTS": ["view", "post"], "JC_REPORTS": ["view", "print"],
        "BK_ACCOUNTS": ["view", "add", "edit"], "BK_TRANSACTIONS": ["view", "post"],
        "BK_RECONCILE": ["view", "edit"]}),
    "GL Clerks": ("Enter journal entries; can't post them", {
        "GL_ACCOUNTS": ["view"], "GL_BATCHES": ["view", "add", "edit"],
        "GL_TRANSACTIONS": ["view"]}),
    "AP Clerks": ("Enter vendor invoices and payments; can't post them", {
        "AP_VENDORS": ["view", "add", "edit"], "AP_INVOICES": ["view", "add", "edit", "delete"],
        "AP_PAYMENTS": ["view", "add", "edit", "delete"], "AP_REPORTS": ["view"]}),
    "AR Clerks": ("Enter customer invoices and receipts; can't post them", {
        "AR_CUSTOMERS": ["view", "add", "edit"], "AR_INVOICES": ["view", "add", "edit", "delete"],
        "AR_RECEIPTS": ["view", "add", "edit", "delete"], "AR_REPORTS": ["view"]}),
    "Project Managers": ("Set up jobs and budgets, charge job costs, watch job profit", {
        "JC_JOBS": ["view", "add", "edit"], "JC_COSTS": ["view", "post"],
        "JC_REPORTS": ["view", "print"], "AR_INVOICES": ["view"]}),
    "Report Viewers": ("Read-only reports", {
        "GL_TRIAL_BALANCE": ["view", "print"], "GL_TRANSACTIONS": ["view", "print"],
        "AP_REPORTS": ["view", "print"], "AR_REPORTS": ["view", "print"],
        "JC_REPORTS": ["view", "print"]}),
    "Auditors": ("Read everything, change nothing", ALL_VIEW),
}

DEPARTMENTS = [("100", "Administration"), ("200", "Sales"), ("300", "Warehouse")]

ACCOUNTS = [  # number, dept, description, type, normal balance
    ("1000", None, "Cash - Operating", "Asset", "D"),
    ("1010", None, "Cash - Payroll", "Asset", "D"),
    ("1200", None, "Accounts Receivable", "Asset", "D"),
    ("1300", None, "Inventory", "Asset", "D"),
    ("1400", None, "Prepaid Expenses", "Asset", "D"),
    ("1500", None, "Equipment", "Asset", "D"),
    ("1510", None, "Accumulated Depreciation", "Asset", "C"),
    ("2000", None, "Accounts Payable", "Liability", "C"),
    ("2100", None, "Accrued Liabilities", "Liability", "C"),
    ("2200", None, "Sales Tax Payable", "Liability", "C"),
    ("2500", None, "Long-term Loan", "Liability", "C"),
    ("3000", None, "Common Stock", "Equity", "C"),
    ("3200", None, "Retained Earnings", "Equity", "C"),
    ("4000", "200", "Sales Revenue", "Revenue", "C"),
    ("4100", "200", "Sales Discounts", "Revenue", "D"),
    ("5000", "300", "Cost of Goods Sold", "Expense", "D"),
    ("6000", "100", "Salaries & Wages", "Expense", "D"),
    ("6000", "200", "Salaries & Wages", "Expense", "D"),
    ("6000", "300", "Salaries & Wages", "Expense", "D"),
    ("6100", "100", "Rent", "Expense", "D"),
    ("6200", "100", "Utilities", "Expense", "D"),
    ("6200", "300", "Utilities", "Expense", "D"),
    ("6300", "200", "Advertising", "Expense", "D"),
    ("6400", "100", "Office Supplies", "Expense", "D"),
    ("6500", "100", "Depreciation Expense", "Expense", "D"),
    ("7000", "100", "Interest Expense", "Expense", "D"),
    ("4200", "200", "Contract Revenue", "Revenue", "C"),
    ("5100", "300", "Job Costs", "Expense", "D"),
    ("6600", "100", "Bank Fees", "Expense", "D"),
]


def d(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT)


def run(reset: bool) -> None:
    if reset:
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    init_db()
    db = SessionLocal()
    if db.scalar(select(User)):
        print("Data already present; use --reset to reload.")
        return
    sync_catalog(db)

    # ---- security
    perms = {(p.screen_code, p.operation): p for p in db.scalars(select(Permission))}
    groups = {}
    for name, (desc, grants) in GROUPS.items():
        if grants == "*":
            chosen = list(perms.values())
        elif grants == ALL_VIEW:
            chosen = [p for (s, op), p in perms.items() if op in ("view", "print")]
        else:
            chosen = [perms[(s, op)] for s, ops in grants.items() for op in ops]
        groups[name] = Group(name=name, description=desc, permissions=chosen)
        db.add(groups[name])
    pw = hash_password(TRAINING_PASSWORD)
    users = {}
    for username, full, email, gnames in USERS:
        users[username] = User(username=username, full_name=full, email=email, password_hash=pw,
                               groups=[groups[g] for g in gnames])
        db.add(users[username])
    db.flush()

    # ---- company, periods, chart of accounts
    for code, name in DEPARTMENTS:
        db.add(Department(code=code, name=name))
    for m in range(1, 13):
        db.add(FiscalPeriod(fiscal_year=YEAR, period_no=m, start_date=date(YEAR, m, 1),
                            end_date=date(YEAR, m, calendar.monthrange(YEAR, m)[1])))
    db.flush()
    acct = {}
    for no, dept, desc, typ, nb in ACCOUNTS:
        a = Account(account_no=no, dept_code=dept, description=desc, account_type=typ,
                    normal_balance=nb)
        db.add(a)
        acct[f"{no}-{dept}" if dept else no] = a
    db.flush()
    db.add(Company(name="Gator Supply Co.", functional_currency="USD",
                   retained_earnings_account_id=acct["3200"].id,
                   ap_control_account_id=acct["2000"].id, ar_control_account_id=acct["1200"].id,
                   job_cost_account_id=acct["5100-300"].id,
                   contract_revenue_account_id=acct["4200-200"].id,
                   accrued_payroll_account_id=acct["2100"].id))
    db.commit()

    admin, jlee, mgarcia = users["admin"], users["jlee"], users["mgarcia"]

    def batch(desc, creator, entries, status="Open"):
        b = GLBatch(description=desc, created_by=creator.id, status=status)
        for i, (when, edesc, ref, lines) in enumerate(entries, start=1):
            b.entries.append(GLEntry(entry_no=i, entry_date=when, description=edesc,
                                     reference=ref, lines=[
                GLLine(line_no=j, account_id=acct[a].id, description=ldesc,
                       debit=d(dr), credit=d(cr))
                for j, (a, ldesc, dr, cr) in enumerate(lines, start=1)]))
        db.add(b)
        db.commit()
        return b

    # ---- opening balances + 11 months of posted activity
    opening = batch("Opening balances FY2026", admin, [(date(YEAR, 1, 1), "Opening balances",
        "OB-2026", [
            ("1000", "", 250000, 0), ("1200", "", 80000, 0), ("1300", "", 150000, 0),
            ("1500", "", 120000, 0), ("1510", "", 0, 30000), ("2000", "", 0, 60000),
            ("2500", "", 0, 100000), ("3000", "", 0, 200000), ("3200", "", 0, 210000)])])
    post_batch(db, opening.id, jlee)

    rng = random.Random(2026)
    for m in range(1, 12):
        end = date(YEAR, m, calendar.monthrange(YEAR, m)[1])
        mon = calendar.month_abbr[m]
        sales = d(rng.uniform(180000, 240000))
        cogs = d(sales * Decimal("0.6"))
        purchases = d(cogs * Decimal(str(rng.uniform(0.97, 1.06))))
        receipts = d(sales * Decimal(str(rng.uniform(0.94, 1.02))))
        payments = d(purchases * Decimal(str(rng.uniform(0.95, 1.02))))
        pay = {k: d(rng.uniform(lo, hi)) for k, lo, hi in
               [("100", 22000, 24000), ("200", 30000, 34000), ("300", 18000, 21000)]}
        util_a, util_w = d(rng.uniform(1100, 1500)), d(rng.uniform(2200, 2900))
        adv = d(rng.uniform(3000, 7000))
        supplies = d(rng.uniform(400, 900))
        interest = d(Decimal("100000") * Decimal("0.065") / 12)
        b = batch(f"{mon} {YEAR} month-end", mgarcia, [
            (end, f"{mon} credit sales", f"SAL-{m:02d}",
             [("1200", "", sales, 0), ("4000-200", "", 0, sales)]),
            (end, f"{mon} cost of goods sold", f"COGS-{m:02d}",
             [("5000-300", "", cogs, 0), ("1300", "", 0, cogs)]),
            (date(YEAR, m, 10), f"{mon} inventory purchases", f"PUR-{m:02d}",
             [("1300", "", purchases, 0), ("2000", "", 0, purchases)]),
            (end, f"{mon} customer receipts", f"REC-{m:02d}",
             [("1000", "", receipts, 0), ("1200", "", 0, receipts)]),
            (date(YEAR, m, 20), f"{mon} vendor payments", f"PAY-{m:02d}",
             [("2000", "", payments, 0), ("1000", "", 0, payments)]),
            (date(YEAR, m, 15), f"{mon} payroll", f"PR-{m:02d}",
             [("6000-100", "Admin", pay["100"], 0), ("6000-200", "Sales", pay["200"], 0),
              ("6000-300", "Warehouse", pay["300"], 0),
              ("1000", "", 0, sum(pay.values()))]),
            (date(YEAR, m, 1), f"{mon} rent", f"RENT-{m:02d}",
             [("6100-100", "", 8500, 0), ("1000", "", 0, 8500)]),
            (end, f"{mon} utilities, advertising, supplies", f"OPEX-{m:02d}",
             [("6200-100", "Office", util_a, 0), ("6200-300", "Warehouse", util_w, 0),
              ("6300-200", "", adv, 0), ("6400-100", "", supplies, 0),
              ("1000", "", 0, util_a + util_w + adv + supplies)]),
            (end, f"{mon} depreciation", f"DEP-{m:02d}",
             [("6500-100", "", 2000, 0), ("1510", "", 0, 2000)]),
            (end, f"{mon} loan payment", f"LOAN-{m:02d}",
             [("7000-100", "Interest", interest, 0), ("2500", "Principal", 1500, 0),
              ("1000", "", 0, interest + 1500)]),
        ])
        post_batch(db, b.id, jlee)

    from .seed_modules import seed_modules
    seed_modules(db, users, acct)

    for p in db.scalars(select(FiscalPeriod).where(FiscalPeriod.period_no <= 10)):
        p.is_locked = True
    db.commit()

    # ---- training exercises (left unposted on purpose)
    batch("Dec accruals - ready for review", jlee, [
        (date(YEAR, 12, 31), "Accrue December audit fee", "ACR-12-01",
         [("6400-100", "Audit fee estimate", 4500, 0), ("2100", "", 0, 4500)]),
        (date(YEAR, 12, 31), "Prepaid insurance - December", "ACR-12-02",
         [("1400", "Annual policy", 12000, 0), ("1000", "", 0, 12000)]),
    ], status="Ready")
    batch("TRAINING: fix the unbalanced entry", mgarcia, [
        (date(YEAR, 11, 28), "Office supplies purchase", "TRN-001",
         [("6400-100", "Printer paper and toner", 642.18, 0), ("2000", "", 0, 624.18)]),
    ])
    batch("TRAINING: posting into a locked period", mgarcia, [
        (date(YEAR, 9, 30), "Late September utility bill", "TRN-002",
         [("6200-300", "", 1875.40, 0), ("2000", "", 0, 1875.40)]),
    ])
    db.close()
    print(f"Seeded. Users: {', '.join(u[0] for u in USERS)}; password: {TRAINING_PASSWORD}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="drop all tables first")
    run(ap.parse_args().reset)
