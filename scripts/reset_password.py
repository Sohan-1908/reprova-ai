"""Give an account a new password when the old one is lost. Signs it out everywhere.

    uv run --project backend python scripts/reset_password.py <name>

This needs no old password, only the database, so whoever can run it is trusted.
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import delete, select  # noqa: E402

from app.core.passwords import hash_password  # noqa: E402
from app.db.models import User, UserSession  # noqa: E402
from app.db.session import get_sessionmaker  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name")
    name = parser.parse_args().name.strip().lower()
    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.name == name))
        if user is None:
            names = ", ".join(db.scalars(select(User.name).order_by(User.name))) or "none"
            sys.exit(f"There is no account named {name}. Accounts: {names}")
        password = getpass.getpass("New password (at least 10 characters): ")
        if not 10 <= len(password) <= 200:
            sys.exit("It needs 10 to 200 characters. Nothing was changed.")
        if getpass.getpass("Once more: ") != password:
            sys.exit("These are not the same. Nothing was changed.")
        user.password_hash = hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.commit()
    print(f"{name} has a new password.")


if __name__ == "__main__":
    main()
