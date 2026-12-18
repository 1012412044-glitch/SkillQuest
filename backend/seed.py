import argparse
import getpass
import sys

import bcrypt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from models import User


# Quiz slot plans and retry pools are runtime assessment data. The teacher
# provisioning seed intentionally does not fabricate student assessment rows.


def _normalize_email(email):
    if not isinstance(email, str):
        raise ValueError("Enter a valid email address.")
    normalized = email.strip().lower()
    if (
        not normalized
        or len(normalized) > 150
        or "@" not in normalized
        or normalized.startswith("@")
        or normalized.endswith("@")
    ):
        raise ValueError("Enter a valid email address.")
    return normalized


def _find_account(email):
    return User.query.filter(func.lower(User.email) == email).first()


def _handle_existing_account(user):
    if user is None:
        return False
    if user.role == "teacher":
        print("Teacher account already exists; no changes made.")
        return True
    raise ValueError(
        "This email already belongs to a student; the account role was not changed."
    )


def provision_teacher(email=None):
    """Provision one teacher account without changing an existing account."""
    app = create_app()
    with app.app_context():
        target_email = _normalize_email(
            input("Teacher email: ") if email is None else email
        )
        if _handle_existing_account(_find_account(target_email)):
            return False

        name = input("Teacher name: ").strip()
        if not name or len(name) > 100:
            raise ValueError("Name must be between 1 and 100 characters.")

        password = getpass.getpass("Teacher password (8-72 bytes): ")
        confirmation = getpass.getpass("Confirm password: ")
        if not 8 <= len(password.encode("utf-8")) <= 72:
            raise ValueError("Password must be between 8 and 72 bytes.")
        if password != confirmation:
            raise ValueError("Passwords do not match.")

        user = User(
            name=name,
            email=target_email,
            password_hash=bcrypt.hashpw(
                password.encode("utf-8"), bcrypt.gensalt()
            ).decode("utf-8"),
            role="teacher",
        )
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            # A second provisioning command may have created this address
            # after the initial check. Re-check its role without changing it.
            if _handle_existing_account(_find_account(target_email)):
                return False
            raise ValueError("Teacher account could not be created due to a database conflict.")

    print("Teacher account created.")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Create a teacher account for the local SkillQuest installation."
    )
    parser.add_argument(
        "--email",
        help="Teacher email to check before prompting; email is not a password or secret.",
    )
    args = parser.parse_args()
    try:
        provision_teacher(args.email)
    except ValueError as error:
        parser.exit(1, f"Teacher setup refused: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
