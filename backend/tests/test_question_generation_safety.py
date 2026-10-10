from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import create_app, db
from models import GenerationJob, LlmCallLog, Question, TopicBank
from services import bank_service, llm_service
from services.bank_service import QuestionValidationError


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "isolated-test-secret"
    JWT_SECRET_KEY = SECRET_KEY
    CORS_ORIGINS = []
    GEMINI_API_KEY = "mock-key-never-used-on-network"
    GEMINI_MODEL = "test-model"
    GEMINI_MAX_QUESTIONS_PER_CHUNK = 20
    LLM_DAILY_REQUEST_BUDGET = 15
    LLM_MIN_SECONDS_BETWEEN_CALLS = 0
    LLM_MAX_RETRIES = 1
    MCQ_TIME_LIMIT_SECONDS = 180
    COMPLEX_TIME_LIMIT_SECONDS = 300


@pytest.fixture
def app():
    test_app = create_app(TestConfig)
    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


def add_bank(target=80):
    bank = TopicBank(
        topic_key=f"test::topic::{target}",
        name="Test topic",
        category="Data Structures",
        has_coding=True,
        status="pending",
        target_count=target,
    )
    db.session.add(bank)
    db.session.flush()
    return bank


def question_item(text, difficulty=1):
    return {
        "q_type": "mcq",
        "difficulty": difficulty,
        "story": "A service must reverse the most recent operation after a fault.",
        "question_text": text,
        "options": {"A": "Queue", "B": "Stack", "C": "Tree", "D": "Graph"},
        "correct_option": "B",
        "explanation": "A stack removes its most recently added item first.",
        "hint": "Consider which structure removes the latest item first.",
        "visual_type": "none",
        "visual_data": {},
    }


def test_normalized_hash_and_local_near_duplicate_detection(app):
    with app.app_context():
        bank = add_bank()
        first = question_item("Which data structure reverses the newest operation?")
        stored, reason = bank_service._store_question(bank, first)
        assert stored and reason is None

        normalized_duplicate = question_item("  WHICH data structure reverses the newest operation?! ")
        stored, reason = bank_service._store_question(bank, normalized_duplicate)
        assert not stored and reason == "exact_duplicate"

        near_duplicate = question_item("Which data structure reverses newest operation?")
        stored, reason = bank_service._store_question(bank, near_duplicate)
        assert not stored and reason == "near_duplicate"
        assert Question.query.count() == 1


def test_invalid_question_requires_stored_hint_and_all_mcq_fields():
    item = question_item("Which structure reverses operations?")
    assert bank_service.validate_question(item, "mcq", 1) == item
    with pytest.raises(QuestionValidationError, match="stored hint"):
        bank_service.validate_question({key: value for key, value in item.items() if key != "hint"}, "mcq", 1)
    with pytest.raises(QuestionValidationError, match="Only MCQ"):
        bank_service.validate_question(item, "code", 1)


def test_daily_budget_counts_failed_attempts_and_stops_before_provider_call(app, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            calls.append(True)
            error = RuntimeError("provider error")
            error.code = 400
            raise error

    with app.app_context():
        app.config["LLM_DAILY_REQUEST_BUDGET"] = 1
        monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
        with pytest.raises(llm_service.GeminiResponseError):
            llm_service.generate_structured_json("prompt", {}, "questions")
        assert LlmCallLog.query.count() == 1
        assert LlmCallLog.query.first().ok is False

        with pytest.raises(llm_service.GeminiBudgetExceeded):
            llm_service.generate_structured_json("prompt", {}, "questions")
        assert calls == [True]
        assert LlmCallLog.query.count() == 1


def test_quota_window_uses_midnight_pacific_with_dst_aware_boundaries():
    before_reset = datetime(2026, 1, 15, 7, 59, tzinfo=timezone.utc)
    after_reset = datetime(2026, 1, 15, 8, 1, tzinfo=timezone.utc)
    assert llm_service._quota_window_start_utc(before_reset).isoformat() == "2026-01-14T08:00:00"
    assert llm_service._quota_window_start_utc(after_reset).isoformat() == "2026-01-15T08:00:00"
    summer = datetime(2026, 7, 15, 12, tzinfo=timezone.utc)
    assert llm_service._quota_window_start_utc(summer).isoformat() == "2026-07-15T07:00:00"


def test_request_pacing_enforces_configured_gap(app, monkeypatch):
    clock = {"now": 100.0}
    sleeps = []
    monkeypatch.setattr(llm_service.time, "monotonic", lambda: clock["now"])

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(llm_service.time, "sleep", fake_sleep)

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    with app.app_context():
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 6
        monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
        llm_service._last_gemini_call = 0
        llm_service.generate_structured_json("one", {}, "questions")
        llm_service.generate_structured_json("two", {}, "questions")
        assert sleeps == [6]
        assert LlmCallLog.query.filter_by(ok=True).count() == 2


def test_partial_batch_is_saved_then_job_pauses_and_resumes(app, monkeypatch):
    calls = {"count": 0}

    def mocked_chunk(*_args):
        calls["count"] += 1
        if calls["count"] == 1:
            return {"questions": [question_item("Which structure reverses the latest operation?")]}
        if calls["count"] == 2:
            raise llm_service.GeminiBudgetExceeded("daily budget exhausted")
        return {"questions": [question_item("Which structure reverses a recent action?", difficulty=1)]}

    monkeypatch.setattr(bank_service, "generate_question_chunk", mocked_chunk)
    with app.app_context():
        bank = add_bank(target=2)
        job = GenerationJob(
            topic_bank_id=bank.id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=2,
            status="queued",
            is_top_up=False,
        )
        db.session.add(job)
        db.session.commit()
        bank_id, job_id = bank.id, job.id

    bank_service.process_generation_jobs(app, bank_id)
    with app.app_context():
        bank = db.session.get(TopicBank, bank_id)
        job = db.session.get(GenerationJob, job_id)
        paused_job = GenerationJob.query.filter_by(topic_bank_id=bank_id, status="paused").first()
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 1
        assert bank.status == "paused"
        assert job.status == "done"
        assert paused_job is not None
        paused_job.status = "queued"
        bank.status = "pending"
        db.session.commit()

    bank_service.process_generation_jobs(app, bank_id)
    with app.app_context():
        bank = db.session.get(TopicBank, bank_id)
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 2
        assert bank.status == "ready"


def test_invalid_questions_are_rejected_and_logged_on_generation_job(app, monkeypatch):
    invalid = question_item("Which structure reverses the latest operation?")
    invalid["options"] = {"A": "Same", "B": "Same", "C": "Tree", "D": "Graph"}
    monkeypatch.setattr(bank_service, "generate_question_chunk", lambda *_args: {"questions": [invalid]})
    with app.app_context():
        bank = add_bank(target=1)
        job = GenerationJob(
            topic_bank_id=bank.id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=1,
            status="queued",
            is_top_up=True,
        )
        db.session.add(job)
        db.session.commit()
        bank_id, job_id = bank.id, job.id

    bank_service.process_generation_jobs(app, bank_id)
    with app.app_context():
        job = db.session.get(GenerationJob, job_id)
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 0
        assert "Rejected invalid question" in job.error

