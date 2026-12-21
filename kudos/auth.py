"""Session lifecycle, authenticated dependencies and public employee profiles."""

import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .db import connect, password_matches

router = APIRouter(prefix="/api")
COOKIE = "kudos_session"
SESSION_SECONDS = 8 * 60 * 60


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Credentials(Payload):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class DemoLogin(Payload):
    role: Literal["employee", "admin"]


def database(request: Request):
    # The connection context commits on success and rolls back on exceptions.
    with closing(connect(request.app.state.db_path)) as db, db:
        yield db


Database = Annotated[sqlite3.Connection, Depends(database, scope="function")]


def person(row: sqlite3.Row, prefix: str = "") -> dict:
    return {key: row[prefix + key] for key in ("id", "name", "team", "avatar")}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _session_user(request: Request, db: Database) -> sqlite3.Row | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.execute(
        """SELECT u.id, u.name, u.team, u.avatar, u.role
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1""",
        (_digest(token), int(time.time())),
    ).fetchone()


def current_user(request: Request, db: Database) -> sqlite3.Row:
    if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
        # Lock before checking the account, rate limit or moderation state.
        db.execute("BEGIN IMMEDIATE")
    user = _session_user(request, db)
    if user is None:
        raise HTTPException(401, "Please sign in to continue.")
    return user


Member = Annotated[sqlite3.Row, Depends(current_user)]


def require_admin(user: Member) -> sqlite3.Row:
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator access is required.")
    return user


Admin = Annotated[sqlite3.Row, Depends(require_admin)]


def _identity(request: Request, user: sqlite3.Row | None) -> dict:
    profile = {**person(user), "role": user["role"]} if user else None
    return {"user": profile, "demo": request.app.state.demo}


def _start_session(request: Request, response: Response, db: Database, uid: int):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    previous = request.cookies.get(COOKIE, "")
    db.execute("BEGIN IMMEDIATE")
    user = db.execute(
        "SELECT id, name, team, avatar, role FROM users WHERE id = ? AND active = 1",
        (uid,),
    ).fetchone()
    if user is None:
        raise HTTPException(401, "Invalid email or password.")
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(previous),))
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (_digest(token), uid, now + SESSION_SECONDS),
    )
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="lax",
        secure=request.app.state.secure or request.url.scheme == "https",
    )
    return _identity(request, user)


@router.get("/session")
def session(request: Request, db: Database):
    return _identity(request, _session_user(request, db))


@router.post("/login")
def login(data: Credentials, request: Request, response: Response, db: Database):
    user = db.execute(
        "SELECT id, password_hash FROM users WHERE email = ? AND active = 1",
        (data.email.strip().lower(),),
    ).fetchone()
    if not password_matches(data.password, user["password_hash"] if user else "") or not user:
        raise HTTPException(401, "Invalid email or password.")
    return _start_session(request, response, db, user["id"])


@router.post("/demo")
def demo_login(data: DemoLogin, request: Request, response: Response, db: Database):
    if not request.app.state.demo:
        raise HTTPException(404, "Demo mode is unavailable.")
    return _start_session(request, response, db, 2 if data.role == "admin" else 1)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Database, data: Payload | None = None):
    token = request.cookies.get(COOKIE, "")
    db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))
    response.delete_cookie(
        COOKIE, httponly=True, samesite="lax",
        secure=request.app.state.secure or request.url.scheme == "https",
    )


@router.get("/colleagues")
def colleagues(user: Member, db: Database):
    rows = db.execute(
        """SELECT id, name, team, avatar FROM users
           WHERE active = 1 AND id <> ? ORDER BY name COLLATE NOCASE, id""",
        (user["id"],),
    )
    return {"items": [person(row) for row in rows]}
