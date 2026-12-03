"""Passwords, tokens, rights checks and audit logging."""
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, Permission, User, group_permission, user_group

SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-change-me-in-production-0000")
TOKEN_HOURS = int(os.getenv("TOKEN_HOURS", "8"))
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
RESET_TOKEN_MINUTES = 30

_hasher = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_problem(password: str) -> str | None:
    """Return a message if the password breaks the policy, else None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None


def new_reset_token() -> tuple[str, str]:
    """Return (token sent to the user, hash stored in the database)."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user: User) -> str:
    payload = {
        "sub": str(user.id),
        "ver": user.token_version,
        "exp": utcnow() + timedelta(hours=TOKEN_HOURS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in again.")
    if cred is None:
        raise unauthorized
    try:
        payload = jwt.decode(cred.credentials, SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise unauthorized
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active or user.token_version != payload.get("ver"):
        raise unauthorized
    return user


def user_rights(db: Session, user_id: int) -> set[tuple[str, str]]:
    """Grant-only: the union of every right granted to any of the user's groups."""
    rows = db.execute(
        select(Permission.screen_code, Permission.operation)
        .join(group_permission, group_permission.c.permission_id == Permission.id)
        .join(user_group, user_group.c.group_id == group_permission.c.group_id)
        .where(user_group.c.user_id == user_id)
        .distinct()
    ).all()
    return {(r[0], r[1]) for r in rows}


def require(screen: str, operation: str):
    """Dependency: allow the request only if the user holds screen/operation."""
    def checker(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if (screen, operation) not in user_rights(db, user.id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"You don't have the '{operation}' right on {screen}.",
            )
        return user
    return checker


def audit(db: Session, user: User | None, action: str, entity: str = "",
          entity_id: object = "", detail: str = "", username: str | None = None) -> None:
    db.add(AuditLog(
        user_id=user.id if user else None,
        username=username if username is not None else (user.username if user else ""),
        action=action, entity=entity, entity_id=str(entity_id), detail=detail,
    ))


def require_any(*rights: tuple[str, str]):
    """Dependency: allow the request if the user holds at least one of the rights."""
    def checker(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if not user_rights(db, user.id) & set(rights):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have rights to this screen.")
        return user
    return checker
