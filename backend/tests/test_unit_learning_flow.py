import secrets
from datetime import datetime, timedelta

import bcrypt
import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db
from models import (
    GenerationJob,
    Question,
    Subject,
    Syllabus,
    Topic,
    TopicBank,
    Unit,
    User,
)
from services.level_service import create_levels_for_unit


def create_account(app, role="student"):
    with app.app_context():
        user = User(
            name="Learning Flow Test",
            email=f"{secrets.token_hex(10)}@example.invalid",
            password_hash=bcrypt.hashpw(b"test-only-password", bcrypt.gensalt()).decode(),
            role=role,
        )
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id), additional_claims={"role": role})
        return user.id, {"Authorization": f"Bearer {token}"}


class UnitFlowTestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = "unit-flow-test-secret-key-is-at-least-32-bytes"
    SECRET_KEY = JWT_SECRET_KEY
    JWT_ACCESS_TOKEN_EXPIRES = False
    CORS_ORIGINS = ["http://localhost:5173"]
    MAX_SYLLABUS_FILE_SIZE = 65536
    MAX_CONTENT_LENGTH = 131072
    UPLOAD_FOLDER = ""
    GEMINI_API_KEY = ""
    GEMINI_MAX_QUESTIONS_PER_CHUNK = 20
    LLM_DAILY_REQUEST_BUDGET = 15
    LLM_MIN_SECONDS_BETWEEN_CALLS = 0


@pytest.fixture
def app(tmp_path):
    config = type("TemporaryUnitFlowConfig", (UnitFlowTestConfig,), {"UPLOAD_FOLDER": str(tmp_path)})
    test_app = create_app(config)
    with test_app.app_context():
        db.create_all()
        for code, name, subject_type, language in (
            ("JAVA", "Java", "coding", "java"),
            ("PYTHON", "Python", "coding", "python"),
            ("DATA_STRUCTURES", "Data Structures", "coding", None),
            ("OPERATING_SYSTEMS", "Operating Systems", "theory", None),
        ):
            db.session.add(Subject(code=code, name=name, subject_type=subject_type, language=language))
        db.session.commit()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def make_unit(app, user_id, *, title="Unit One", unit_no=1, bank_status="ready", questions=25):
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=1,
            file_name="learning-flow.txt",
            storage_name=f"{secrets.token_hex(12)}.txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=1,
            extracted_text="Unit content",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(
            syllabus_id=syllabus.id,
            subject_id=1,
            unit_no=unit_no,
            title=title,
            has_coding=False,
        )
        bank = TopicBank(
            topic_key=f"flow-{secrets.token_hex(8)}",
            name="Hash tables",
            category="Data Structures",
            status=bank_status,
            target_count=80,
            generated_count=questions,
        )
        db.session.add_all([unit, bank])
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Hash tables", topic_bank_id=bank.id))
        db.session.flush()
        levels = create_levels_for_unit(unit)
        for index in range(questions):
            db.session.add(Question(
                topic_bank_id=bank.id,
                q_type="mcq",
                difficulty=2,
                question_text=f"Saved flow question {index + 1}?",
                options={"A": "One", "B": "Two", "C": "Three", "D": "Four"},
                correct_option="A",
                explanation="Saved test explanation.",
                hint="Saved test hint.",
                content_hash=secrets.token_hex(32),
            ))
        db.session.commit()
        return unit.id, [level.id for level in levels], bank.id


def test_unit_detail_returns_owned_unit_and_unseen_quiz_counts(app, client):
    user_id, headers = create_account(app)
    unit_id, level_ids, _bank_id = make_unit(app, user_id, questions=25)

    response = client.get(f"/api/subjects/units/{unit_id}", headers=headers)

    assert response.status_code == 200
    payload = response.json["data"]
    assert payload["title"] == "Unit One"
    assert [level["id"] for level in payload["levels"]] == level_ids
    assert [level["available_questions"] for level in payload["levels"]] == [25, 25]
    assert [level["quiz_label"] for level in payload["levels"]] == ["Quiz A", "Quiz B"]


def test_unit_detail_hides_another_students_unit(app, client):
    owner_id, _owner_headers = create_account(app)
    _other_id, other_headers = create_account(app)
    unit_id, _level_ids, _bank_id = make_unit(app, owner_id)

    response = client.get(f"/api/subjects/units/{unit_id}", headers=other_headers)

    assert response.status_code == 404


def test_unit_preparation_reuses_ready_banks_without_jobs_or_worker(app, client, monkeypatch):
    user_id, headers = create_account(app)
    unit_id, _level_ids, bank_id = make_unit(app, user_id, bank_status="ready")
    monkeypatch.setattr("routes.topic_banks._active_bank_workers", set())
    monkeypatch.setattr("routes.topic_banks.Thread", lambda **_kwargs: pytest.fail("ready banks must not start a worker"))

    response = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)

    assert response.status_code == 202
    assert response.json["data"]["topics"][0]["status"] == "ready"
    with app.app_context():
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id).count() == 0


def test_unit_preparation_only_queues_selected_unit_and_deduplicates_jobs(app, client, monkeypatch):
    user_id, headers = create_account(app)
    unit_id, _level_ids, bank_id = make_unit(app, user_id, bank_status="pending", questions=0)
    other_unit_id, _other_levels, other_bank_id = make_unit(
        app, user_id, title="Unit Two", unit_no=2, bank_status="pending", questions=0
    )
    app.config["GEMINI_API_KEY"] = "mock-only-key"
    monkeypatch.setattr("routes.topic_banks._active_bank_workers", set())

    class DeferredThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr("routes.topic_banks.Thread", DeferredThread)
    first = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)
    second = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)

    assert first.status_code == 202
    assert second.status_code == 202
    with app.app_context():
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id).count() == 5
        assert GenerationJob.query.filter_by(topic_bank_id=other_bank_id).count() == 0
        assert db.session.get(Unit, other_unit_id) is not None


def test_unit_worker_stops_after_a_bank_pauses_and_leaves_later_jobs_queued(app, client, monkeypatch):
    user_id, headers = create_account(app)
    unit_id, _level_ids, first_bank_id = make_unit(app, user_id, bank_status="pending", questions=0)
    app.config["GEMINI_API_KEY"] = "mock-only-key"
    monkeypatch.setattr("routes.topic_banks._active_bank_workers", set())

    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        second_bank = TopicBank(
            topic_key=f"flow-{secrets.token_hex(8)}",
            name="Balanced trees",
            category="Data Structures",
            status="pending",
            target_count=80,
            generated_count=0,
        )
        db.session.add(second_bank)
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Balanced trees", topic_bank_id=second_bank.id))
        db.session.commit()
        second_bank_id = second_bank.id

    processed = []

    def pause_bank(_app, bank_id, **_kwargs):
        processed.append(bank_id)
        bank = db.session.get(TopicBank, bank_id)
        bank.status = "paused"
        db.session.commit()
        return "paused"

    monkeypatch.setattr("routes.topic_banks.process_generation_jobs", pause_bank)

    class ImmediateThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr("routes.topic_banks.Thread", ImmediateThread)

    response = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)

    assert response.status_code == 202
    assert processed == [first_bank_id]
    with app.app_context():
        assert db.session.get(TopicBank, first_bank_id).status == "paused"
        assert db.session.get(TopicBank, second_bank_id).status == "pending"
        assert GenerationJob.query.filter_by(topic_bank_id=second_bank_id, status="queued").count() == 5


def test_paused_unit_jobs_wait_for_explicit_retry_and_reuse_existing_jobs(app, client, monkeypatch):
    user_id, headers = create_account(app)
    unit_id, _level_ids, bank_id = make_unit(app, user_id, bank_status="paused", questions=0)
    app.config["GEMINI_API_KEY"] = "mock-only-key"
    monkeypatch.setattr("routes.topic_banks._active_bank_workers", set())

    with app.app_context():
        bank = db.session.get(TopicBank, bank_id)
        bank.status = "paused"
        db.session.add(GenerationJob(
            topic_bank_id=bank_id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=20,
            status="paused",
            error="Paused after a temporary provider response.",
        ))
        db.session.commit()

    started_workers = []

    class DeferredThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target

        def start(self):
            started_workers.append(self.target)

    monkeypatch.setattr("routes.topic_banks.Thread", DeferredThread)

    reopened = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)
    assert reopened.status_code == 202
    assert reopened.json["data"]["topics"][0]["status"] == "paused"
    assert started_workers == []
    with app.app_context():
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id).count() == 1
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id, status="paused").count() == 1

    retried = client.post(
        f"/api/topic-banks/units/{unit_id}/prepare",
        headers=headers,
        json={"retry_paused": True},
    )
    assert retried.status_code == 202
    assert retried.json["data"]["topics"][0]["status"] == "queued"
    assert len(started_workers) == 1
    with app.app_context():
        jobs = GenerationJob.query.filter_by(topic_bank_id=bank_id).all()
        assert len(jobs) == 5
        assert all(job.status == "queued" for job in jobs)
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id, chunk_no=1).count() == 1


def test_quiz_readiness_reports_insufficient_unseen_questions(app, client):
    user_id, headers = create_account(app)
    unit_id, _level_ids, _bank_id = make_unit(app, user_id, questions=12)

    response = client.get(f"/api/subjects/units/{unit_id}", headers=headers)

    assert response.status_code == 200
    assert [level["available_questions"] for level in response.json["data"]["levels"]] == [12, 12]


def test_unit_status_uses_active_generation_job_and_keeps_paused_status(app, client):
    user_id, headers = create_account(app)
    unit_id, _level_ids, bank_id = make_unit(app, user_id, bank_status="pending", questions=0)
    with app.app_context():
        db.session.add(GenerationJob(
            topic_bank_id=bank_id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=20,
            status="running",
            started_at=datetime.utcnow(),
        ))
        db.session.commit()

    preparing = client.get(f"/api/subjects/units/{unit_id}", headers=headers)
    assert preparing.status_code == 200
    assert preparing.json["data"]["topics"][0]["bank_status"] == "generating"

    with app.app_context():
        bank = db.session.get(TopicBank, bank_id)
        bank.status = "paused"
        job = GenerationJob.query.filter_by(topic_bank_id=bank_id).one()
        job.status = "paused"
        db.session.add(GenerationJob(
            topic_bank_id=bank_id,
            chunk_no=2,
            type_group="mcq",
            difficulty=1,
            requested_count=20,
            status="queued",
        ))
        db.session.commit()
        assert bank.status == "paused"
        assert {item.status for item in bank.generation_jobs} == {"paused", "queued"}

    paused = client.get(f"/api/subjects/units/{unit_id}", headers=headers)
    assert paused.status_code == 200
    assert paused.json["data"]["topics"][0]["bank_status"] == "paused"


def test_unit_status_exposes_expired_worker_lease_as_paused(app, client):
    user_id, headers = create_account(app)
    unit_id, _level_ids, bank_id = make_unit(app, user_id, bank_status="generating", questions=0)
    with app.app_context():
        job = GenerationJob(
            topic_bank_id=bank_id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=20,
            status="running",
            started_at=datetime.utcnow() - timedelta(hours=1),
        )
        db.session.add(job)
        db.session.commit()

    stale = client.get(f"/api/subjects/units/{unit_id}", headers=headers)
    assert stale.status_code == 200
    assert stale.json["data"]["topics"][0]["bank_status"] == "paused"

    with app.app_context():
        job = GenerationJob.query.filter_by(topic_bank_id=bank_id).one()
        job.started_at = datetime.utcnow()
        db.session.commit()

    active = client.get(f"/api/subjects/units/{unit_id}", headers=headers)
    assert active.status_code == 200
    assert active.json["data"]["topics"][0]["bank_status"] == "generating"


def test_unit_preparation_requires_student_authentication(app, client):
    user_id, headers = create_account(app, role="teacher")
    unit_id, _level_ids, _bank_id = make_unit(app, user_id)

    response = client.post(f"/api/topic-banks/units/{unit_id}/prepare", headers=headers)

    assert response.status_code == 403
