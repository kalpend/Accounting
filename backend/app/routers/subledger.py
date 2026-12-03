"""Accounts Payable and Accounts Receivable.

Both ledgers share one implementation. URLs start /api/ap or /api/ar. Rights are checked
against that ledger's own screens (AP_INVOICES, AR_RECEIPTS, ...).

GL effect when posting:
  AP invoice   Dr expense lines        Cr AP control      (credit note: reversed)
  AR invoice   Dr AR control           Cr revenue lines   (credit note: reversed)
  AP payment   Dr AP control           Cr bank's cash account
  AR receipt   Dr bank's cash account  Cr AR control
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import (
    ZERO, Account, BankAccount, BankTransaction, Company, CostCode, Job, JobTransaction,
    Party, SLApplication, SLDocument, SLDocumentLine, SLPayment, User,
)
from ..posting import CENT, post_journal
from ..security import audit, current_user, user_rights, utcnow

router = APIRouter(prefix="/api/{ledger}", tags=["AP / AR"])

LEDGERS = {
    "ap": {"code": "AP", "party": "AP_VENDORS", "doc": "AP_INVOICES", "pay": "AP_PAYMENTS",
           "rep": "AP_REPORTS", "party_word": "Vendor", "pay_word": "Payment"},
    "ar": {"code": "AR", "party": "AR_CUSTOMERS", "doc": "AR_INVOICES", "pay": "AR_RECEIPTS",
           "rep": "AR_REPORTS", "party_word": "Customer", "pay_word": "Receipt"},
}


def need(*rights: tuple[str, str], also: tuple[tuple[str, str], ...] = ()):
    """Allow the request if the user holds any of (kind, operation) on this ledger's screens,
    or any of the exact rights in `also`."""
    def dep(ledger: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        cfg = LEDGERS.get(ledger)
        if not cfg:
            raise HTTPException(404, "Not found")
        held = user_rights(db, user.id)
        if not any((cfg[k], op) in held for k, op in rights) and not held & set(also):
            k, op = rights[0]
            raise HTTPException(403, f"You don't have the '{op}' right on {cfg[k]}.")
        return user
    return dep


def money(d) -> str:
    return f"{Decimal(d).quantize(CENT)}"


def company(db: Session) -> Company:
    return db.scalar(select(Company))


# ------------------------------------------------------------------ schemas

class PartyIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    email: str = ""
    phone: str = ""
    address: str = ""
    terms_days: int = 30
    credit_limit: Decimal = ZERO
    default_account_id: int | None = None
    is_1099: bool = False
    is_active: bool = True


class DocLineIn(BaseModel):
    account_id: int
    description: str = ""
    amount: Decimal
    job_id: int | None = None
    cost_code_id: int | None = None


class DocumentIn(BaseModel):
    party_id: int
    doc_type: str = "Invoice"
    doc_no: str = ""
    doc_date: date
    due_date: date | None = None
    description: str = ""
    lines: list[DocLineIn]


class ApplicationIn(BaseModel):
    document_id: int
    amount: Decimal


class PaymentIn(BaseModel):
    party_id: int
    bank_account_id: int
    pay_date: date
    method: str = "Check"
    reference: str = ""
    description: str = ""
    applications: list[ApplicationIn]


# ------------------------------------------------------------------ output helpers

def party_out(p: Party) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "email": p.email, "phone": p.phone,
            "address": p.address, "terms_days": p.terms_days, "credit_limit": money(p.credit_limit),
            "default_account_id": p.default_account_id, "is_1099": p.is_1099,
            "is_active": p.is_active}


def doc_out(d: SLDocument, full: bool = False) -> dict:
    out = {"id": d.id, "party_id": d.party_id, "party": d.party.name, "party_code": d.party.code,
           "doc_type": d.doc_type, "doc_no": d.doc_no, "doc_date": d.doc_date,
           "due_date": d.due_date, "description": d.description, "status": d.status,
           "total": money(d.total), "balance": money(d.balance), "gl_batch_id": d.gl_batch_id}
    if full:
        out["lines"] = [{"id": l.id, "line_no": l.line_no, "account_id": l.account_id,
                         "account": l.account.full_number,
                         "account_description": l.account.description,
                         "description": l.description, "amount": money(l.amount),
                         "job_id": l.job_id, "cost_code_id": l.cost_code_id} for l in d.lines]
    return out


def pay_out(p: SLPayment, db: Session, full: bool = False) -> dict:
    bank = db.get(BankAccount, p.bank_account_id)
    out = {"id": p.id, "party_id": p.party_id, "party": p.party.name, "party_code": p.party.code,
           "bank_account_id": p.bank_account_id, "bank": bank.code, "pay_date": p.pay_date,
           "method": p.method, "reference": p.reference, "description": p.description,
           "amount": money(p.amount), "status": p.status, "gl_batch_id": p.gl_batch_id}
    if full:
        out["applications"] = [{"id": a.id, "document_id": a.document_id,
                                "doc_no": a.document.doc_no, "doc_type": a.document.doc_type,
                                "doc_date": a.document.doc_date,
                                "doc_total": money(a.document.total),
                                "doc_balance": money(a.document.balance),
                                "amount": money(a.amount)} for a in p.applications]
    return out


def get_party(db: Session, code: str, party_id: int) -> Party:
    p = db.get(Party, party_id)
    if not p or p.ledger != code:
        raise HTTPException(404, "Not found.")
    return p


# ------------------------------------------------------------------ vendors / customers

@router.get("/parties")
def list_parties(ledger: str, db: Session = Depends(get_db),
                 _=Depends(need(("party", "view"), ("doc", "add"), ("doc", "edit"),
                                ("pay", "add"), ("pay", "edit"), ("rep", "view"),
                                also=(("JC_JOBS", "view"),)))):
    code = LEDGERS[ledger]["code"]
    return [party_out(p) for p in db.scalars(
        select(Party).where(Party.ledger == code).order_by(Party.code))]


@router.post("/parties", status_code=201)
def create_party(ledger: str, body: PartyIn, db: Session = Depends(get_db),
                 user: User = Depends(need(("party", "add")))):
    code = LEDGERS[ledger]["code"]
    if db.scalar(select(Party).where(Party.ledger == code,
                                     func.lower(Party.code) == body.code.strip().lower())):
        raise HTTPException(409, f"{LEDGERS[ledger]['party_word']} code {body.code} exists.")
    p = Party(ledger=code, **{**body.model_dump(), "code": body.code.strip().upper()})
    db.add(p)
    db.flush()
    audit(db, user, f"{code}_PARTY_CREATED", "party", p.id, f"{p.code} {p.name}")
    db.commit()
    return party_out(p)


@router.put("/parties/{party_id}")
def update_party(ledger: str, party_id: int, body: PartyIn, db: Session = Depends(get_db),
                 user: User = Depends(need(("party", "edit")))):
    p = get_party(db, LEDGERS[ledger]["code"], party_id)
    for k, v in body.model_dump().items():
        if k != "code":
            setattr(p, k, v)
    audit(db, user, f"{p.ledger}_PARTY_UPDATED", "party", p.id, p.code)
    db.commit()
    return party_out(p)


@router.get("/parties/{party_id}/activity")
def party_activity(ledger: str, party_id: int, db: Session = Depends(get_db),
                   _=Depends(need(("rep", "view"), ("party", "view")))):
    """Statement: posted documents and payments with a running balance owed."""
    p = get_party(db, LEDGERS[ledger]["code"], party_id)
    rows = []
    for d in db.scalars(select(SLDocument).where(SLDocument.party_id == p.id,
                                                 SLDocument.status == "Posted")):
        sign = 1 if d.doc_type == "Invoice" else -1
        rows.append({"date": d.doc_date, "type": d.doc_type, "number": d.doc_no,
                     "description": d.description, "amount": sign * abs(d.total),
                     "open_balance": money(d.balance), "due_date": d.due_date})
    for pay in db.scalars(select(SLPayment).where(SLPayment.party_id == p.id,
                                                  SLPayment.status == "Posted")):
        rows.append({"date": pay.pay_date, "type": LEDGERS[ledger]["pay_word"],
                     "number": pay.reference, "description": pay.description,
                     "amount": -pay.amount, "open_balance": None, "due_date": None})
    rows.sort(key=lambda r: (r["date"], r["type"] not in ("Invoice", "Credit")))
    running = ZERO
    for r in rows:
        running += r["amount"]
        r["amount"], r["balance"] = money(r["amount"]), money(running)
    return {"party": party_out(p), "rows": rows, "balance": money(running)}


# ------------------------------------------------------------------ invoices & credit notes

def build_doc_lines(db: Session, code: str, lines: list[DocLineIn]) -> list[SLDocumentLine]:
    out = []
    for i, l in enumerate(lines, 1):
        amt = l.amount.quantize(CENT)
        if amt <= 0:
            raise HTTPException(400, f"Line {i}: amount must be more than zero.")
        acct = db.get(Account, l.account_id)
        if not acct or not acct.is_active or not acct.allow_posting:
            raise HTTPException(400, f"Line {i}: choose an active account that allows posting.")
        if l.job_id:
            job = db.get(Job, l.job_id)
            if not job or job.status != "Open":
                raise HTTPException(400, f"Line {i}: the job must exist and be open.")
            if code == "AP" and not l.cost_code_id:
                raise HTTPException(400, f"Line {i}: a job cost line needs a cost code.")
            if l.cost_code_id and not db.get(CostCode, l.cost_code_id):
                raise HTTPException(400, f"Line {i}: unknown cost code.")
        out.append(SLDocumentLine(line_no=i, account_id=acct.id, account=acct,
                                  description=l.description[:100], amount=amt,
                                  job_id=l.job_id or None,
                                  cost_code_id=(l.cost_code_id or None) if l.job_id else None))
    if not out:
        raise HTTPException(400, "Add at least one line.")
    return out


def next_ar_number(db: Session) -> str:
    n = db.scalar(select(func.count()).select_from(SLDocument).where(SLDocument.ledger == "AR"))
    return f"INV-{1001 + n:05d}"


def _doc_query():
    return select(SLDocument).options(selectinload(SLDocument.party),
                                      selectinload(SLDocument.lines)
                                      .selectinload(SLDocumentLine.account))


def get_doc(db: Session, code: str, doc_id: int) -> SLDocument:
    d = db.scalar(_doc_query().where(SLDocument.id == doc_id))
    if not d or d.ledger != code:
        raise HTTPException(404, "Document not found.")
    return d


@router.get("/documents")
def list_documents(ledger: str, status: str | None = None, party_id: int | None = None,
                   open_only: bool = False, db: Session = Depends(get_db),
                   _=Depends(need(("doc", "view"), ("pay", "add"), ("pay", "edit")))):
    q = _doc_query().where(SLDocument.ledger == LEDGERS[ledger]["code"])
    if status:
        q = q.where(SLDocument.status == status)
    if party_id:
        q = q.where(SLDocument.party_id == party_id)
    if open_only:
        q = q.where(SLDocument.status == "Posted", SLDocument.balance != 0)
    return [doc_out(d) for d in db.scalars(q.order_by(SLDocument.doc_date.desc(),
                                                       SLDocument.id.desc()))]


@router.get("/documents/{doc_id}")
def get_document(ledger: str, doc_id: int, db: Session = Depends(get_db),
                 _=Depends(need(("doc", "view")))):
    return doc_out(get_doc(db, LEDGERS[ledger]["code"], doc_id), full=True)


def _apply_doc_fields(db: Session, code: str, d: SLDocument, body: DocumentIn) -> None:
    party = get_party(db, code, body.party_id)
    if body.doc_type not in ("Invoice", "Credit"):
        raise HTTPException(400, "Type must be Invoice or Credit.")
    doc_no = body.doc_no.strip()
    if not doc_no:
        if code == "AP":
            raise HTTPException(400, "Enter the vendor's invoice number.")
        doc_no = d.doc_no or next_ar_number(db)
    dup = db.scalar(select(SLDocument).where(SLDocument.ledger == code,
                                             SLDocument.party_id == party.id,
                                             SLDocument.doc_no == doc_no,
                                             SLDocument.id != (d.id or 0)))
    if dup:
        raise HTTPException(409, f"Document {doc_no} already exists for {party.name}.")
    d.party_id, d.party, d.doc_type, d.doc_no = party.id, party, body.doc_type, doc_no
    d.doc_date, d.description = body.doc_date, body.description[:100]
    d.due_date = body.due_date or body.doc_date + timedelta(days=party.terms_days)
    d.lines.clear()
    db.flush()
    d.lines.extend(build_doc_lines(db, code, body.lines))
    d.total = sum((l.amount for l in d.lines), ZERO)


@router.post("/documents", status_code=201)
def create_document(ledger: str, body: DocumentIn, db: Session = Depends(get_db),
                    user: User = Depends(need(("doc", "add")))):
    code = LEDGERS[ledger]["code"]
    d = SLDocument(ledger=code, created_by=user.id, doc_no="", lines=[])
    _apply_doc_fields(db, code, d, body)
    db.add(d)
    db.flush()
    audit(db, user, f"{code}_DOC_CREATED", "sl_document", d.id, f"{d.doc_type} {d.doc_no}")
    db.commit()
    return doc_out(get_doc(db, code, d.id), full=True)


@router.put("/documents/{doc_id}")
def update_document(ledger: str, doc_id: int, body: DocumentIn, db: Session = Depends(get_db),
                    user: User = Depends(need(("doc", "edit")))):
    code = LEDGERS[ledger]["code"]
    d = get_doc(db, code, doc_id)
    if d.status != "Draft":
        raise HTTPException(409, "Posted documents can't be changed. Enter a credit note instead.")
    _apply_doc_fields(db, code, d, body)
    db.commit()
    db.expire_all()
    return doc_out(get_doc(db, code, d.id), full=True)


@router.delete("/documents/{doc_id}")
def delete_document(ledger: str, doc_id: int, db: Session = Depends(get_db),
                    user: User = Depends(need(("doc", "delete")))):
    code = LEDGERS[ledger]["code"]
    d = get_doc(db, code, doc_id)
    if d.status != "Draft":
        raise HTTPException(409, "Posted documents can't be deleted.")
    audit(db, user, f"{code}_DOC_DELETED", "sl_document", d.id, d.doc_no)
    db.delete(d)
    db.commit()
    return {"message": "Deleted."}


@router.post("/documents/{doc_id}/post")
def post_document(ledger: str, doc_id: int, db: Session = Depends(get_db),
                  user: User = Depends(need(("doc", "post")))):
    code = LEDGERS[ledger]["code"]
    d = db.scalar(_doc_query().where(SLDocument.id == doc_id).with_for_update(of=SLDocument))
    if not d or d.ledger != code:
        raise HTTPException(404, "Document not found.")
    if d.status != "Draft":
        raise HTTPException(409, "This document is already posted.")
    co = company(db)
    control = co.ap_control_account_id if code == "AP" else co.ar_control_account_id
    is_invoice = d.doc_type == "Invoice"
    lines_debit = (code == "AP") == is_invoice
    party_word = d.party.name[:40]
    gl = []
    for l in d.lines:
        desc = (l.description or d.description or party_word)[:100]
        gl.append((l.account_id, desc, l.amount, ZERO) if lines_debit
                  else (l.account_id, desc, ZERO, l.amount))
    gl.append((control, party_word, ZERO, d.total) if lines_debit
              else (control, party_word, d.total, ZERO))
    source = f"{code}-{'IN' if is_invoice else 'CR'}"
    batch = post_journal(db, user, source, f"{code} {d.doc_type} {d.doc_no} - {d.party.name}",
                         d.doc_date, d.doc_no, gl)
    sign = Decimal(1 if is_invoice else -1)
    for l in d.lines:
        if l.job_id:
            db.add(JobTransaction(job_id=l.job_id, cost_code_id=l.cost_code_id, txn_date=d.doc_date,
                                  kind="Cost" if code == "AP" else "Billing", source=source,
                                  reference=f"{d.party.code} {d.doc_no}",
                                  description=l.description or d.description,
                                  amount=sign * l.amount, gl_batch_id=batch.id))
    d.status, d.posted_at, d.gl_batch_id = "Posted", utcnow(), batch.id
    d.balance = sign * d.total
    audit(db, user, f"{code}_DOC_POSTED", "sl_document", d.id,
          f"{d.doc_type} {d.doc_no}; GL batch {batch.id}")
    db.commit()
    return doc_out(get_doc(db, code, d.id), full=True)


# ------------------------------------------------------------------ payments / receipts

def _pay_query():
    return select(SLPayment).options(selectinload(SLPayment.party),
                                     selectinload(SLPayment.applications)
                                     .selectinload(SLApplication.document))


def get_pay(db: Session, code: str, pay_id: int) -> SLPayment:
    p = db.scalar(_pay_query().where(SLPayment.id == pay_id))
    if not p or p.ledger != code:
        raise HTTPException(404, "Not found.")
    return p


def _apply_pay_fields(db: Session, code: str, p: SLPayment, body: PaymentIn) -> None:
    party = get_party(db, code, body.party_id)
    bank = db.get(BankAccount, body.bank_account_id)
    if not bank or not bank.is_active:
        raise HTTPException(400, "Choose an active bank account.")
    p.party_id, p.party, p.bank_account_id = party.id, party, bank.id
    p.pay_date, p.method = body.pay_date, body.method
    p.reference, p.description = body.reference.strip()[:30], body.description[:100]
    p.applications.clear()
    db.flush()
    seen = set()
    for a in body.applications:
        amt = a.amount.quantize(CENT)
        if amt == 0:
            continue
        if a.document_id in seen:
            raise HTTPException(400, "A document is listed twice.")
        seen.add(a.document_id)
        doc = db.get(SLDocument, a.document_id)
        if not doc or doc.ledger != code or doc.party_id != party.id or doc.status != "Posted":
            raise HTTPException(400, "You can only apply to posted documents of this "
                                     f"{LEDGERS[code.lower()]['party_word'].lower()}.")
        p.applications.append(SLApplication(document_id=doc.id, document=doc, amount=amt))
    p.amount = sum((x.amount for x in p.applications), ZERO)


@router.get("/payments")
def list_payments(ledger: str, status: str | None = None, db: Session = Depends(get_db),
                  _=Depends(need(("pay", "view")))):
    q = _pay_query().where(SLPayment.ledger == LEDGERS[ledger]["code"])
    if status:
        q = q.where(SLPayment.status == status)
    return [pay_out(p, db) for p in db.scalars(q.order_by(SLPayment.pay_date.desc(),
                                                           SLPayment.id.desc()))]


@router.get("/payments/{pay_id}")
def get_payment(ledger: str, pay_id: int, db: Session = Depends(get_db),
                _=Depends(need(("pay", "view")))):
    return pay_out(get_pay(db, LEDGERS[ledger]["code"], pay_id), db, full=True)


@router.post("/payments", status_code=201)
def create_payment(ledger: str, body: PaymentIn, db: Session = Depends(get_db),
                   user: User = Depends(need(("pay", "add")))):
    code = LEDGERS[ledger]["code"]
    p = SLPayment(ledger=code, created_by=user.id, applications=[])
    _apply_pay_fields(db, code, p, body)
    db.add(p)
    db.flush()
    audit(db, user, f"{code}_PAYMENT_CREATED", "sl_payment", p.id, f"{p.party.code} {p.amount}")
    db.commit()
    return pay_out(get_pay(db, code, p.id), db, full=True)


@router.put("/payments/{pay_id}")
def update_payment(ledger: str, pay_id: int, body: PaymentIn, db: Session = Depends(get_db),
                   user: User = Depends(need(("pay", "edit")))):
    code = LEDGERS[ledger]["code"]
    p = get_pay(db, code, pay_id)
    if p.status != "Draft":
        raise HTTPException(409, "Posted payments can't be changed.")
    _apply_pay_fields(db, code, p, body)
    db.commit()
    db.expire_all()
    return pay_out(get_pay(db, code, p.id), db, full=True)


@router.delete("/payments/{pay_id}")
def delete_payment(ledger: str, pay_id: int, db: Session = Depends(get_db),
                   user: User = Depends(need(("pay", "delete")))):
    code = LEDGERS[ledger]["code"]
    p = get_pay(db, code, pay_id)
    if p.status != "Draft":
        raise HTTPException(409, "Posted payments can't be deleted.")
    db.delete(p)
    audit(db, user, f"{code}_PAYMENT_DELETED", "sl_payment", pay_id)
    db.commit()
    return {"message": "Deleted."}


@router.post("/payments/{pay_id}/post")
def post_payment(ledger: str, pay_id: int, db: Session = Depends(get_db),
                 user: User = Depends(need(("pay", "post")))):
    code = LEDGERS[ledger]["code"]
    p = db.scalar(_pay_query().where(SLPayment.id == pay_id).with_for_update(of=SLPayment))
    if not p or p.ledger != code:
        raise HTTPException(404, "Not found.")
    if p.status != "Draft":
        raise HTTPException(409, "Already posted.")
    if not p.applications or p.amount <= 0:
        raise HTTPException(422, {"message": "Apply the payment to at least one document; "
                                             "the total must be more than zero.", "errors": []})
    errors = []
    for a in p.applications:
        doc = db.scalar(select(SLDocument).where(SLDocument.id == a.document_id).with_for_update())
        if (doc.balance > 0 and not (0 < a.amount <= doc.balance)) or \
           (doc.balance < 0 and not (doc.balance <= a.amount < 0)) or doc.balance == 0:
            errors.append(f"{doc.doc_type} {doc.doc_no}: open balance is {doc.balance:,.2f}; "
                          f"can't apply {a.amount:,.2f}.")
    if errors:
        raise HTTPException(422, {"message": "Some applications are more than what's owed.",
                                  "errors": errors})
    bank = db.get(BankAccount, p.bank_account_id)
    if code == "AP" and p.method == "Check" and not p.reference:
        p.reference = str(bank.next_check_no)
        bank.next_check_no += 1
    co = company(db)
    control = co.ap_control_account_id if code == "AP" else co.ar_control_account_id
    word = LEDGERS[ledger]["pay_word"]
    name = p.party.name[:40]
    gl = ([(control, name, p.amount, ZERO), (bank.gl_account_id, name, ZERO, p.amount)]
          if code == "AP" else
          [(bank.gl_account_id, name, p.amount, ZERO), (control, name, ZERO, p.amount)])
    batch = post_journal(db, user, f"{code}-{'PY' if code == 'AP' else 'RC'}",
                         f"{code} {word} {p.reference} - {p.party.name}", p.pay_date,
                         p.reference, gl)
    for a in p.applications:
        a.document.balance -= a.amount
    db.add(BankTransaction(bank_account_id=bank.id, txn_date=p.pay_date,
                           kind=p.method if code == "AP" else "Deposit",
                           reference=p.reference, payee=p.party.name[:100],
                           description=p.description or f"{word} {p.party.code}",
                           amount=-p.amount if code == "AP" else p.amount,
                           source=batch.source_code, gl_batch_id=batch.id))
    p.status, p.posted_at, p.gl_batch_id = "Posted", utcnow(), batch.id
    audit(db, user, f"{code}_PAYMENT_POSTED", "sl_payment", p.id,
          f"{p.reference} {p.amount}; GL batch {batch.id}")
    db.commit()
    return pay_out(get_pay(db, code, p.id), db, full=True)


# ------------------------------------------------------------------ aging

BUCKETS = ["Current", "1-30", "31-60", "61-90", "Over 90"]


@router.get("/aging")
def aging(ledger: str, as_of: date, db: Session = Depends(get_db),
          _=Depends(need(("rep", "view")))):
    """Open balances as of a date, by days past due."""
    code = LEDGERS[ledger]["code"]
    applied = defaultdict(lambda: ZERO)
    for doc_id, amt in db.execute(
            select(SLApplication.document_id, func.sum(SLApplication.amount))
            .join(SLPayment).where(SLPayment.status == "Posted", SLPayment.ledger == code,
                                   SLPayment.pay_date <= as_of)
            .group_by(SLApplication.document_id)):
        applied[doc_id] = amt
    parties: dict[int, dict] = {}
    totals = {b: ZERO for b in BUCKETS}
    for d in db.scalars(select(SLDocument).options(selectinload(SLDocument.party)).where(
            SLDocument.ledger == code, SLDocument.status == "Posted",
            SLDocument.doc_date <= as_of)):
        sign = 1 if d.doc_type == "Invoice" else -1
        open_amt = sign * d.total - applied[d.id]
        if open_amt == 0:
            continue
        days = (as_of - d.due_date).days
        bucket = ("Current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60
                  else "61-90" if days <= 90 else "Over 90")
        row = parties.setdefault(d.party_id, {"party_id": d.party_id, "code": d.party.code,
                                              "name": d.party.name, "documents": [],
                                              **{b: ZERO for b in BUCKETS}})
        row[bucket] += open_amt
        totals[bucket] += open_amt
        row["documents"].append({"id": d.id, "doc_type": d.doc_type, "doc_no": d.doc_no,
                                 "doc_date": d.doc_date, "due_date": d.due_date,
                                 "days_past_due": max(days, 0), "bucket": bucket,
                                 "open": money(open_amt)})
    out = []
    for r in sorted(parties.values(), key=lambda r: r["code"]):
        r["total"] = money(sum((r[b] for b in BUCKETS), ZERO))
        for b in BUCKETS:
            r[b] = money(r[b])
        out.append(r)
    return {"as_of": as_of, "buckets": BUCKETS, "rows": out,
            "totals": {**{b: money(v) for b, v in totals.items()},
                       "total": money(sum(totals.values(), ZERO))}}
