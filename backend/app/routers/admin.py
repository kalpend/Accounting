from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import AuditLog, Group, Permission, Screen, User
from ..security import audit, hash_password, password_problem, require

router = APIRouter(prefix="/api/admin", tags=["admin"])
PROTECTED_GROUP = "Administrators"


class UserIn(BaseModel):
    username: str | None = None
    full_name: str
    email: EmailStr
    is_active: bool = True
    group_ids: list[int] = []
    password: str | None = None


class GroupIn(BaseModel):
    name: str
    description: str = ""
    permission_ids: list[int] = []


class PasswordIn(BaseModel):
    password: str


def user_out(u: User) -> dict:
    return {
        "id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email,
        "is_active": u.is_active, "locked_until": u.locked_until,
        "last_login_at": u.last_login_at, "group_ids": [g.id for g in u.groups],
    }


def group_out(g: Group) -> dict:
    return {"id": g.id, "name": g.name, "description": g.description,
            "permission_ids": [p.id for p in g.permissions], "member_count": len(g.users),
            "protected": g.name == PROTECTED_GROUP}


# ------------------------------------------------------------------ screens catalog

@router.get("/screens")
def screens(db: Session = Depends(get_db), _=Depends(require("ADMIN_GROUPS", "view"))):
    rows = db.scalars(select(Screen).options(selectinload(Screen.permissions))
                      .order_by(Screen.sort_order))
    return [{"code": s.code, "name": s.name, "module": s.module,
             "operations": [{"id": p.id, "operation": p.operation} for p in s.permissions]}
            for s in rows]


# ------------------------------------------------------------------ users

@router.get("/users")
def list_users(db: Session = Depends(get_db), _=Depends(require("ADMIN_USERS", "view"))):
    rows = db.scalars(select(User).options(selectinload(User.groups)).order_by(User.username))
    return [user_out(u) for u in rows]


def _groups(db: Session, ids: list[int]) -> list[Group]:
    groups = list(db.scalars(select(Group).where(Group.id.in_(ids)))) if ids else []
    if len(groups) != len(set(ids)):
        raise HTTPException(400, "Unknown group.")
    return groups


@router.post("/users", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db),
                actor: User = Depends(require("ADMIN_USERS", "add"))):
    username = (body.username or "").strip()
    if not username:
        raise HTTPException(400, "Username is required.")
    if db.scalar(select(User).where(func.lower(User.username) == username.lower())):
        raise HTTPException(409, "That username is taken.")
    problem = password_problem(body.password or "")
    if problem:
        raise HTTPException(400, problem)
    u = User(username=username, full_name=body.full_name, email=body.email,
             is_active=body.is_active, password_hash=hash_password(body.password),
             groups=_groups(db, body.group_ids))
    db.add(u)
    db.flush()
    audit(db, actor, "USER_CREATED", "user", u.id, f"{u.username}; groups: "
          + ", ".join(g.name for g in u.groups))
    db.commit()
    return user_out(u)


@router.put("/users/{user_id}")
def update_user(user_id: int, body: UserIn, db: Session = Depends(get_db),
                actor: User = Depends(require("ADMIN_USERS", "edit"))):
    u = db.get(User, user_id) or _404("User")
    before = sorted(g.name for g in u.groups)
    u.full_name, u.email, u.is_active = body.full_name, body.email, body.is_active
    u.groups = _groups(db, body.group_ids)
    after = sorted(g.name for g in u.groups)
    if u.id == actor.id and not body.is_active:
        raise HTTPException(400, "You can't deactivate your own account.")
    detail = f"active={u.is_active}"
    if before != after:
        detail += f"; groups {before} -> {after}"
    audit(db, actor, "USER_UPDATED", "user", u.id, detail)
    db.commit()
    return user_out(u)


@router.post("/users/{user_id}/unlock")
def unlock_user(user_id: int, db: Session = Depends(get_db),
                actor: User = Depends(require("ADMIN_USERS", "edit"))):
    u = db.get(User, user_id) or _404("User")
    u.locked_until, u.failed_attempts = None, 0
    audit(db, actor, "USER_UNLOCKED", "user", u.id)
    db.commit()
    return user_out(u)


@router.post("/users/{user_id}/set-password")
def set_password(user_id: int, body: PasswordIn, db: Session = Depends(get_db),
                 actor: User = Depends(require("ADMIN_USERS", "edit"))):
    u = db.get(User, user_id) or _404("User")
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(400, problem)
    u.password_hash = hash_password(body.password)
    u.token_version += 1
    u.locked_until, u.failed_attempts = None, 0
    audit(db, actor, "PASSWORD_SET_BY_ADMIN", "user", u.id)
    db.commit()
    return {"message": "Password updated; the user's open sessions were signed out."}


# ------------------------------------------------------------------ groups

@router.get("/groups")
def list_groups(db: Session = Depends(get_db), _=Depends(require("ADMIN_GROUPS", "view"))):
    rows = db.scalars(select(Group).options(selectinload(Group.permissions),
                                            selectinload(Group.users)).order_by(Group.name))
    return [group_out(g) for g in rows]


def _perms(db: Session, ids: list[int]) -> list[Permission]:
    perms = list(db.scalars(select(Permission).where(Permission.id.in_(ids)))) if ids else []
    if len(perms) != len(set(ids)):
        raise HTTPException(400, "Unknown permission.")
    return perms


@router.post("/groups", status_code=201)
def create_group(body: GroupIn, db: Session = Depends(get_db),
                 actor: User = Depends(require("ADMIN_GROUPS", "add"))):
    if db.scalar(select(Group).where(func.lower(Group.name) == body.name.strip().lower())):
        raise HTTPException(409, "A group with that name exists.")
    g = Group(name=body.name.strip(), description=body.description,
              permissions=_perms(db, body.permission_ids))
    db.add(g)
    db.flush()
    audit(db, actor, "GROUP_CREATED", "group", g.id, f"{g.name}; {len(g.permissions)} rights")
    db.commit()
    return group_out(g)


@router.put("/groups/{group_id}")
def update_group(group_id: int, body: GroupIn, db: Session = Depends(get_db),
                 actor: User = Depends(require("ADMIN_GROUPS", "edit"))):
    g = db.get(Group, group_id) or _404("Group")
    if g.name == PROTECTED_GROUP:
        raise HTTPException(400, "The Administrators group always has every right.")
    before = {f"{p.screen_code}:{p.operation}" for p in g.permissions}
    g.name, g.description = body.name.strip(), body.description
    g.permissions = _perms(db, body.permission_ids)
    after = {f"{p.screen_code}:{p.operation}" for p in g.permissions}
    added, removed = sorted(after - before), sorted(before - after)
    audit(db, actor, "GROUP_RIGHTS_CHANGED", "group", g.id,
          f"{g.name}; granted {added or 'none'}; removed {removed or 'none'}")
    db.commit()
    return group_out(g)


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, db: Session = Depends(get_db),
                 actor: User = Depends(require("ADMIN_GROUPS", "delete"))):
    g = db.get(Group, group_id) or _404("Group")
    if g.name == PROTECTED_GROUP:
        raise HTTPException(400, "The Administrators group can't be deleted.")
    audit(db, actor, "GROUP_DELETED", "group", g.id, g.name)
    db.delete(g)
    db.commit()
    return {"message": "Group deleted."}


# ------------------------------------------------------------------ audit

@router.get("/audit")
def audit_log(limit: int = 200, db: Session = Depends(get_db),
              _=Depends(require("ADMIN_AUDIT", "view"))):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000)))
    return [{"id": r.id, "at": r.at, "username": r.username, "action": r.action,
             "entity": r.entity, "entity_id": r.entity_id, "detail": r.detail} for r in rows]


def _404(what: str):
    raise HTTPException(404, f"{what} not found.")
