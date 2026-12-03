"""Job Cost: jobs, cost codes, budgets, direct cost entries and profitability / WIP.

Costs reach a job from AP invoice lines and direct cost entries (e.g. labor);
billings reach it from AR invoice lines.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import ZERO, Account, Company, CostCode, Job, JobBudget, JobTransaction, Party, User
from ..posting import CENT, post_journal
from ..security import audit, require, require_any

router = APIRouter(prefix="/api/jc", tags=["job cost"])

JOB_LOOKUP = require_any(("JC_JOBS", "view"), ("JC_COSTS", "post"), ("JC_REPORTS", "view"),
                         ("AP_INVOICES", "add"), ("AP_INVOICES", "edit"),
                         ("AR_INVOICES", "add"), ("AR_INVOICES", "edit"))


def money(d) -> str:
    return f"{Decimal(d).quantize(CENT)}"


class BudgetIn(BaseModel):
    cost_code_id: int
    amount: Decimal


class JobIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    customer_id: int | None = None
    status: str = "Open"
    contract_amount: Decimal = ZERO
    billing_type: str = "Fixed fee"
    start_date: date | None = None
    budgets: list[BudgetIn] = []


class CostCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=60)


class CostEntryIn(BaseModel):
    job_id: int
    cost_code_id: int
    txn_date: date
    description: str = Field(min_length=1, max_length=100)
    reference: str = ""
    amount: Decimal
    offset_account_id: int | None = None


def job_out(j: Job) -> dict:
    return {"id": j.id, "code": j.code, "name": j.name, "customer_id": j.customer_id,
            "customer": j.customer.name if j.customer else None, "status": j.status,
            "contract_amount": money(j.contract_amount), "billing_type": j.billing_type,
            "start_date": j.start_date,
            "budgets": [{"cost_code_id": b.cost_code_id, "amount": money(b.amount)}
                        for b in j.budgets],
            "budget_total": money(sum((b.amount for b in j.budgets), ZERO))}


def _jobs():
    return select(Job).options(selectinload(Job.customer), selectinload(Job.budgets))


@router.get("/cost-codes")
def cost_codes(db: Session = Depends(get_db), _=Depends(JOB_LOOKUP)):
    return [{"id": c.id, "code": c.code, "name": c.name}
            for c in db.scalars(select(CostCode).order_by(CostCode.code))]


@router.post("/cost-codes", status_code=201)
def add_cost_code(body: CostCodeIn, db: Session = Depends(get_db),
                  user: User = Depends(require("JC_JOBS", "add"))):
    if db.scalar(select(CostCode).where(func.lower(CostCode.code) == body.code.lower())):
        raise HTTPException(409, "That cost code exists.")
    c = CostCode(code=body.code.upper(), name=body.name)
    db.add(c)
    db.flush()
    audit(db, user, "JC_COST_CODE_CREATED", "cost_code", c.id, c.code)
    db.commit()
    return {"id": c.id, "code": c.code, "name": c.name}


@router.get("/jobs")
def list_jobs(db: Session = Depends(get_db), _=Depends(JOB_LOOKUP)):
    return [job_out(j) for j in db.scalars(_jobs().order_by(Job.code))]


def _apply_job(db: Session, j: Job, body: JobIn) -> None:
    if body.status not in ("Open", "Closed"):
        raise HTTPException(400, "Status must be Open or Closed.")
    if body.customer_id:
        c = db.get(Party, body.customer_id)
        if not c or c.ledger != "AR":
            raise HTTPException(400, "Unknown customer.")
    j.name, j.customer_id, j.status = body.name, body.customer_id or None, body.status
    j.contract_amount, j.billing_type = body.contract_amount.quantize(CENT), body.billing_type
    j.start_date = body.start_date
    j.budgets.clear()
    db.flush()
    seen = set()
    for b in body.budgets:
        if b.cost_code_id in seen or not db.get(CostCode, b.cost_code_id):
            raise HTTPException(400, "Each budget line needs a different, valid cost code.")
        seen.add(b.cost_code_id)
        if b.amount:
            j.budgets.append(JobBudget(cost_code_id=b.cost_code_id, amount=b.amount.quantize(CENT)))


@router.post("/jobs", status_code=201)
def create_job(body: JobIn, db: Session = Depends(get_db),
               user: User = Depends(require("JC_JOBS", "add"))):
    if db.scalar(select(Job).where(func.lower(Job.code) == body.code.strip().lower())):
        raise HTTPException(409, "That job code exists.")
    j = Job(code=body.code.strip().upper(), name=body.name, budgets=[])
    _apply_job(db, j, body)
    db.add(j)
    db.flush()
    audit(db, user, "JC_JOB_CREATED", "job", j.id, f"{j.code} {j.name}")
    db.commit()
    return job_out(db.scalar(_jobs().where(Job.id == j.id)))


@router.put("/jobs/{job_id}")
def update_job(job_id: int, body: JobIn, db: Session = Depends(get_db),
               user: User = Depends(require("JC_JOBS", "edit"))):
    j = db.scalar(_jobs().where(Job.id == job_id))
    if not j:
        raise HTTPException(404, "Job not found.")
    _apply_job(db, j, body)
    audit(db, user, "JC_JOB_UPDATED", "job", j.id, f"{j.code}; status {j.status}")
    db.commit()
    db.expire_all()
    return job_out(db.scalar(_jobs().where(Job.id == j.id)))


@router.get("/transactions")
def job_transactions(job_id: int | None = None, db: Session = Depends(get_db),
                     _=Depends(require_any(("JC_COSTS", "view"), ("JC_REPORTS", "view")))):
    q = select(JobTransaction, Job.code, CostCode.code).join(Job).outerjoin(
        CostCode, CostCode.id == JobTransaction.cost_code_id)
    if job_id:
        q = q.where(JobTransaction.job_id == job_id)
    rows = db.execute(q.order_by(JobTransaction.txn_date.desc(), JobTransaction.id.desc())
                      .limit(500)).all()
    return [{"id": t.id, "job": jc, "cost_code": cc, "date": t.txn_date, "kind": t.kind,
             "source": t.source, "reference": t.reference, "description": t.description,
             "amount": money(t.amount), "gl_batch_id": t.gl_batch_id} for t, jc, cc in rows]


@router.post("/costs", status_code=201)
def post_cost(body: CostEntryIn, db: Session = Depends(get_db),
              user: User = Depends(require("JC_COSTS", "post"))):
    """Charge a direct cost (labor, equipment use, materials from stock) to a job and post it."""
    j, cc = db.get(Job, body.job_id), db.get(CostCode, body.cost_code_id)
    if not j or j.status != "Open":
        raise HTTPException(400, "Choose an open job.")
    if not cc:
        raise HTTPException(400, "Choose a cost code.")
    amt = body.amount.quantize(CENT)
    if amt == 0:
        raise HTTPException(400, "Enter an amount.")
    co = db.scalar(select(Company))
    offset = body.offset_account_id or co.accrued_payroll_account_id
    if not db.get(Account, offset):
        raise HTTPException(400, "Unknown offset account.")
    desc = f"{j.code} {cc.code}: {body.description}"
    batch = post_journal(db, user, "JC-CO", f"Job cost {desc}", body.txn_date,
                         body.reference or j.code,
                         [(co.job_cost_account_id, desc, amt, ZERO), (offset, desc, ZERO, amt)])
    t = JobTransaction(job_id=j.id, cost_code_id=cc.id, txn_date=body.txn_date, kind="Cost",
                       source="JC-CO", reference=body.reference, description=body.description,
                       amount=amt, gl_batch_id=batch.id)
    db.add(t)
    audit(db, user, "JC_COST_POSTED", "job", j.id, f"{cc.code} {amt}; GL batch {batch.id}")
    db.commit()
    return {"id": t.id, "gl_batch_id": batch.id}


@router.get("/profitability")
def profitability(db: Session = Depends(get_db), _=Depends(require("JC_REPORTS", "view"))):
    """Budget vs actual by cost code, plus percent-complete WIP for every job.

    % complete = cost to date / total budget (cost-to-cost method)
    earned revenue = contract x % complete
    over/(under) billed = billed to date - earned revenue
    """
    codes = {c.id: c for c in db.scalars(select(CostCode))}
    cost = defaultdict(lambda: ZERO)
    billed = defaultdict(lambda: ZERO)
    for t in db.scalars(select(JobTransaction)):
        if t.kind == "Cost":
            cost[(t.job_id, t.cost_code_id)] += t.amount
        else:
            billed[t.job_id] += t.amount
    out = []
    for j in db.scalars(_jobs().order_by(Job.code)):
        budgets = {b.cost_code_id: b.amount for b in j.budgets}
        code_ids = sorted(set(budgets) | {cc for (jid, cc) in cost if jid == j.id},
                          key=lambda c: codes[c].code if c in codes else "")
        lines, tb, ta = [], ZERO, ZERO
        for cid in code_ids:
            b, a = budgets.get(cid, ZERO), cost.get((j.id, cid), ZERO)
            tb, ta = tb + b, ta + a
            lines.append({"cost_code": codes[cid].code if cid in codes else "-",
                          "name": codes[cid].name if cid in codes else "No cost code",
                          "budget": money(b), "actual": money(a), "variance": money(b - a),
                          "pct_used": float(a / b * 100) if b else None})
        pct = min(ta / tb, Decimal(1)) if tb else ZERO
        earned = (j.contract_amount * pct).quantize(CENT)
        out.append({
            **job_out(j), "lines": lines, "budget_total": money(tb), "cost_to_date": money(ta),
            "billed_to_date": money(billed[j.id]), "pct_complete": float(pct * 100),
            "earned_revenue": money(earned), "over_under_billed": money(billed[j.id] - earned),
            "gross_profit_to_date": money(earned - ta),
            "projected_profit": money(j.contract_amount - tb),
        })
    return out
