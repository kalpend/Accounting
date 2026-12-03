"""Bank: accounts, deposits/withdrawals/fees, transfers and reconciliation.

AP payments and AR receipts create bank transactions automatically when posted.
"""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ZERO, Account, BankAccount, BankReconciliation, BankTransaction, User
from ..posting import CENT, post_journal
from ..security import audit, require, require_any

router = APIRouter(prefix="/api/bank", tags=["bank"])

BANK_LOOKUP = require_any(("BK_ACCOUNTS", "view"), ("BK_TRANSACTIONS", "view"),
                          ("BK_RECONCILE", "view"), ("AP_PAYMENTS", "add"),
                          ("AP_PAYMENTS", "edit"), ("AR_RECEIPTS", "add"),
                          ("AR_RECEIPTS", "edit"))


def money(d) -> str:
    return f"{Decimal(d).quantize(CENT)}"


class BankAccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    bank_name: str = ""
    account_last4: str = Field("", max_length=4)
    gl_account_id: int
    next_check_no: int = 1001
    is_active: bool = True


class EntryIn(BaseModel):
    bank_account_id: int
    txn_date: date
    kind: str            # Deposit | Withdrawal | Fee | Interest
    reference: str = ""
    payee: str = ""
    description: str = Field(min_length=1, max_length=100)
    amount: Decimal
    offset_account_id: int


class TransferIn(BaseModel):
    from_account_id: int
    to_account_id: int
    txn_date: date
    amount: Decimal
    description: str = "Transfer"


class ReconcileIn(BaseModel):
    bank_account_id: int
    statement_date: date
    statement_balance: Decimal
    transaction_ids: list[int]


def book_balance(db: Session, bank_id: int, as_of: date | None = None) -> Decimal:
    q = select(func.coalesce(func.sum(BankTransaction.amount), 0)).where(
        BankTransaction.bank_account_id == bank_id)
    if as_of:
        q = q.where(BankTransaction.txn_date <= as_of)
    return Decimal(db.scalar(q))


def acct_out(db: Session, b: BankAccount) -> dict:
    unrec = db.scalar(select(func.count()).select_from(BankTransaction).where(
        BankTransaction.bank_account_id == b.id, BankTransaction.reconciliation_id.is_(None)))
    return {"id": b.id, "code": b.code, "name": b.name, "bank_name": b.bank_name,
            "account_last4": b.account_last4, "gl_account_id": b.gl_account_id,
            "gl_account": b.gl_account.full_number, "next_check_no": b.next_check_no,
            "reconciled_balance": money(b.reconciled_balance),
            "reconciled_through": b.reconciled_through, "is_active": b.is_active,
            "book_balance": money(b.reconciled_balance + book_balance_unreconciled(db, b.id)),
            "unreconciled_count": unrec}


def book_balance_unreconciled(db: Session, bank_id: int) -> Decimal:
    return Decimal(db.scalar(select(func.coalesce(func.sum(BankTransaction.amount), 0)).where(
        BankTransaction.bank_account_id == bank_id, BankTransaction.reconciliation_id.is_(None))))


@router.get("/accounts")
def accounts(db: Session = Depends(get_db), _=Depends(BANK_LOOKUP)):
    return [acct_out(db, b) for b in db.scalars(select(BankAccount).order_by(BankAccount.code))]


@router.post("/accounts", status_code=201)
def create_account(body: BankAccountIn, db: Session = Depends(get_db),
                   user: User = Depends(require("BK_ACCOUNTS", "add"))):
    if db.scalar(select(BankAccount).where(func.lower(BankAccount.code) == body.code.lower())):
        raise HTTPException(409, "That bank code exists.")
    a = db.get(Account, body.gl_account_id)
    if not a or a.account_type != "Asset":
        raise HTTPException(400, "The GL cash account must be an asset account.")
    b = BankAccount(**{**body.model_dump(), "code": body.code.upper()})
    db.add(b)
    db.flush()
    audit(db, user, "BANK_ACCOUNT_CREATED", "bank_account", b.id, b.code)
    db.commit()
    return acct_out(db, b)


@router.put("/accounts/{bank_id}")
def update_account(bank_id: int, body: BankAccountIn, db: Session = Depends(get_db),
                   user: User = Depends(require("BK_ACCOUNTS", "edit"))):
    b = db.get(BankAccount, bank_id)
    if not b:
        raise HTTPException(404, "Not found.")
    for k in ("name", "bank_name", "account_last4", "next_check_no", "is_active"):
        setattr(b, k, getattr(body, k))
    audit(db, user, "BANK_ACCOUNT_UPDATED", "bank_account", b.id, b.code)
    db.commit()
    return acct_out(db, b)


@router.get("/transactions")
def transactions(bank_account_id: int, unreconciled_only: bool = False,
                 db: Session = Depends(get_db),
                 _=Depends(require_any(("BK_TRANSACTIONS", "view"), ("BK_RECONCILE", "view")))):
    q = select(BankTransaction).where(BankTransaction.bank_account_id == bank_account_id)
    if unreconciled_only:
        q = q.where(BankTransaction.reconciliation_id.is_(None))
    return [{"id": t.id, "date": t.txn_date, "kind": t.kind, "reference": t.reference,
             "payee": t.payee, "description": t.description, "amount": money(t.amount),
             "source": t.source, "gl_batch_id": t.gl_batch_id,
             "reconciled": t.reconciliation_id is not None}
            for t in db.scalars(q.order_by(BankTransaction.txn_date.desc(),
                                           BankTransaction.id.desc()).limit(1000))]


@router.post("/entries", status_code=201)
def bank_entry(body: EntryIn, db: Session = Depends(get_db),
               user: User = Depends(require("BK_TRANSACTIONS", "post"))):
    b = db.get(BankAccount, body.bank_account_id)
    if not b or not b.is_active:
        raise HTTPException(400, "Choose an active bank account.")
    if body.kind not in ("Deposit", "Withdrawal", "Fee", "Interest"):
        raise HTTPException(400, "Type must be Deposit, Withdrawal, Fee or Interest.")
    amt = body.amount.quantize(CENT)
    if amt <= 0:
        raise HTTPException(400, "Enter a positive amount.")
    if not db.get(Account, body.offset_account_id):
        raise HTTPException(400, "Choose the account to post against.")
    money_in = body.kind in ("Deposit", "Interest")
    gl = ([(b.gl_account_id, body.description, amt, ZERO),
           (body.offset_account_id, body.description, ZERO, amt)] if money_in else
          [(body.offset_account_id, body.description, amt, ZERO),
           (b.gl_account_id, body.description, ZERO, amt)])
    batch = post_journal(db, user, "BK-EN", f"Bank {body.kind.lower()}: {body.description}",
                         body.txn_date, body.reference, gl)
    t = BankTransaction(bank_account_id=b.id, txn_date=body.txn_date, kind=body.kind,
                        reference=body.reference, payee=body.payee,
                        description=body.description, amount=amt if money_in else -amt,
                        source="BK-EN", gl_batch_id=batch.id)
    db.add(t)
    audit(db, user, "BANK_ENTRY_POSTED", "bank_account", b.id,
          f"{body.kind} {amt}; GL batch {batch.id}")
    db.commit()
    return {"id": t.id, "gl_batch_id": batch.id}


@router.post("/transfers", status_code=201)
def transfer(body: TransferIn, db: Session = Depends(get_db),
             user: User = Depends(require("BK_TRANSACTIONS", "post"))):
    src, dst = db.get(BankAccount, body.from_account_id), db.get(BankAccount, body.to_account_id)
    if not src or not dst or src.id == dst.id:
        raise HTTPException(400, "Choose two different bank accounts.")
    amt = body.amount.quantize(CENT)
    if amt <= 0:
        raise HTTPException(400, "Enter a positive amount.")
    desc = f"{body.description} {src.code} -> {dst.code}"
    batch = post_journal(db, user, "BK-TR", desc, body.txn_date, "TRANSFER",
                         [(dst.gl_account_id, desc, amt, ZERO), (src.gl_account_id, desc, ZERO, amt)])
    for b, sign in ((src, -1), (dst, 1)):
        db.add(BankTransaction(bank_account_id=b.id, txn_date=body.txn_date, kind="Transfer",
                               reference="TRANSFER", description=desc, amount=sign * amt,
                               source="BK-TR", gl_batch_id=batch.id))
    audit(db, user, "BANK_TRANSFER_POSTED", "bank_account", src.id, f"{desc} {amt}")
    db.commit()
    return {"gl_batch_id": batch.id}


@router.post("/reconciliations", status_code=201)
def reconcile(body: ReconcileIn, db: Session = Depends(get_db),
              user: User = Depends(require("BK_RECONCILE", "edit"))):
    """Mark the cleared transactions. Last reconciled balance + cleared must equal the statement."""
    b = db.scalar(select(BankAccount).where(BankAccount.id == body.bank_account_id)
                  .with_for_update())
    if not b:
        raise HTTPException(404, "Not found.")
    txns = list(db.scalars(select(BankTransaction).where(
        BankTransaction.id.in_(body.transaction_ids or [0]),
        BankTransaction.bank_account_id == b.id, BankTransaction.reconciliation_id.is_(None))))
    if len(txns) != len(set(body.transaction_ids)):
        raise HTTPException(400, "Some transactions are not open on this account.")
    if any(t.txn_date > body.statement_date for t in txns):
        raise HTTPException(400, "A cleared transaction is dated after the statement date.")
    cleared = b.reconciled_balance + sum((t.amount for t in txns), ZERO)
    diff = body.statement_balance.quantize(CENT) - cleared
    if diff != 0:
        raise HTTPException(422, {"message": f"Not reconciled: the difference is {diff:,.2f}.",
                                  "errors": [f"Cleared balance {cleared:,.2f} vs statement "
                                             f"{body.statement_balance:,.2f}."]})
    r = BankReconciliation(bank_account_id=b.id, statement_date=body.statement_date,
                           statement_balance=body.statement_balance, completed_by=user.id)
    db.add(r)
    db.flush()
    for t in txns:
        t.reconciliation_id = r.id
    b.reconciled_balance, b.reconciled_through = cleared, body.statement_date
    audit(db, user, "BANK_RECONCILED", "bank_account", b.id,
          f"statement {body.statement_date} balance {body.statement_balance}; {len(txns)} cleared")
    db.commit()
    return {"id": r.id, "message": "Reconciled."}


@router.get("/reconciliations")
def reconciliations(bank_account_id: int, db: Session = Depends(get_db),
                    _=Depends(require("BK_RECONCILE", "view"))):
    rows = db.scalars(select(BankReconciliation).where(
        BankReconciliation.bank_account_id == bank_account_id)
        .order_by(BankReconciliation.statement_date.desc()))
    return [{"id": r.id, "statement_date": r.statement_date,
             "statement_balance": money(r.statement_balance), "completed_at": r.completed_at}
            for r in rows]
