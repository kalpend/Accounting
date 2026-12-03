import os
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..db import get_db
from ..mailer import send_email
from ..models import DevOutbox, PasswordResetToken, User
from ..security import (
    LOCKOUT_MINUTES, MAX_FAILED_LOGINS, RESET_TOKEN_MINUTES, audit, create_access_token,
    current_user, hash_password, hash_token, new_reset_token, password_problem,
    user_rights, utcnow, verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
APP_URL = os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000"
DEV_MAILBOX = os.getenv("DEV_MAILBOX", "true").lower() == "true"


class LoginIn(BaseModel):
    username: str
    password: str


class ForgotIn(BaseModel):
    username_or_email: str


class ResetIn(BaseModel):
    token: str
    new_password: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


def user_payload(db: Session, user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "groups": [g.name for g in user.groups],
        "rights": sorted(f"{s}:{o}" for s, o in user_rights(db, user.id)),
    }


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    bad = HTTPException(401, "Invalid username or password.")
    user = db.scalar(select(User).where(func.lower(User.username) == body.username.strip().lower()))
    if not user or not user.is_active:
        audit(db, None, "LOGIN_FAILED", "user", detail="unknown or inactive user",
              username=body.username[:50])
        db.commit()
        raise bad
    now = utcnow()
    if user.locked_until and user.locked_until > now:
        raise HTTPException(423, f"Account locked after {MAX_FAILED_LOGINS} failed attempts. "
                                 "Try again later or reset your password.")
    if not verify_password(body.password, user.password_hash):
        user.failed_attempts += 1
        detail = f"attempt {user.failed_attempts}"
        if user.failed_attempts >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_attempts = 0
            detail += "; account locked"
        audit(db, user, "LOGIN_FAILED", "user", user.id, detail)
        db.commit()
        raise bad
    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    audit(db, user, "LOGIN", "user", user.id)
    db.commit()
    return {"token": create_access_token(user), "user": user_payload(db, user)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_payload(db, user)


@router.post("/forgot")
def forgot(body: ForgotIn, db: Session = Depends(get_db)):
    key = body.username_or_email.strip().lower()
    user = db.scalar(select(User).where(
        or_(func.lower(User.username) == key, func.lower(User.email) == key)))
    if user and user.is_active:
        token, token_hash = new_reset_token()
        db.add(PasswordResetToken(user_id=user.id, token_hash=token_hash,
                                  expires_at=utcnow() + timedelta(minutes=RESET_TOKEN_MINUTES)))
        link = f"{APP_URL}/reset-password?token={token}"
        send_email(db, user.email, "Reset your Ledger password",
                   f"Hi {user.full_name},\n\nUse this link within {RESET_TOKEN_MINUTES} minutes "
                   f"to choose a new password:\n\n{link}\n\n"
                   "If you didn't ask for this, you can ignore this email.")
        audit(db, user, "PASSWORD_RESET_REQUESTED", "user", user.id)
        db.commit()
    # Same answer whether or not the user exists, so it can't be used to find accounts.
    return {"message": "If that account exists, a reset link has been sent to its email address."}


@router.post("/reset")
def reset(body: ResetIn, db: Session = Depends(get_db)):
    rec = db.scalar(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == hash_token(body.token)))
    if not rec or rec.used_at or rec.expires_at < utcnow():
        raise HTTPException(400, "This reset link is invalid or has expired. Request a new one.")
    problem = password_problem(body.new_password)
    if problem:
        raise HTTPException(400, problem)
    user = db.get(User, rec.user_id)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1          # signs out every existing session
    user.failed_attempts = 0
    user.locked_until = None
    now = utcnow()
    db.execute(update(PasswordResetToken)
               .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
               .values(used_at=now))
    audit(db, user, "PASSWORD_RESET", "user", user.id)
    db.commit()
    return {"message": "Password changed. You can sign in now."}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    problem = password_problem(body.new_password)
    if problem:
        raise HTTPException(400, problem)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    audit(db, user, "PASSWORD_CHANGED", "user", user.id)
    db.commit()
    return {"token": create_access_token(user), "message": "Password changed."}


@router.get("/dev-mailbox")
def dev_mailbox(db: Session = Depends(get_db)):
    """Training/dev only: shows captured emails. Disable with DEV_MAILBOX=false."""
    if not DEV_MAILBOX:
        raise HTTPException(404, "Not found")
    rows = db.scalars(select(DevOutbox).order_by(DevOutbox.id.desc()).limit(20))
    return [{"id": r.id, "to": r.to_address, "subject": r.subject, "body": r.body,
             "created_at": r.created_at} for r in rows]


@router.get("/config")
def config():
    return {"dev_mailbox": DEV_MAILBOX}
