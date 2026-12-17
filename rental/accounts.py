import hashlib
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from rental.store import Database, write


SESSION_SECONDS = 3600
PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))
TOKEN_AUTH = HTTPBearer(auto_error=False)
Role = Literal["customer", "staff"]


@dataclass(frozen=True)
class Actor:
    id: int
    role: Role
    session_digest: str

    @property
    def customer_scope(self) -> int | None:
        return self.id if self.role == "customer" else None


def reject_session() -> HTTPException:
    return HTTPException(401, "Invalid credentials or session", headers={"WWW-Authenticate": "Bearer"})


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_account(db: sqlite3.Connection, username: str, password: str, role: Role) -> int:
    if not 1 <= len(username) <= 64 or not 12 <= len(password) <= 256:
        raise ValueError("Username must be 1–64 characters and password 12–256 characters")
    password_hash = PASSWORD_HASHER.hash(password)
    cursor = db.execute(
        "INSERT INTO accounts (username, password_hash, role) VALUES (?, ?, ?)", (username, password_hash, role),
    )
    return cursor.lastrowid


def login(db: sqlite3.Connection, username: str, password: str) -> str:
    account = db.execute("SELECT id, password_hash, active FROM accounts WHERE username = ?", (username,)).fetchone()
    password_hash = account["password_hash"] if account else DUMMY_HASH
    try:
        PASSWORD_HASHER.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        raise reject_session() from None
    if account is None or not account["active"]:
        raise reject_session()

    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with write(db):
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?)", (token_digest(token), account["id"], now + SESSION_SECONDS),
        )
    return token


def current_actor(
    db: Database,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(TOKEN_AUTH)],
) -> Actor:
    if credentials is None or len(credentials.credentials) != 43:
        raise reject_session()
    digest = token_digest(credentials.credentials)
    row = db.execute("""
        SELECT a.id, a.role FROM sessions AS s JOIN accounts AS a ON a.id = s.account_id
        WHERE s.digest = ? AND s.expires_at > ? AND a.active = 1
    """, (digest, int(time.time()))).fetchone()
    if row is None:
        raise reject_session()
    return Actor(id=row["id"], role=row["role"], session_digest=digest)


CurrentActor = Annotated[Actor, Depends(current_actor)]


def require_staff(actor: CurrentActor) -> Actor:
    if actor.role != "staff":
        raise HTTPException(403, "Staff account required")
    return actor


def require_customer(actor: CurrentActor) -> Actor:
    if actor.role != "customer":
        raise HTTPException(403, "Customer account required")
    return actor


Staff = Annotated[Actor, Depends(require_staff)]
Customer = Annotated[Actor, Depends(require_customer)]


def end_session(db: sqlite3.Connection, digest: str) -> None:
    db.execute("DELETE FROM sessions WHERE digest = ?", (digest,))
