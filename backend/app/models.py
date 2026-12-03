"""Database models.

Security: users, groups, screens, permissions (grant-only), reset tokens, audit log.
General Ledger: fiscal periods, departments, accounts, batches -> entries -> lines,
posted transactions (immutable) and period balances.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey,
    Integer, Numeric, Sequence, String, Table, Text, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(19, 4)
ZERO = Decimal("0")

ACCOUNT_TYPES = ("Asset", "Liability", "Equity", "Revenue", "Expense")
INCOME_STATEMENT_TYPES = ("Revenue", "Expense")
BATCH_STATUSES = ("Open", "Ready", "Posted", "Deleted")

posting_seq = Sequence("gl_posting_seq", metadata=Base.metadata)

# ---------------------------------------------------------------- security

user_group = Table(
    "user_group", Base.metadata,
    Column("user_id", ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True),
    Column("group_id", ForeignKey("user_grp.id", ondelete="CASCADE"), primary_key=True),
)

group_permission = Table(
    "group_permission", Base.metadata,
    Column("group_id", ForeignKey("user_grp.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", ForeignKey("permission.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    email: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Bumped on password change/reset so every existing session stops working.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    groups: Mapped[list["Group"]] = relationship(secondary=user_group, back_populates="users")


class Group(Base):
    __tablename__ = "user_grp"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")

    users: Mapped[list[User]] = relationship(secondary=user_group, back_populates="groups")
    permissions: Mapped[list["Permission"]] = relationship(secondary=group_permission)


class Screen(Base):
    __tablename__ = "screen"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    module: Mapped[str] = mapped_column(String(20))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    permissions: Mapped[list["Permission"]] = relationship(
        back_populates="screen", order_by="Permission.id"
    )


class Permission(Base):
    """One grantable right: an operation on a screen (e.g. GL_BATCHES / post)."""
    __tablename__ = "permission"
    __table_args__ = (UniqueConstraint("screen_code", "operation"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    screen_code: Mapped[str] = mapped_column(ForeignKey("screen.code", ondelete="CASCADE"))
    operation: Mapped[str] = mapped_column(String(20))

    screen: Mapped[Screen] = relationship(back_populates="permissions")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_token"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DevOutbox(Base):
    """Emails captured instead of sent when no SMTP server is configured."""
    __tablename__ = "dev_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    to_address: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="SET NULL"))
    username: Mapped[str] = mapped_column(String(50), default="")
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[str] = mapped_column(String(50), default="")
    detail: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- company & GL setup

class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    functional_currency: Mapped[str] = mapped_column(String(3), default="USD")
    retained_earnings_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    # Control and default accounts used when the subledgers post to the GL.
    ap_control_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    ar_control_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    job_cost_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    contract_revenue_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    accrued_payroll_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))


class FiscalPeriod(Base):
    __tablename__ = "fiscal_period"
    __table_args__ = (UniqueConstraint("fiscal_year", "period_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)


class Department(Base):
    __tablename__ = "department"
    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))


class Account(Base):
    """Segmented account: account number + optional department, e.g. 6000-200."""
    __tablename__ = "gl_account"
    __table_args__ = (
        UniqueConstraint("account_no", "dept_code", postgresql_nulls_not_distinct=True),
        CheckConstraint(f"account_type IN {ACCOUNT_TYPES}", name="ck_account_type"),
        CheckConstraint("normal_balance IN ('D','C')", name="ck_normal_balance"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_no: Mapped[str] = mapped_column(String(10))
    dept_code: Mapped[str | None] = mapped_column(ForeignKey("department.code"))
    description: Mapped[str] = mapped_column(String(100))
    account_type: Mapped[str] = mapped_column(String(20))
    normal_balance: Mapped[str] = mapped_column(String(1))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_posting: Mapped[bool] = mapped_column(Boolean, default=True)

    @property
    def full_number(self) -> str:
        return f"{self.account_no}-{self.dept_code}" if self.dept_code else self.account_no


# ---------------------------------------------------------------- GL transactions

_one_sided = (
    "debit >= 0 AND credit >= 0 AND NOT (debit > 0 AND credit > 0)"
)


class GLBatch(Base):
    __tablename__ = "gl_batch"
    __table_args__ = (CheckConstraint(f"status IN {BATCH_STATUSES}", name="ck_batch_status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(String(100))
    source_code: Mapped[str] = mapped_column(String(10), default="GL-JE")
    status: Mapped[str] = mapped_column(String(10), default="Open")
    posting_seq: Mapped[int | None] = mapped_column(Integer, unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    posted_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    entries: Mapped[list["GLEntry"]] = relationship(
        back_populates="batch", order_by="GLEntry.entry_no", cascade="all, delete-orphan"
    )
    creator: Mapped[User] = relationship(foreign_keys=[created_by])
    poster: Mapped[User | None] = relationship(foreign_keys=[posted_by])


class GLEntry(Base):
    __tablename__ = "gl_entry"
    __table_args__ = (UniqueConstraint("batch_id", "entry_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("gl_batch.id", ondelete="CASCADE"))
    entry_no: Mapped[int] = mapped_column(Integer)
    entry_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(100))
    reference: Mapped[str] = mapped_column(String(60), default="")

    batch: Mapped[GLBatch] = relationship(back_populates="entries")
    lines: Mapped[list["GLLine"]] = relationship(
        back_populates="entry", order_by="GLLine.line_no", cascade="all, delete-orphan"
    )


class GLLine(Base):
    __tablename__ = "gl_line"
    __table_args__ = (CheckConstraint(_one_sided, name="ck_line_one_sided"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("gl_entry.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[int] = mapped_column(ForeignKey("gl_account.id"))
    description: Mapped[str] = mapped_column(String(100), default="")
    debit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    credit: Mapped[Decimal] = mapped_column(Money, default=ZERO)

    entry: Mapped[GLEntry] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship()


class GLTransaction(Base):
    """Posted detail. Never updated or deleted (enforced by a database trigger)."""
    __tablename__ = "gl_transaction"
    __table_args__ = (CheckConstraint(_one_sided, name="ck_txn_one_sided"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    posting_seq: Mapped[int] = mapped_column(Integer, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("gl_batch.id"))
    entry_id: Mapped[int] = mapped_column(ForeignKey("gl_entry.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("gl_account.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("fiscal_period.id"))
    entry_date: Mapped[date] = mapped_column(Date)
    source_code: Mapped[str] = mapped_column(String(10))
    description: Mapped[str] = mapped_column(String(100))
    reference: Mapped[str] = mapped_column(String(60), default="")
    debit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    credit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GLPeriodBalance(Base):
    __tablename__ = "gl_period_balance"
    account_id: Mapped[int] = mapped_column(ForeignKey("gl_account.id"), primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("fiscal_period.id"), primary_key=True)
    debit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    credit: Mapped[Decimal] = mapped_column(Money, default=ZERO)


# ---------------------------------------------------------------- AP / AR subledgers
# AP and AR share the same shape, so they share tables with a `ledger` column ('AP'/'AR').

class Party(Base):
    """A vendor (AP) or a customer (AR)."""
    __tablename__ = "party"
    __table_args__ = (UniqueConstraint("ledger", "code"),
                      CheckConstraint("ledger IN ('AP','AR')", name="ck_party_ledger"))
    id: Mapped[int] = mapped_column(primary_key=True)
    ledger: Mapped[str] = mapped_column(String(2))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    terms_days: Mapped[int] = mapped_column(Integer, default=30)
    credit_limit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    default_account_id: Mapped[int | None] = mapped_column(ForeignKey("gl_account.id"))
    is_1099: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class SLDocument(Base):
    """AP or AR invoice / credit note. Balance is signed: invoices +, credit notes -."""
    __tablename__ = "sl_document"
    __table_args__ = (UniqueConstraint("ledger", "party_id", "doc_no"),
                      CheckConstraint("doc_type IN ('Invoice','Credit')", name="ck_doc_type"),
                      CheckConstraint("status IN ('Draft','Posted')", name="ck_doc_status"))
    id: Mapped[int] = mapped_column(primary_key=True)
    ledger: Mapped[str] = mapped_column(String(2))
    party_id: Mapped[int] = mapped_column(ForeignKey("party.id"))
    doc_type: Mapped[str] = mapped_column(String(10), default="Invoice")
    doc_no: Mapped[str] = mapped_column(String(30))
    doc_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(10), default="Draft")
    total: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    balance: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    gl_batch_id: Mapped[int | None] = mapped_column(ForeignKey("gl_batch.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    party: Mapped[Party] = relationship()
    lines: Mapped[list["SLDocumentLine"]] = relationship(
        back_populates="document", order_by="SLDocumentLine.line_no", cascade="all, delete-orphan")


class SLDocumentLine(Base):
    __tablename__ = "sl_document_line"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_doc_line_amount"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("sl_document.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[int] = mapped_column(ForeignKey("gl_account.id"))
    description: Mapped[str] = mapped_column(String(100), default="")
    amount: Mapped[Decimal] = mapped_column(Money)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job.id"))
    cost_code_id: Mapped[int | None] = mapped_column(ForeignKey("cost_code.id"))

    document: Mapped[SLDocument] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship()


class SLPayment(Base):
    """AP payment (check/ACH) or AR receipt, applied to documents."""
    __tablename__ = "sl_payment"
    __table_args__ = (CheckConstraint("status IN ('Draft','Posted')", name="ck_pay_status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ledger: Mapped[str] = mapped_column(String(2))
    party_id: Mapped[int] = mapped_column(ForeignKey("party.id"))
    bank_account_id: Mapped[int] = mapped_column(ForeignKey("bank_account.id"))
    pay_date: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(10), default="Check")
    reference: Mapped[str] = mapped_column(String(30), default="")
    description: Mapped[str] = mapped_column(String(100), default="")
    amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="Draft")
    gl_batch_id: Mapped[int | None] = mapped_column(ForeignKey("gl_batch.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    party: Mapped[Party] = relationship()
    applications: Mapped[list["SLApplication"]] = relationship(
        back_populates="payment", cascade="all, delete-orphan")


class SLApplication(Base):
    __tablename__ = "sl_application"
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("sl_payment.id", ondelete="CASCADE"))
    document_id: Mapped[int] = mapped_column(ForeignKey("sl_document.id"))
    amount: Mapped[Decimal] = mapped_column(Money)

    payment: Mapped[SLPayment] = relationship(back_populates="applications")
    document: Mapped[SLDocument] = relationship()


# ---------------------------------------------------------------- Job Cost

class CostCode(Base):
    __tablename__ = "cost_code"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True)
    name: Mapped[str] = mapped_column(String(60))


class Job(Base):
    __tablename__ = "job"
    __table_args__ = (CheckConstraint("status IN ('Open','Closed')", name="ck_job_status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("party.id"))
    status: Mapped[str] = mapped_column(String(10), default="Open")
    contract_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    billing_type: Mapped[str] = mapped_column(String(20), default="Fixed fee")
    start_date: Mapped[date | None] = mapped_column(Date)

    customer: Mapped[Party | None] = relationship()
    budgets: Mapped[list["JobBudget"]] = relationship(cascade="all, delete-orphan")


class JobBudget(Base):
    __tablename__ = "job_budget"
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), primary_key=True)
    cost_code_id: Mapped[int] = mapped_column(ForeignKey("cost_code.id"), primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)


class JobTransaction(Base):
    """Cost or billing charged to a job, from AP, AR or a direct cost entry."""
    __tablename__ = "job_transaction"
    __table_args__ = (CheckConstraint("kind IN ('Cost','Billing')", name="ck_jt_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id"), index=True)
    cost_code_id: Mapped[int | None] = mapped_column(ForeignKey("cost_code.id"))
    txn_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(60), default="")
    description: Mapped[str] = mapped_column(String(100), default="")
    amount: Mapped[Decimal] = mapped_column(Money)
    gl_batch_id: Mapped[int | None] = mapped_column(ForeignKey("gl_batch.id"))


# ---------------------------------------------------------------- Bank

class BankAccount(Base):
    __tablename__ = "bank_account"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    bank_name: Mapped[str] = mapped_column(String(100), default="")
    account_last4: Mapped[str] = mapped_column(String(4), default="")
    gl_account_id: Mapped[int] = mapped_column(ForeignKey("gl_account.id"))
    next_check_no: Mapped[int] = mapped_column(Integer, default=1001)
    reconciled_balance: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    reconciled_through: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    gl_account: Mapped[Account] = relationship()


class BankReconciliation(Base):
    __tablename__ = "bank_reconciliation"
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_account_id: Mapped[int] = mapped_column(ForeignKey("bank_account.id"))
    statement_date: Mapped[date] = mapped_column(Date)
    statement_balance: Mapped[Decimal] = mapped_column(Money)
    completed_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BankTransaction(Base):
    """Money in (+) or out (-) of a bank account."""
    __tablename__ = "bank_transaction"
    id: Mapped[int] = mapped_column(primary_key=True)
    bank_account_id: Mapped[int] = mapped_column(ForeignKey("bank_account.id"), index=True)
    txn_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str] = mapped_column(String(30), default="")
    payee: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(String(100), default="")
    amount: Mapped[Decimal] = mapped_column(Money)
    source: Mapped[str] = mapped_column(String(10))
    gl_batch_id: Mapped[int | None] = mapped_column(ForeignKey("gl_batch.id"))
    reconciliation_id: Mapped[int | None] = mapped_column(ForeignKey("bank_reconciliation.id"))


# Database-level guarantees, applied after create_all (idempotent).
DB_RULES_SQL = """
CREATE OR REPLACE FUNCTION gl_txn_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Posted GL transactions cannot be changed or deleted; post a reversing entry instead';
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gl_txn_immutable ON gl_transaction;
CREATE TRIGGER trg_gl_txn_immutable BEFORE UPDATE OR DELETE ON gl_transaction
  FOR EACH ROW EXECUTE FUNCTION gl_txn_immutable();

CREATE OR REPLACE FUNCTION gl_txn_balanced() RETURNS trigger AS $$
DECLARE diff numeric;
BEGIN
  SELECT COALESCE(SUM(debit - credit), 0) INTO diff
    FROM gl_transaction WHERE entry_id = NEW.entry_id;
  IF diff <> 0 THEN
    RAISE EXCEPTION 'GL entry % is out of balance by %', NEW.entry_id, diff;
  END IF;
  RETURN NULL;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gl_txn_balanced ON gl_transaction;
CREATE CONSTRAINT TRIGGER trg_gl_txn_balanced AFTER INSERT ON gl_transaction
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION gl_txn_balanced();
"""
