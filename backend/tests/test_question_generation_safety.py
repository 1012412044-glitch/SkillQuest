from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import httpx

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
    LLM_CONCURRENCY_WAIT_SECONDS = 0
    LLM_CONCURRENCY_POLL_SECONDS = 0.01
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


def test_budget_is_shared_across_students_and_both_purposes(app, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **_kwargs): self.models = self
        def generate_content(self, **_kwargs):
            calls.append(True)
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_DAILY_REQUEST_BUDGET"] = 1
        llm_service.generate_structured_json("one", {}, "questions", user_id=101)
        with pytest.raises(llm_service.GeminiBudgetExceeded):
            llm_service.generate_structured_json("two", {}, "syllabus", user_id=202)
        assert calls == [True]
        row = LlmCallLog.query.one()
        assert row.user_id == 101 and row.purpose == "questions" and row.ok


def test_daily_request_budget_rolls_at_utc_midnight(app, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **_kwargs): self.models = self
        def generate_content(self, **_kwargs):
            calls.append(True)
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    now = {"value": datetime(2026, 10, 9, 23, 59, tzinfo=timezone.utc)}
    monkeypatch.setattr(llm_service, "_utc_naive", lambda: now["value"].replace(tzinfo=None))
    with app.app_context():
        app.config["LLM_DAILY_REQUEST_BUDGET"] = 1
        llm_service.generate_structured_json("before midnight", {}, "questions")
        now["value"] = datetime(2026, 10, 10, 0, 1, tzinfo=timezone.utc)
        llm_service.generate_structured_json("after midnight", {}, "syllabus")
        assert len(calls) == 2
        assert LlmCallLog.query.filter_by(ok=True).count() == 2


def test_stale_started_reservation_is_released_but_legacy_row_is_not_active(app, monkeypatch):
    class FakeClient:
        def __init__(self, **_kwargs): self.models = self
        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    now = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(llm_service, "_utc_naive", lambda: now.replace(tzinfo=None))
    with app.app_context():
        app.config["LLM_DAILY_REQUEST_BUDGET"] = 3
        app.config["LLM_REQUEST_TIMEOUT_MS"] = 1000
        app.config["LLM_MAX_CONCURRENT_REQUESTS"] = 1
        db.session.add_all([
            LlmCallLog(purpose="questions", model="old", ok=False,
                       created_at=(now - timedelta(minutes=5)).replace(tzinfo=None),
                       started_at=(now - timedelta(minutes=5)).replace(tzinfo=None)),
            LlmCallLog(purpose="questions", model="legacy", ok=False,
                       created_at=now.replace(tzinfo=None), started_at=None, finished_at=None),
        ])
        db.session.commit()
        llm_service.generate_structured_json("retry", {}, "syllabus")
        rows = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert rows[0].finished_at == now.replace(tzinfo=None)
        assert rows[1].started_at is None and rows[1].finished_at is None
        assert rows[2].ok is True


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


@pytest.mark.parametrize(
    "status, expected, expected_attempts",
    [(429, llm_service.GeminiRateLimited, 1), (503, llm_service.GeminiResponseError, 2)],
)
def test_provider_rate_limits_stop_and_transient_503_retries_are_bounded(
    app, monkeypatch, caplog, status, expected, expected_attempts
):
    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            error = RuntimeError("provider unavailable")
            error.code = status
            raise error

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    monkeypatch.setattr(llm_service.time, "sleep", lambda _seconds: None)
    with app.app_context():
        app.config["LLM_MAX_RETRIES"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        with pytest.raises(expected):
            llm_service.generate_structured_json("small prompt", {}, "syllabus")
        attempts = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert len(attempts) == expected_attempts
        assert [row.is_retry for row in attempts] == [False] + [True] * (expected_attempts - 1)
        assert [row.attempt_no for row in attempts] == list(range(1, expected_attempts + 1))
        assert all(row.http_status == status and not row.ok for row in attempts)
        assert f"status={status}" in caplog.text
        assert "detail=provider unavailable" in caplog.text


def test_usage_metadata_records_exact_tokens_and_applies_output_limit(app, monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, **kwargs):
            seen["http_options"] = kwargs.get("http_options")
            self.models = self

        def generate_content(self, **kwargs):
            seen.update(kwargs)
            return SimpleNamespace(
                parsed={"ok": True},
                usage_metadata=SimpleNamespace(
                    prompt_token_count=17, candidates_token_count=9, total_token_count=26
                ),
            )

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_MAX_OUTPUT_TOKENS"] = 123
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        assert llm_service.generate_structured_json("a prompt", {}, "syllabus") == {"ok": True}
        log = LlmCallLog.query.one()
        assert seen["http_options"].retry_options.attempts == 1
        assert seen["config"].max_output_tokens == 123
        assert (log.input_tokens, log.output_tokens, log.total_tokens) == (17, 9, 26)
        assert log.usage_quality == "exact"


def test_estimated_token_budget_stops_before_provider_attempt(app, monkeypatch):
    called = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            called.append(True)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_DAILY_TOKEN_BUDGET"] = 10
        app.config["LLM_MAX_OUTPUT_TOKENS"] = 10
        with pytest.raises(llm_service.GeminiBudgetExceeded):
            llm_service.generate_structured_json("hello", {}, "syllabus")
        assert called == []
        assert LlmCallLog.query.count() == 0


def test_concurrency_limit_blocks_dispatch_while_attempt_is_unfinished(app, monkeypatch):
    called = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            called.append(True)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_MAX_CONCURRENT_REQUESTS"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        app.config["LLM_CONCURRENCY_WAIT_SECONDS"] = 0
        db.session.add(LlmCallLog(
            purpose="questions", model="test-model", ok=False,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        db.session.commit()
        with pytest.raises(llm_service.GeminiConcurrencyLimit):
            llm_service.generate_structured_json("prompt", {}, "syllabus")
        assert called == []
        assert LlmCallLog.query.count() == 1


def test_pre_lease_usage_rows_do_not_occupy_active_concurrency_slots(app, monkeypatch):
    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_MAX_CONCURRENT_REQUESTS"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        db.session.add(LlmCallLog(
            purpose="questions", model="old-model", ok=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            started_at=None, finished_at=None,
        ))
        db.session.commit()
        assert llm_service.generate_structured_json("prompt", {}, "syllabus") == {"ok": True}
        rows = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert len(rows) == 2
        assert rows[0].started_at is None and rows[0].finished_at is None
        assert rows[1].started_at is not None and rows[1].finished_at is not None


def test_oversized_input_is_rejected_instead_of_truncated(app, monkeypatch):
    called = []
    monkeypatch.setattr(llm_service.genai, "Client", lambda **_kwargs: called.append(True))
    with app.app_context():
        app.config["LLM_MAX_INPUT_CHARS"] = 8
        with pytest.raises(llm_service.GeminiInputTooLarge):
            llm_service.generate_structured_json("prompt longer than limit", {}, "syllabus")
        assert called == []
        assert LlmCallLog.query.count() == 0


def test_network_timeout_is_retried_once_and_logged(app, monkeypatch):
    outcomes = {"count": 0}

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            outcomes["count"] += 1
            if outcomes["count"] == 1:
                raise httpx.ReadTimeout("provider timed out")
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    monkeypatch.setattr(llm_service.time, "sleep", lambda _seconds: None)
    with app.app_context():
        app.config["LLM_MAX_RETRIES"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        assert llm_service.generate_structured_json("prompt", {}, "syllabus") == {"ok": True}
        rows = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert outcomes["count"] == 2
        assert [row.is_retry for row in rows] == [False, True]
        assert [row.ok for row in rows] == [False, True]
        assert rows[0].error == "provider_timeout"


@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
def test_transient_provider_status_retries_once_then_succeeds(app, monkeypatch, status):
    outcomes = {"count": 0}

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            outcomes["count"] += 1
            if outcomes["count"] == 1:
                error = RuntimeError("temporary provider outage")
                error.code = status
                raise error
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    monkeypatch.setattr(llm_service.time, "sleep", lambda _seconds: None)
    with app.app_context():
        app.config["LLM_MAX_RETRIES"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        assert llm_service.generate_structured_json("prompt", {}, "syllabus") == {"ok": True}
        rows = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert outcomes["count"] == 2
        assert [row.http_status for row in rows] == [status, None]
        assert [row.attempt_no for row in rows] == [1, 2]
        assert [row.ok for row in rows] == [False, True]


def test_retry_after_is_respected_and_recorded(app, monkeypatch):
    outcomes = {"count": 0}
    sleeps = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            outcomes["count"] += 1
            if outcomes["count"] == 1:
                error = RuntimeError("temporarily unavailable")
                error.code = 503
                error.response = httpx.Response(503, headers={"Retry-After": "7"})
                raise error
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    monkeypatch.setattr(llm_service.time, "sleep", lambda seconds: sleeps.append(seconds))
    with app.app_context():
        app.config["LLM_MAX_RETRIES"] = 1
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        assert llm_service.generate_structured_json("prompt", {}, "syllabus") == {"ok": True}
        first = LlmCallLog.query.order_by(LlmCallLog.id).first()
        assert sleeps == [7]
        assert first.retry_after_seconds == 7


def test_retry_after_beyond_cap_stops_without_retrying_early(app, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            calls.append(True)
            error = RuntimeError("temporarily unavailable")
            error.code = 503
            error.response = httpx.Response(503, headers={"Retry-After": "120"})
            raise error

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_MAX_RETRIES"] = 2
        app.config["LLM_RETRY_MAX_DELAY_SECONDS"] = 30
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        with pytest.raises(llm_service.GeminiResponseError) as error:
            llm_service.generate_structured_json("prompt", {}, "syllabus")
        assert error.value.retry_after_seconds == 120
        assert calls == [True]
        row = LlmCallLog.query.one()
        assert row.retry_after_seconds == 120


def test_invalid_gemini_json_is_recorded_without_retry(app, monkeypatch):
    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed=None, text="not-json", usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        with pytest.raises(llm_service.GeminiResponseError) as error:
            llm_service.generate_structured_json("prompt", {}, "syllabus")
        assert error.value.category == "provider_invalid_response"
        row = LlmCallLog.query.one()
        assert row.ok is False
        assert row.error == "provider_invalid_response"
        assert row.http_status is None
        assert row.attempt_no == 1


def test_question_attempt_log_references_its_generation_job(app, monkeypatch):
    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed={"questions": []}, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    with app.app_context():
        bank = add_bank(target=1)
        job = GenerationJob(
            topic_bank_id=bank.id,
            chunk_no=1,
            type_group="mcq",
            difficulty=1,
            requested_count=1,
            status="running",
        )
        db.session.add(job)
        db.session.commit()
        job_id = job.id
        llm_service.generate_question_chunk(
            "Data Structures", "Stacks", "mcq", 1, 1, None,
            generation_job_id=job_id,
        )
        log = LlmCallLog.query.one()
        assert log.purpose == "questions"
        assert log.generation_job_id == job_id
        assert log.attempt_no == 1


def test_syllabus_waits_for_question_generation_to_release_shared_provider_slot(app, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            calls.append(True)
            return SimpleNamespace(parsed={"ok": True}, usage_metadata=None)

    with app.app_context():
        app.config["LLM_MAX_CONCURRENT_REQUESTS"] = 1
        app.config["LLM_CONCURRENCY_WAIT_SECONDS"] = 1
        app.config["LLM_CONCURRENCY_POLL_SECONDS"] = 0.01
        app.config["LLM_MIN_SECONDS_BETWEEN_CALLS"] = 0
        active = LlmCallLog(
            purpose="questions",
            model="test-model",
            ok=False,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.session.add(active)
        db.session.commit()
        active_id = active.id
        sleeps = {"count": 0}

        def release_slot(_seconds):
            sleeps["count"] += 1
            db.session.query(LlmCallLog).filter_by(id=active_id).update({
                "finished_at": datetime.now(timezone.utc).replace(tzinfo=None),
            })
            db.session.commit()

        monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
        monkeypatch.setattr(llm_service.time, "sleep", release_slot)
        result = llm_service.generate_structured_json("prompt", {}, "syllabus")
        rows = LlmCallLog.query.order_by(LlmCallLog.id).all()
        assert result == {"ok": True}
        assert sleeps["count"] == 1
        assert calls == [True]
        assert len(rows) == 2
        assert rows[1].purpose == "syllabus"
        assert rows[1].attempt_no == 1


def test_partial_batch_is_saved_then_job_pauses_and_resumes(app, monkeypatch):
    calls = {"count": 0}

    def mocked_chunk(*_args, **_kwargs):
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
    monkeypatch.setattr(bank_service, "generate_question_chunk", lambda *_args, **_kwargs: {"questions": [invalid]})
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

