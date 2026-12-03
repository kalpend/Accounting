from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import (
    ACCOUNT_TYPES, INCOME_STATEMENT_TYPES, ZERO, Account, Company, Department,
    FiscalPeriod, GLBatch, GLEntry, GLLine, GLPeriodBalance, GLTransaction, User,
)
from ..posting import CENT, entry_totals, load_batch, period_for, post_batch, validate_batch
from ..security import audit, require, require_any

# Account lists are needed for lookups on several screens, not just the chart of accounts.
ACCOUNT_LOOKUP = require_any(
    ("GL_ACCOUNTS", "view"), ("GL_BATCHES", "add"), ("GL_BATCHES", "edit"),
    ("GL_TRANSACTIONS", "view"), ("AP_VENDORS", "edit"), ("AP_VENDORS", "add"),
    ("AP_INVOICES", "add"), ("AP_INVOICES", "edit"), ("AR_CUSTOMERS", "add"),
    ("AR_CUSTOMERS", "edit"), ("AR_INVOICES", "add"), ("AR_INVOICES", "edit"),
    ("JC_COSTS", "post"), ("BK_TRANSACTIONS", "post"), ("BK_ACCOUNTS", "add"))

router = APIRouter(prefix="/api/gl", tags=["general ledger"])


# ------------------------------------------------------------------ schemas

class AccountIn(BaseModel):
    account_no: str = Field(min_length=1, max_length=10)
    dept_code: str | None = None
    description: str = Field(min_length=1, max_length=100)
    account_type: str
    normal_balance: str
    is_active: bool = True
    allow_posting: bool = True


class LineIn(BaseModel):
    account_id: int
    description: str = ""
    debit: Decimal = ZERO
    credit: Decimal = ZERO


class EntryIn(BaseModel):
    entry_date: date
    description: str = Field(min_length=1, max_length=100)
    reference: str = ""
    lines: list[LineIn]


class BatchIn(BaseModel):
    description: str = Field(min_length=1, max_length=100)


class ReverseIn(BaseModel):
    reversal_date: date


# ------------------------------------------------------------------ helpers

def money(d: Decimal) -> str:
    return f"{d.quantize(CENT)}"


def account_out(a: Account) -> dict:
    return {"id": a.id, "account_no": a.account_no, "dept_code": a.dept_code,
            "full_number": a.full_number, "description": a.description,
            "account_type": a.account_type, "normal_balance": a.normal_balance,
            "is_active": a.is_active, "allow_posting": a.allow_posting}


def entry_out(e: GLEntry) -> dict:
    dr, cr = entry_totals(e)
    return {
        "id": e.id, "entry_no": e.entry_no, "entry_date": e.entry_date,
        "description": e.description, "reference": e.reference,
        "total_debit": money(dr), "total_credit": money(cr), "balanced": dr == cr,
        "lines": [{"id": l.id, "line_no": l.line_no, "account_id": l.account_id,
                   "account": l.account.full_number, "account_description": l.account.description,
                   "description": l.description, "debit": money(l.debit),
                   "credit": money(l.credit)} for l in e.lines],
    }


def batch_summary(b: GLBatch) -> dict:
    dr = sum((entry_totals(e)[0] for e in b.entries), ZERO)
    cr = sum((entry_totals(e)[1] for e in b.entries), ZERO)
    return {
        "id": b.id, "description": b.description, "source_code": b.source_code,
        "status": b.status, "posting_seq": b.posting_seq, "entry_count": len(b.entries),
        "total_debit": money(dr), "total_credit": money(cr),
        "created_by": b.creator.username, "created_at": b.created_at,
        "posted_by": b.poster.username if b.poster else None, "posted_at": b.posted_at,
    }


def require_open(b: GLBatch) -> None:
    if b.status != "Open":
        raise HTTPException(409, f"Batch {b.id} is {b.status}. Only Open batches can be changed.")


def build_lines(db: Session, lines: list[LineIn]) -> list[GLLine]:
    out = []
    for i, l in enumerate(lines, start=1):
        dr, cr = l.debit.quantize(CENT), l.credit.quantize(CENT)
        if dr < 0 or cr < 0:
            raise HTTPException(400, f"Line {i}: amounts can't be negative.")
        if dr > 0 and cr > 0:
            raise HTTPException(400, f"Line {i}: enter a debit or a credit, not both.")
        acct = db.get(Account, l.account_id)
        if not acct:
            raise HTTPException(400, f"Line {i}: unknown account.")
        out.append(GLLine(line_no=i, account_id=acct.id, account=acct,
                          description=l.description[:100], debit=dr, credit=cr))
    if not out:
        raise HTTPException(400, "An entry needs at least one line.")
    return out


# ------------------------------------------------------------------ setup

@router.get("/company")
def company(db: Session = Depends(get_db), _=Depends(require("GL_ACCOUNTS", "view"))):
    c = db.scalar(select(Company))
    return {"name": c.name, "functional_currency": c.functional_currency} if c else {}


@router.get("/departments")
def departments(db: Session = Depends(get_db), _=Depends(ACCOUNT_LOOKUP)):
    return [{"code": d.code, "name": d.name}
            for d in db.scalars(select(Department).order_by(Department.code))]


@router.get("/accounts")
def list_accounts(db: Session = Depends(get_db), _=Depends(ACCOUNT_LOOKUP)):
    rows = db.scalars(select(Account).order_by(Account.account_no, Account.dept_code))
    return [account_out(a) for a in rows]


def _check_account(body: AccountIn, db: Session) -> None:
    if body.account_type not in ACCOUNT_TYPES:
        raise HTTPException(400, f"Account type must be one of {', '.join(ACCOUNT_TYPES)}.")
    if body.normal_balance not in ("D", "C"):
        raise HTTPException(400, "Normal balance must be D or C.")
    if body.dept_code and not db.get(Department, body.dept_code):
        raise HTTPException(400, "Unknown department.")


@router.post("/accounts", status_code=201)
def create_account(body: AccountIn, db: Session = Depends(get_db),
                   user: User = Depends(require("GL_ACCOUNTS", "add"))):
    _check_account(body, db)
    dept = body.dept_code or None
    dup = db.scalar(select(Account).where(Account.account_no == body.account_no,
                                          Account.dept_code.is_(None) if dept is None
                                          else Account.dept_code == dept))
    if dup:
        raise HTTPException(409, f"Account {dup.full_number} already exists.")
    a = Account(**{**body.model_dump(), "dept_code": dept})
    db.add(a)
    db.flush()
    audit(db, user, "ACCOUNT_CREATED", "gl_account", a.id, a.full_number)
    db.commit()
    return account_out(a)


@router.put("/accounts/{account_id}")
def update_account(account_id: int, body: AccountIn, db: Session = Depends(get_db),
                   user: User = Depends(require("GL_ACCOUNTS", "edit"))):
    a = db.get(Account, account_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    _check_account(body, db)
    used = db.scalar(select(exists().where(GLTransaction.account_id == a.id)))
    if used and (body.account_no != a.account_no or (body.dept_code or None) != a.dept_code
                 or body.account_type != a.account_type):
        raise HTTPException(409, "This account has posted transactions, so its number and "
                                 "type can't change. Make it inactive and create a new one.")
    for k, v in body.model_dump().items():
        setattr(a, k, v or None if k == "dept_code" else v)
    audit(db, user, "ACCOUNT_UPDATED", "gl_account", a.id, a.full_number)
    db.commit()
    return account_out(a)


@router.get("/periods")
def list_periods(db: Session = Depends(get_db), _=Depends(require("GL_PERIODS", "view"))):
    rows = db.scalars(select(FiscalPeriod).order_by(FiscalPeriod.fiscal_year,
                                                    FiscalPeriod.period_no))
    return [{"id": p.id, "fiscal_year": p.fiscal_year, "period_no": p.period_no,
             "start_date": p.start_date, "end_date": p.end_date, "is_locked": p.is_locked}
            for p in rows]


@router.post("/periods/{period_id}/{action}")
def lock_period(period_id: int, action: str, db: Session = Depends(get_db),
                user: User = Depends(require("GL_PERIODS", "edit"))):
    if action not in ("lock", "unlock"):
        raise HTTPException(404, "Not found")
    p = db.get(FiscalPeriod, period_id)
    if not p:
        raise HTTPException(404, "Period not found.")
    p.is_locked = action == "lock"
    audit(db, user, f"PERIOD_{action.upper()}ED", "fiscal_period", p.id,
          f"{p.fiscal_year}-{p.period_no:02d}")
    db.commit()
    return {"id": p.id, "is_locked": p.is_locked}


# ------------------------------------------------------------------ batches & entries

def _batch_query():
    return select(GLBatch).options(
        selectinload(GLBatch.entries).selectinload(GLEntry.lines).selectinload(GLLine.account),
        selectinload(GLBatch.creator), selectinload(GLBatch.poster))


@router.get("/batches")
def list_batches(status: str | None = None, db: Session = Depends(get_db),
                 _=Depends(require("GL_BATCHES", "view"))):
    q = _batch_query().where(GLBatch.status != "Deleted").order_by(GLBatch.id.desc())
    if status:
        q = q.where(GLBatch.status == status)
    return [batch_summary(b) for b in db.scalars(q)]


def _get_batch(db: Session, batch_id: int) -> GLBatch:
    b = db.scalar(_batch_query().where(GLBatch.id == batch_id))
    if not b or b.status == "Deleted":
        raise HTTPException(404, "Batch not found.")
    return b


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db),
              _=Depends(require("GL_BATCHES", "view"))):
    b = _get_batch(db, batch_id)
    out = batch_summary(b)
    out["entries"] = [entry_out(e) for e in b.entries]
    out["problems"] = validate_batch(db, b) if b.status in ("Open", "Ready") else []
    return out


@router.post("/batches", status_code=201)
def create_batch(body: BatchIn, db: Session = Depends(get_db),
                 user: User = Depends(require("GL_BATCHES", "add"))):
    b = GLBatch(description=body.description, created_by=user.id)
    db.add(b)
    db.flush()
    audit(db, user, "BATCH_CREATED", "gl_batch", b.id, b.description)
    db.commit()
    return get_batch(b.id, db)


@router.put("/batches/{batch_id}")
def rename_batch(batch_id: int, body: BatchIn, db: Session = Depends(get_db),
                 user: User = Depends(require("GL_BATCHES", "edit"))):
    b = _get_batch(db, batch_id)
    require_open(b)
    b.description = body.description
    db.commit()
    return get_batch(b.id, db)


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require("GL_BATCHES", "delete"))):
    b = _get_batch(db, batch_id)
    if b.status not in ("Open", "Ready"):
        raise HTTPException(409, "Posted batches can't be deleted. Reverse them instead.")
    b.status = "Deleted"
    audit(db, user, "BATCH_DELETED", "gl_batch", b.id, b.description)
    db.commit()
    return {"message": f"Batch {b.id} deleted."}


@router.post("/batches/{batch_id}/entries", status_code=201)
def add_entry(batch_id: int, body: EntryIn, db: Session = Depends(get_db),
              user: User = Depends(require("GL_BATCHES", "add"))):
    b = _get_batch(db, batch_id)
    require_open(b)
    next_no = max((e.entry_no for e in b.entries), default=0) + 1
    e = GLEntry(batch_id=b.id, entry_no=next_no, entry_date=body.entry_date,
                description=body.description, reference=body.reference,
                lines=build_lines(db, body.lines))
    db.add(e)
    db.commit()
    return get_batch(b.id, db)


@router.put("/batches/{batch_id}/entries/{entry_id}")
def update_entry(batch_id: int, entry_id: int, body: EntryIn, db: Session = Depends(get_db),
                 user: User = Depends(require("GL_BATCHES", "edit"))):
    b = _get_batch(db, batch_id)
    require_open(b)
    e = next((x for x in b.entries if x.id == entry_id), None)
    if not e:
        raise HTTPException(404, "Entry not found.")
    e.entry_date, e.description, e.reference = body.entry_date, body.description, body.reference
    e.lines.clear()
    db.flush()
    e.lines.extend(build_lines(db, body.lines))
    db.commit()
    db.expire_all()
    return get_batch(b.id, db)


@router.delete("/batches/{batch_id}/entries/{entry_id}")
def delete_entry(batch_id: int, entry_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require("GL_BATCHES", "edit"))):
    b = _get_batch(db, batch_id)
    require_open(b)
    e = next((x for x in b.entries if x.id == entry_id), None)
    if not e:
        raise HTTPException(404, "Entry not found.")
    b.entries.remove(e)
    db.commit()
    return get_batch(b.id, db)


@router.post("/batches/{batch_id}/ready")
def mark_ready(batch_id: int, db: Session = Depends(get_db),
               user: User = Depends(require("GL_BATCHES", "edit"))):
    b = _get_batch(db, batch_id)
    require_open(b)
    errors = validate_batch(db, b)
    if errors:
        raise HTTPException(422, {"message": "Fix these before marking the batch ready.",
                                  "errors": errors})
    b.status = "Ready"
    audit(db, user, "BATCH_READY", "gl_batch", b.id)
    db.commit()
    return get_batch(b.id, db)


@router.post("/batches/{batch_id}/reopen")
def reopen(batch_id: int, db: Session = Depends(get_db),
           user: User = Depends(require("GL_BATCHES", "edit"))):
    b = _get_batch(db, batch_id)
    if b.status != "Ready":
        raise HTTPException(409, "Only Ready batches can be reopened.")
    b.status = "Open"
    audit(db, user, "BATCH_REOPENED", "gl_batch", b.id)
    db.commit()
    return get_batch(b.id, db)


@router.post("/batches/{batch_id}/post")
def post(batch_id: int, db: Session = Depends(get_db),
         user: User = Depends(require("GL_BATCHES", "post"))):
    post_batch(db, batch_id, user)
    db.expire_all()
    return get_batch(batch_id, db)


@router.post("/batches/{batch_id}/reverse", status_code=201)
def reverse(batch_id: int, body: ReverseIn, db: Session = Depends(get_db),
            user: User = Depends(require("GL_BATCHES", "add"))):
    src = _get_batch(db, batch_id)
    if src.status != "Posted":
        raise HTTPException(409, "Only posted batches can be reversed.")
    nb = GLBatch(description=f"Reversal of batch {src.id}: {src.description}"[:100],
                 created_by=user.id)
    for e in src.entries:
        nb.entries.append(GLEntry(
            entry_no=e.entry_no, entry_date=body.reversal_date,
            description=f"Reverse: {e.description}"[:100], reference=f"REV-B{src.id}",
            lines=[GLLine(line_no=l.line_no, account_id=l.account_id, description=l.description,
                          debit=l.credit, credit=l.debit) for l in e.lines]))
    db.add(nb)
    db.flush()
    audit(db, user, "BATCH_REVERSAL_CREATED", "gl_batch", nb.id, f"reverses batch {src.id}")
    db.commit()
    return get_batch(nb.id, db)


# ------------------------------------------------------------------ reports & inquiry

@router.get("/trial-balance")
def trial_balance(fiscal_year: int, period_no: int, db: Session = Depends(get_db),
                  _=Depends(require("GL_TRIAL_BALANCE", "view"))):
    is_type = Account.account_type.in_(INCOME_STATEMENT_TYPES)
    up_to = or_(FiscalPeriod.fiscal_year < fiscal_year,
                and_(FiscalPeriod.fiscal_year == fiscal_year,
                     FiscalPeriod.period_no <= period_no))
    this_year = FiscalPeriod.fiscal_year == fiscal_year
    net = GLPeriodBalance.debit - GLPeriodBalance.credit
    rows = db.execute(
        select(Account.id,
               func.coalesce(func.sum(case((and_(up_to, or_(~is_type, this_year)), net),
                                           else_=0)), 0),
               func.coalesce(func.sum(case((and_(is_type, FiscalPeriod.fiscal_year < fiscal_year),
                                                 net), else_=0)), 0),
               func.coalesce(func.sum(case((and_(this_year,
                                                 FiscalPeriod.period_no == period_no), net),
                                           else_=0)), 0))
        .join(GLPeriodBalance, GLPeriodBalance.account_id == Account.id)
        .join(FiscalPeriod, FiscalPeriod.id == GLPeriodBalance.period_id)
        .group_by(Account.id)).all()
    balances = {r[0]: [Decimal(r[1]), Decimal(r[3])] for r in rows}
    prior_pl = sum((Decimal(r[2]) for r in rows), ZERO)
    co = db.scalar(select(Company))
    if prior_pl and co and co.retained_earnings_account_id:
        balances.setdefault(co.retained_earnings_account_id, [ZERO, ZERO])[0] += prior_pl

    out, tdr, tcr = [], ZERO, ZERO
    for a in db.scalars(select(Account).order_by(Account.account_no, Account.dept_code)):
        bal, activity = balances.get(a.id, [ZERO, ZERO])
        if bal == 0 and activity == 0:
            continue
        dr, cr = (bal, ZERO) if bal > 0 else (ZERO, -bal)
        tdr += dr
        tcr += cr
        out.append({"account_id": a.id, "account": a.full_number, "description": a.description,
                    "account_type": a.account_type, "debit": money(dr), "credit": money(cr),
                    "period_activity": money(activity)})
    return {"fiscal_year": fiscal_year, "period_no": period_no, "rows": out,
            "total_debit": money(tdr), "total_credit": money(tcr), "balanced": tdr == tcr}


@router.get("/transactions")
def transactions(account_id: int, date_from: date, date_to: date,
                 db: Session = Depends(get_db),
                 _=Depends(require("GL_TRANSACTIONS", "view"))):
    a = db.get(Account, account_id)
    if not a:
        raise HTTPException(404, "Account not found.")
    q_open = select(func.coalesce(func.sum(GLTransaction.debit - GLTransaction.credit), 0)) \
        .where(GLTransaction.account_id == a.id, GLTransaction.entry_date < date_from)
    if a.account_type in INCOME_STATEMENT_TYPES:
        p = period_for(db, date_from)
        if p:  # income statement accounts start each fiscal year at zero
            year_start = db.scalar(select(func.min(FiscalPeriod.start_date))
                                   .where(FiscalPeriod.fiscal_year == p.fiscal_year))
            q_open = q_open.where(GLTransaction.entry_date >= year_start)
    opening = Decimal(db.scalar(q_open))
    rows = db.scalars(select(GLTransaction).where(
        GLTransaction.account_id == a.id, GLTransaction.entry_date >= date_from,
        GLTransaction.entry_date <= date_to).order_by(GLTransaction.entry_date,
                                                      GLTransaction.id))
    running, out = opening, []
    for t in rows:
        running += t.debit - t.credit
        out.append({"id": t.id, "date": t.entry_date, "posting_seq": t.posting_seq,
                    "batch_id": t.batch_id, "source": t.source_code,
                    "description": t.description, "reference": t.reference,
                    "debit": money(t.debit), "credit": money(t.credit),
                    "balance": money(running)})
    return {"account": account_out(a), "opening_balance": money(opening),
            "closing_balance": money(running), "rows": out}
