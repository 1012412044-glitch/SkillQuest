import secrets

import pytest
import bcrypt

from app import create_app, db


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = secrets.token_urlsafe(32)
    SECRET_KEY = JWT_SECRET_KEY
    JWT_ACCESS_TOKEN_EXPIRES = False
    CORS_ORIGINS = ["http://localhost:5173"]


@pytest.fixture
def client():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        with app.test_client() as test_client:
            yield test_client
        db.drop_all()


def test_student_registration_login_and_current_user(client):
    registration = client.post(
        "/api/auth/register",
        json={
            "name": "Test Student",
            "email": "Student@Example.com",
            "password": "placement-pass-123",
        },
    )

    assert registration.status_code == 201
    registered_data = registration.json["data"]
    assert registration.json["success"] is True
    assert registered_data["user"]["email"] == "student@example.com"
    assert "password_hash" not in registered_data["user"]

    login = client.post(
        "/api/auth/login",
        json={
            "email": "student@example.com",
            "password": "placement-pass-123",
            "role": "student",
        },
    )
    assert login.status_code == 200

    profile = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login.json['data']['access_token']}"},
    )
    assert profile.status_code == 200
    assert profile.json["data"]["name"] == "Test Student"


def test_registration_cannot_assign_teacher_role(client):
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Test Teacher",
            "email": "teacher@example.com",
            "password": "placement-pass-123",
            "role": "teacher",
        },
    )

    assert response.status_code == 403
    assert response.json["success"] is False


def test_role_mismatch_and_missing_token_are_rejected(client):
    client.post(
        "/api/auth/register",
        json={
            "name": "Test Student",
            "email": "student@example.com",
            "password": "placement-pass-123",
        },
    )

    wrong_role = client.post(
        "/api/auth/login",
        json={
            "email": "student@example.com",
            "password": "placement-pass-123",
            "role": "teacher",
        },
    )
    missing_token = client.get("/api/auth/me")

    assert wrong_role.status_code == 401
    assert wrong_role.json["success"] is False
    assert missing_token.status_code == 401
    assert missing_token.json["success"] is False


def test_login_rejects_malformed_role_without_server_error(client):
    response = client.post(
        "/api/auth/login",
        json={"email": "student@example.com", "password": "unused", "role": []},
    )

    assert response.status_code == 400
    assert response.json["success"] is False


def test_teacher_provisioning_hides_and_hashes_password(monkeypatch, capsys):
    import secrets

    import seed

    app = create_app(TestConfig)
    name = "Provisioned Test Teacher"
    email = f"teacher-{secrets.token_hex(8)}@example.com"
    password = secrets.token_urlsafe(20)
    answers = iter((email, name))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(answers))
    monkeypatch.setattr(seed.getpass, "getpass", lambda _prompt: password)
    monkeypatch.setattr(seed, "create_app", lambda: app)

    with app.app_context():
        db.create_all()

    try:
        seed.provision_teacher()
        output = capsys.readouterr()
        assert password not in output.out
        assert password not in output.err

        with app.app_context():
            teacher = db.session.query(seed.User).filter_by(email=email).one()
            assert teacher.role == "teacher"
            assert teacher.password_hash != password
            assert bcrypt.checkpw(password.encode(), teacher.password_hash.encode())

        with app.test_client() as provisioned_client:
            teacher_login = provisioned_client.post(
                "/api/auth/login",
                json={"email": email, "password": password, "role": "teacher"},
            )
            assert teacher_login.status_code == 200
            assert teacher_login.json["data"]["user"]["role"] == "teacher"
            teacher_headers = {
                "Authorization": f"Bearer {teacher_login.json['data']['access_token']}"
            }

            teacher_analytics = provisioned_client.get(
                "/api/analytics/teacher/needs-revision", headers=teacher_headers
            )
            assert teacher_analytics.status_code == 200
            assert teacher_analytics.json["data"] == []

            student_registration = provisioned_client.post(
                "/api/auth/register",
                json={
                    "name": "Test Student",
                    "email": f"student-{secrets.token_hex(8)}@example.com",
                    "password": "placement-pass-123",
                },
            )
            assert student_registration.status_code == 201
            student_headers = {
                "Authorization": (
                    "Bearer "
                    f"{student_registration.json['data']['access_token']}"
                )
            }
            forbidden_analytics = provisioned_client.get(
                "/api/analytics/teacher/needs-revision", headers=student_headers
            )
            assert forbidden_analytics.status_code == 403
            assert provisioned_client.get(
                "/api/analytics/teacher/needs-revision"
            ).status_code == 401
    finally:
        with app.app_context():
            db.session.query(seed.User).filter_by(email=email).delete()
            db.drop_all()


def test_teacher_provisioning_is_idempotent_without_prompting(monkeypatch, capsys):
    import secrets

    import seed

    app = create_app(TestConfig)
    email = f"teacher-{secrets.token_hex(8)}@example.com"
    stored_hash = bcrypt.hashpw(b"existing-pass-123", bcrypt.gensalt()).decode()
    monkeypatch.setattr(seed, "create_app", lambda: app)
    monkeypatch.setattr(
        "builtins.input", lambda _prompt: pytest.fail("existing teacher prompted")
    )
    monkeypatch.setattr(
        seed.getpass,
        "getpass",
        lambda _prompt: pytest.fail("existing teacher password prompted"),
    )

    with app.app_context():
        db.create_all()
        db.session.add(
            seed.User(
                name="Ankita",
                email=email,
                password_hash=stored_hash,
                role="teacher",
            )
        )
        db.session.commit()

    try:
        result = seed.provision_teacher(email=email.upper())
        assert result is False
        assert "Teacher account already exists" in capsys.readouterr().out
        with app.app_context():
            teacher = seed.User.query.filter_by(email=email).one()
            assert teacher.name == "Ankita"
            assert teacher.role == "teacher"
            assert teacher.password_hash == stored_hash
    finally:
        with app.app_context():
            db.drop_all()


def test_teacher_provisioning_refuses_existing_student_email(monkeypatch):
    import secrets

    import seed

    app = create_app(TestConfig)
    email = f"student-{secrets.token_hex(8)}@example.com"
    stored_hash = bcrypt.hashpw(b"student-pass-123", bcrypt.gensalt()).decode()
    monkeypatch.setattr(seed, "create_app", lambda: app)
    monkeypatch.setattr(
        "builtins.input", lambda _prompt: pytest.fail("student account prompted")
    )
    monkeypatch.setattr(
        seed.getpass,
        "getpass",
        lambda _prompt: pytest.fail("student password prompted"),
    )

    with app.app_context():
        db.create_all()
        db.session.add(
            seed.User(
                name="Existing Student",
                email=email,
                password_hash=stored_hash,
                role="student",
            )
        )
        db.session.commit()

    try:
        with pytest.raises(ValueError, match="already belongs to a student"):
            seed.provision_teacher(email=email)
        with app.app_context():
            student = seed.User.query.filter_by(email=email).one()
            assert student.name == "Existing Student"
            assert student.role == "student"
            assert student.password_hash == stored_hash
    finally:
        with app.app_context():
            db.drop_all()
