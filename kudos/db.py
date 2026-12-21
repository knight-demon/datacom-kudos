"""SQLite setup, password storage and account provisioning."""

import hashlib
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def default_path(demo: bool = False) -> Path:
    if demo:
        return DATA_DIR / "kudos-demo.sqlite3"
    return Path(os.environ.get("KUDOS_DB", DATA_DIR / "kudos.sqlite3"))


def connect(path: Path | str) -> sqlite3.Connection:
    # FastAPI can dispatch a dependency and its endpoint on different workers.
    # Each request still owns exactly one connection and uses it sequentially.
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db(path: Path | str, demo: bool = False) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with closing(connect(path)) as db, db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("BEGIN IMMEDIATE;\n" + schema)
        # Mark the file so a configuration error cannot enable role shortcuts
        # on an existing employee database, even with an explicit path.
        tag = int.from_bytes(b"KDEM" if demo else b"KUDO", "big")
        if db.execute("PRAGMA application_id").fetchone()[0] not in (0, tag):
            raise RuntimeError("Use separate databases for demo and employee accounts.")
        db.execute(f"PRAGMA application_id = {tag}")
        if demo and not db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            from .seed import seed

            seed(db)


def _scrypt(password: str, salt: bytes) -> str:
    key = hashlib.scrypt(
        password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=64 * 1024**2, dklen=32
    )
    return f"scrypt$32768$8$3${salt.hex()}${key.hex()}"


def hash_password(password: str) -> str:
    return _scrypt(password, secrets.token_bytes(16))


def password_matches(password: str, encoded: str) -> bool:
    # Do the same expensive work for an unknown email or disabled demo password.
    parts = encoded.split("$")
    salt = bytes.fromhex(parts[4]) if len(parts) == 6 else bytes(16)
    return secrets.compare_digest(_scrypt(password, salt), encoded)


def create_user(
    db: sqlite3.Connection, email: str, password: str, name: str, team: str,
    role: str = "employee", avatar: str = "1",
) -> int:
    row = db.execute(
        """INSERT INTO users (email, password_hash, name, team, role, avatar)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (email.strip().lower(), hash_password(password), name.strip(), team.strip(), role, avatar),
    )
    return row.lastrowid
