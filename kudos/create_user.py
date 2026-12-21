"""Provision one employee from a terminal without putting a password in argv."""

import argparse
import os
import sqlite3
from contextlib import closing
from getpass import getpass
from pathlib import Path

from .db import connect, create_user, default_path, init_db


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_path())
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--team", required=True)
    parser.add_argument("--role", choices=("employee", "admin"), default="employee")
    parser.add_argument("--avatar", choices=[str(i) for i in range(1, 13)], default="1")
    args = parser.parse_args()
    if os.getenv("KUDOS_DEMO") == "1" or args.db.resolve() == default_path(True).resolve():
        parser.error("Disable demo mode and select the employee database.")
    if not args.team.strip() or not args.name.strip():
        parser.error("Name and team cannot be blank.")
    email = args.email.strip()
    if (
        email.count("@") != 1
        or not all(email.split("@"))
        or any(c.isspace() for c in email)
        or len(email) > 254
    ):
        parser.error("Enter a valid email address.")
    password = getpass("Password (at least 12 characters): ")
    if len(password.strip()) < 12 or len(password) > 1024:
        parser.error("Use a password of 12 to 1024 characters.")
    if getpass("Repeat password: ") != password:
        parser.error("Passwords did not match.")
    init_db(args.db)
    try:
        with closing(connect(args.db)) as db:
            user_id = create_user(
                db, email, password, args.name, args.team, args.role, args.avatar
            )
    except sqlite3.IntegrityError:
        parser.error("An account already uses that email.")
    print(f"Created {args.role} account {user_id}.")


if __name__ == "__main__":
    main()
