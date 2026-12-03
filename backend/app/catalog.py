"""The screens and operations that rights can be granted on.

Add a module's screens here; `sync_catalog` creates any missing rows at startup.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Permission, Screen

# (code, name, module, operations)
SCREENS = [
    ("GL_ACCOUNTS", "Chart of Accounts", "GL", ["view", "add", "edit"]),
    ("GL_PERIODS", "Fiscal Periods", "GL", ["view", "edit"]),
    ("GL_BATCHES", "Journal Entry Batches", "GL", ["view", "add", "edit", "delete", "post"]),
    ("GL_TRANSACTIONS", "Account Transactions", "GL", ["view", "print"]),
    ("GL_TRIAL_BALANCE", "Trial Balance", "GL", ["view", "print"]),
    ("AP_VENDORS", "Vendors", "AP", ["view", "add", "edit"]),
    ("AP_INVOICES", "AP Invoices & Credit Notes", "AP", ["view", "add", "edit", "delete", "post"]),
    ("AP_PAYMENTS", "AP Payments", "AP", ["view", "add", "edit", "delete", "post"]),
    ("AP_REPORTS", "AP Aging & Vendor Activity", "AP", ["view", "print"]),
    ("AR_CUSTOMERS", "Customers", "AR", ["view", "add", "edit"]),
    ("AR_INVOICES", "AR Invoices & Credit Notes", "AR", ["view", "add", "edit", "delete", "post"]),
    ("AR_RECEIPTS", "AR Receipts", "AR", ["view", "add", "edit", "delete", "post"]),
    ("AR_REPORTS", "AR Aging & Customer Statements", "AR", ["view", "print"]),
    ("JC_JOBS", "Jobs, Budgets & Cost Codes", "Job Cost", ["view", "add", "edit"]),
    ("JC_COSTS", "Job Cost Entries", "Job Cost", ["view", "post"]),
    ("JC_REPORTS", "Job Profitability & WIP", "Job Cost", ["view", "print"]),
    ("BK_ACCOUNTS", "Bank Accounts", "Bank", ["view", "add", "edit"]),
    ("BK_TRANSACTIONS", "Bank Transactions & Transfers", "Bank", ["view", "post"]),
    ("BK_RECONCILE", "Bank Reconciliation", "Bank", ["view", "edit"]),
    ("ADMIN_USERS", "Users", "Admin", ["view", "add", "edit"]),
    ("ADMIN_GROUPS", "Groups & Rights", "Admin", ["view", "add", "edit", "delete"]),
    ("ADMIN_AUDIT", "Audit Log", "Admin", ["view"]),
]


def sync_catalog(db: Session) -> None:
    existing = {s.code for s in db.scalars(select(Screen))}
    perms = {(p.screen_code, p.operation) for p in db.scalars(select(Permission))}
    for order, (code, name, module, ops) in enumerate(SCREENS):
        if code not in existing:
            db.add(Screen(code=code, name=name, module=module, sort_order=order))
            db.flush()
        for op in ops:
            if (code, op) not in perms:
                db.add(Permission(screen_code=code, operation=op))
    db.commit()
