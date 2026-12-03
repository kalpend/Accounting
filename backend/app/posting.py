"""GL batch validation and posting.

Posting is one database transaction: lock the batch, validate every entry, assign the
next posting sequence, write immutable gl_transaction rows, and roll the amounts into
gl_period_balance. The database itself re-checks that each entry balances.
"""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from .models import (
    ZERO, Account, FiscalPeriod, GLBatch, GLEntry, GLLine, GLPeriodBalance, GLTransaction, User,
    posting_seq,
)
from .security import audit, utcnow

CENT = Decimal("0.01")


def period_for(db: Session, d: date) -> FiscalPeriod | None:
    return db.scalar(select(FiscalPeriod).where(FiscalPeriod.start_date <= d,
                                                FiscalPeriod.end_date >= d))


def entry_totals(entry: GLEntry) -> tuple[Decimal, Decimal]:
    return (sum((l.debit for l in entry.lines), ZERO), sum((l.credit for l in entry.lines), ZERO))


def validate_batch(db: Session, batch: GLBatch) -> list[str]:
    errors: list[str] = []
    if not batch.entries:
        errors.append("The batch has no entries.")
    for e in batch.entries:
        tag = f"Entry {e.entry_no}"
        if len(e.lines) < 2:
            errors.append(f"{tag}: needs at least two lines.")
        dr, cr = entry_totals(e)
        if dr != cr:
            errors.append(f"{tag}: out of balance (debits {dr:,.2f}, credits {cr:,.2f}).")
        if dr == 0 and cr == 0:
            errors.append(f"{tag}: has no amounts.")
        p = period_for(db, e.entry_date)
        if p is None:
            errors.append(f"{tag}: date {e.entry_date} is outside every fiscal period.")
        elif p.is_locked:
            errors.append(f"{tag}: period {p.fiscal_year}-{p.period_no:02d} is locked.")
        for l in e.lines:
            acct: Account = l.account
            if l.debit == 0 and l.credit == 0:
                errors.append(f"{tag}, line {l.line_no}: amount is zero.")
            if not acct.is_active or not acct.allow_posting:
                errors.append(f"{tag}, line {l.line_no}: account {acct.full_number} "
                              "is inactive or closed to posting.")
    return errors


def load_batch(db: Session, batch_id: int, lock: bool = False) -> GLBatch:
    q = (select(GLBatch).where(GLBatch.id == batch_id)
         .options(selectinload(GLBatch.entries).selectinload(GLEntry.lines)))
    if lock:
        q = q.with_for_update()
    batch = db.scalar(q)
    if not batch or batch.status == "Deleted":
        raise HTTPException(404, "Batch not found.")
    return batch


def post_batch(db: Session, batch_id: int, user: User, commit: bool = True) -> GLBatch:
    batch = load_batch(db, batch_id, lock=True)
    if batch.status not in ("Open", "Ready"):
        raise HTTPException(409, f"Batch {batch.id} is {batch.status} and can't be posted.")
    errors = validate_batch(db, batch)
    if errors:
        raise HTTPException(422, {"message": "The batch can't be posted.", "errors": errors})

    seq = db.scalar(select(posting_seq.next_value()))
    now = utcnow()
    totals: dict[tuple[int, int], list[Decimal]] = {}
    for e in batch.entries:
        period = period_for(db, e.entry_date)
        for l in e.lines:
            db.add(GLTransaction(
                posting_seq=seq, batch_id=batch.id, entry_id=e.id, account_id=l.account_id,
                period_id=period.id, entry_date=e.entry_date, source_code=batch.source_code,
                description=l.description or e.description, reference=e.reference,
                debit=l.debit, credit=l.credit, posted_at=now,
            ))
            t = totals.setdefault((l.account_id, period.id), [ZERO, ZERO])
            t[0] += l.debit
            t[1] += l.credit
    for (account_id, period_id), (dr, cr) in totals.items():
        stmt = insert(GLPeriodBalance).values(
            account_id=account_id, period_id=period_id, debit=dr, credit=cr)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["account_id", "period_id"],
            set_={"debit": GLPeriodBalance.debit + stmt.excluded.debit,
                  "credit": GLPeriodBalance.credit + stmt.excluded.credit}))
    batch.status, batch.posting_seq = "Posted", seq
    batch.posted_by, batch.posted_at = user.id, now
    audit(db, user, "BATCH_POSTED", "gl_batch", batch.id,
          f"posting sequence {seq}; {len(batch.entries)} entries")
    if commit:
        db.commit()
    return batch


def post_journal(db: Session, user: User, source_code: str, description: str,
                 entry_date: date, reference: str,
                 lines: list[tuple[int, str, Decimal, Decimal]]) -> GLBatch:
    """Create and post a one-entry GL batch for a subledger transaction, without committing.

    lines: (account_id, description, debit, credit). Lines for the same account and
    description are combined; zero lines are dropped. The caller commits.
    """
    merged: dict[tuple[int, str], Decimal] = {}
    for account_id, desc, dr, cr in lines:
        key = (account_id, desc[:100])
        merged[key] = merged.get(key, ZERO) + Decimal(dr) - Decimal(cr)
    b = GLBatch(description=description[:100], source_code=source_code, created_by=user.id)
    b.entries.append(GLEntry(entry_no=1, entry_date=entry_date, description=description[:100],
                             reference=reference[:60], lines=[
        GLLine(line_no=i, account_id=a, description=d,
               debit=net if net > 0 else ZERO, credit=-net if net < 0 else ZERO)
        for i, ((a, d), net) in enumerate(((k, v) for k, v in merged.items() if v != 0), 1)]))
    db.add(b)
    db.flush()
    return post_batch(db, b.id, user, commit=False)
