"""Read-only audit for the configured demo accounts and live auth API.

Run with the backend virtual environment while Flask and the Vite proxy are
running. Login checks do not change account data; the registration check uses
an isolated in-memory SQLite database.
"""

import json
import os
import secrets
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bcrypt
from flask_jwt_extended import decode_token
from sqlalchemy.engine import make_url

from app import create_app
from extensions import db
from models import User


DEMO_PASSWORD = "Student@123"
DEMO_IDS = (*range(71, 86), *range(101, 116), *range(116, 126))
API_BASE = os.getenv(
    "SKILLQUEST_AUTH_AUDIT_API_URL", "http://localhost:5173/api"
).rstrip("/")


def request_json(path, payload=None, headers=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        API_BASE + path,
        data=body,
        headers={
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if body is not None else {}),
            **(headers or {}),
        },
        method="GET" if body is None else "POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            response_body = json.loads(error.read().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            response_body = {}
        return error.code, response_body
    except URLError as error:
        raise RuntimeError(
            f"Could not reach {API_BASE}; make sure Flask and Vite are running."
        ) from error


def isolated_gmail_registration_check():
    class IsolatedConfig:
        TESTING = True
        DEBUG = True
        SQLALCHEMY_DATABASE_URI = "sqlite://"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        JWT_SECRET_KEY = secrets.token_urlsafe(32)
        SECRET_KEY = JWT_SECRET_KEY
        JWT_ACCESS_TOKEN_EXPIRES = False
        CORS_ORIGINS = []

    app = create_app(IsolatedConfig)
    with app.app_context():
        db.create_all()
        try:
            client = app.test_client()
            payload = {
                "name": "Isolated Gmail Test",
                "email": "newstudent@gmail.com",
                "password": "isolated-test-pass-123",
                "confirm_password": "isolated-test-pass-123",
                "role": "student",
            }
            first = client.post("/api/auth/register", json=payload)
            duplicate = client.post("/api/auth/register", json=payload)
            return first.status_code, duplicate.status_code
        finally:
            db.session.remove()
            db.drop_all()


def main():
    app = create_app()
    issues = []
    with app.app_context():
        database_name = make_url(app.config["SQLALCHEMY_DATABASE_URI"]).database
        print("Configured database:", database_name)
        if database_name != "skillquest":
            raise RuntimeError(
                "Refusing to audit: configured database is not named skillquest."
            )

        status, health = request_json("/health")
        print("Vite-to-Flask health:", status, (health.get("data") or {}).get("status"))
        if status != 200 or (health.get("data") or {}).get("status") != "ok":
            issues.append("Vite proxy health check failed")

        users = {user_id: db.session.get(User, user_id) for user_id in DEMO_IDS}
        missing = [user_id for user_id, user in users.items() if user is None]
        wrong_roles = [
            user_id
            for user_id, user in users.items()
            if user is not None and user.role != "student"
        ]
        hash_mismatches = []
        valid_hash_count = 0

        if missing:
            issues.append(f"Missing demo account IDs: {missing}")
        if wrong_roles:
            issues.append(f"Demo accounts with unexpected roles: {wrong_roles}")

        representative_ids = (71, 101, 116)
        for user_id, user in users.items():
            if user is None:
                continue
            try:
                hash_matches = bcrypt.checkpw(
                    DEMO_PASSWORD.encode("utf-8"),
                    user.password_hash.encode("utf-8"),
                )
            except ValueError:
                hash_matches = False
            if hash_matches:
                valid_hash_count += 1
            else:
                hash_mismatches.append(user_id)

            code, body = request_json(
                "/auth/login",
                {
                    "email": user.email,
                    "password": DEMO_PASSWORD,
                    "role": "student",
                },
            )
            if not hash_matches:
                if code != 401 or body.get("success") is not False:
                    issues.append(
                        f"ID {user_id}: API response disagrees with the stored hash check"
                    )
                continue

            if code != 200 or body.get("success") is not True:
                issues.append(f"ID {user_id}: expected successful login, got HTTP {code}")
                continue

            data = body.get("data") or {}
            public_user = data.get("user") or {}
            token = data.get("access_token")
            if (
                not token
                or public_user.get("id") != user_id
                or public_user.get("email") != user.email
                or public_user.get("role") != "student"
            ):
                issues.append(f"ID {user_id}: login response user or token is invalid")
                continue

            try:
                claims = decode_token(token)
            except Exception as error:  # noqa: BLE001 - report token validation failure
                issues.append(f"ID {user_id}: JWT could not be verified ({type(error).__name__})")
                continue
            if claims.get("sub") != str(user_id) or claims.get("role") != "student":
                issues.append(f"ID {user_id}: JWT identity or role claim is incorrect")

            me_status, me_body = request_json(
                "/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
            me_user = me_body.get("data") or {}
            if (
                me_status != 200
                or me_user.get("id") != user_id
                or me_user.get("role") != "student"
            ):
                issues.append(f"ID {user_id}: authenticated /me check failed")

        print(
            f"Demo password hashes: {valid_hash_count}/{len(DEMO_IDS)} match; "
            f"missing={missing}, wrong_role={wrong_roles}, mismatches={hash_mismatches}"
        )
        if hash_mismatches:
            issues.append(
                f"Demo password hash mismatch for account IDs: {hash_mismatches}"
            )
        for user_id in representative_ids:
            user = users.get(user_id)
            if user is None:
                issues.append(f"Representative account ID {user_id} is missing")
            else:
                print(
                    f"Representative ID {user_id}: {user.email}, "
                    f"role={user.role}, bcrypt_matches="
                    f"{user_id not in hash_mismatches}"
                )

        valid_user = users.get(71)
        if valid_user is not None:
            negative_cases = {
                "incorrect password": {
                    "email": valid_user.email,
                    "password": "incorrect-test-only",
                    "role": "student",
                },
                "unknown email": {
                    "email": "no-such-account@example.invalid",
                    "password": "incorrect-test-only",
                    "role": "student",
                },
                "student selected as teacher": {
                    "email": valid_user.email,
                    "password": DEMO_PASSWORD,
                    "role": "teacher",
                },
            }
            for label, payload in negative_cases.items():
                code, body = request_json("/auth/login", payload)
                print(f"Negative login ({label}): HTTP {code}")
                if code != 401 or body.get("success") is not False:
                    issues.append(f"Negative login case failed: {label}")

    registration_status, duplicate_status = isolated_gmail_registration_check()
    print(
        "Isolated Gmail registration:",
        registration_status,
        "duplicate:",
        duplicate_status,
    )
    if registration_status != 201 or duplicate_status != 409:
        issues.append("Isolated Gmail registration or duplicate handling failed")

    if issues:
        print("AUDIT FAILED:")
        for issue in issues:
            print(" -", issue)
        return 1
    print("AUDIT PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
