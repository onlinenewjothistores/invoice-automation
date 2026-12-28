"""Administration CLI.   python -m backend.manage init-db                    (create the tables in Supabase)
                       python -m backend.manage create-admin [username]
The password is typed at a hidden prompt (or taken from APP_ADMIN_PASSWORD for automation) – it is never stored in code."""
from __future__ import annotations

import getpass
import os
import sys

from backend.api import db, security


def create_admin(username: str) -> None:
    db.init()
    if db.user_by_name(username):
        sys.exit(f"User '{username}' already exists.")
    pw = os.environ.get("APP_ADMIN_PASSWORD") or getpass.getpass("New admin password: ")
    if not os.environ.get("APP_ADMIN_PASSWORD") and pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    problem = security.check_password_policy(pw)
    if problem:
        sys.exit(problem)
    db.create_user(username, "Administrator", "admin", security.hash_password(pw))
    print(f"Administrator '{username}' created.")


def init_db() -> None:
    from backend.api import settings
    if not settings.database_url():
        sys.exit("APP_DATABASE_URL is not set. Put your Supabase connection string in .env (see .env.example).")
    db.init()
    with db.conn() as c:
        tables = sorted(r[0] for r in c.execute("SELECT table_name FROM information_schema.tables "
                                                "WHERE table_schema = current_schema()"))
    print(f"Database ready. {len(tables)} tables: {', '.join(tables)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "init-db":
        init_db()
    elif args and args[0] == "create-admin":
        create_admin(args[1] if len(args) > 1 else "admin")
    else:
        sys.exit(__doc__)
