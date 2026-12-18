import hashlib
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

from flask import current_app
from sqlalchemy import func, text, update

from extensions import db
from models import GenerationJob, Question, TopicBank
from services.llm_service import (
    GeminiBudgetExceeded,
    GeminiConcurrencyLimit,
    GeminiNotConfigured,
    GeminiRateLimited,
    GeminiResponseError,
    generate_question_chunk,
)


class QuestionValidationError(ValueError):
    pass


class NearDuplicateQuestion(ValueError):
    pass


QUESTION_TARGET = 80
DIFFICULTY_TARGETS = {1: 26, 2: 35, 3: 19}
NEAR_DUPLICATE_THRESHOLD = 0.90


def generation_job_lease_seconds():
    timeout = max(1, int(current_app.config.get("LLM_REQUEST_TIMEOUT_MS", 90000)) // 1000)
    retries = max(0, int(current_app.config.get("LLM_MAX_RETRIES", 1)))
    gap = max(0, int(current_app.config.get("LLM_MIN_SECONDS_BETWEEN_CALLS", 6)))
    backoff = max(0, float(current_app.config.get("LLM_RETRY_BASE_DELAY_SECONDS", 2)))
    slot_wait = max(0, float(current_app.config.get("LLM_CONCURRENCY_WAIT_SECONDS", 120)))
    worst_case = (timeout + gap + backoff * (2 ** retries) + slot_wait) * (retries + 1) + 30
    return max(int(current_app.config.get("GENERATION_JOB_LEASE_SECONDS", 300)), int(worst_case))


def _slug(value):
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")


def make_topic_key(subject_name, topic_name, language, has_coding):
    language_part = _slug(language) if language else "none"
    mode_part = "code" if has_coding else "theory"
    return "::".join((_slug(subject_name), _slug(topic_name), language_part, mode_part))


def get_or_create_topic_bank(subject, topic_name, language, has_coding):
    topic_key = make_topic_key(subject.name, topic_name, language, has_coding)
    bank = TopicBank.query.filter_by(topic_key=topic_key).first()
    if bank:
        return bank, False

    bank = TopicBank(
        topic_key=topic_key,
        name=topic_name,
        category=subject.name,
        language=language,
        has_coding=has_coding,
        status="pending",
        target_count=QUESTION_TARGET,
        generated_count=0,
    )
    db.session.add(bank)
    db.session.flush()
    return bank, True


def _mcq_counts(bank_id):
    return dict(
        db.session.query(Question.difficulty, func.count(Question.id))
        .filter_by(topic_bank_id=bank_id, q_type="mcq")
        .group_by(Question.difficulty)
        .all()
    )


def plan_generation_jobs(bank):
    """Queue only the missing MCQ difficulty targets in chunks of at most 20."""
    maximum = min(20, int(current_app.config.get("GEMINI_MAX_QUESTIONS_PER_CHUNK", 20)))
    counts = _mcq_counts(bank.id)
    outstanding = dict(
        db.session.query(GenerationJob.difficulty, func.coalesce(func.sum(
            GenerationJob.requested_count - GenerationJob.saved_count
        ), 0))
        .filter(
            GenerationJob.topic_bank_id == bank.id,
            GenerationJob.status.in_(["queued", "running", "paused", "failed"]),
        )
        .group_by(GenerationJob.difficulty)
        .all()
    )
    chunk_no = (db.session.query(func.max(GenerationJob.chunk_no))
                .filter_by(topic_bank_id=bank.id).scalar() or 0) + 1
    for difficulty in (1, 2, 3):
        remaining = max(
            0,
            DIFFICULTY_TARGETS[difficulty]
            - counts.get(difficulty, 0)
            - int(outstanding.get(difficulty, 0)),
        )
        while remaining:
            requested = min(maximum, remaining)
            db.session.add(
                GenerationJob(
                    topic_bank_id=bank.id,
                    chunk_no=chunk_no,
                    type_group="mcq",
                    difficulty=difficulty,
                    requested_count=requested,
                    status="queued",
                )
            )
            chunk_no += 1
            remaining -= requested


def normalize_question_text(question_text):
    normalized = unicodedata.normalize("NFKC", question_text).casefold()
    tokens = re.findall(r"[\w]+", normalized, flags=re.UNICODE)
    return " ".join(tokens)


def question_content_hash(question_text):
    normalized = normalize_question_text(question_text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _is_near_duplicate(left, right):
    left = normalize_question_text(left)
    right = normalize_question_text(right)
    if not left or not right:
        return False
    return SequenceMatcher(None, left, right, autojunk=False).ratio() >= NEAR_DUPLICATE_THRESHOLD


def validate_question(item, type_group="mcq", difficulty=None):
    if type_group != "mcq":
        raise QuestionValidationError("Only MCQ question banks are supported.")
    if not isinstance(item, dict):
        raise QuestionValidationError("Question must be an object.")
    if item.get("q_type") != "mcq":
        raise QuestionValidationError("Question type must be mcq.")
    item_difficulty = item.get("difficulty")
    if item_difficulty not in (1, 2, 3):
        raise QuestionValidationError("Difficulty must be Easy, Moderate, or Hard.")
    if difficulty is not None and item_difficulty != difficulty:
        raise QuestionValidationError("Question difficulty does not match the chunk.")

    text = item.get("question_text")
    explanation = item.get("explanation")
    hint = item.get("hint")
    story = item.get("story")
    if not isinstance(text, str) or not text.strip():
        raise QuestionValidationError("Question text is required.")
    if not isinstance(story, str) or not story.strip():
        raise QuestionValidationError("Interview MCQs require a scenario story.")
    if not isinstance(explanation, str) or not explanation.strip():
        raise QuestionValidationError("An explanation is required.")
    if not isinstance(hint, str) or not hint.strip():
        raise QuestionValidationError("A stored hint is required.")
    options = item.get("options")
    if not isinstance(options, dict) or set(options) != set("ABCD"):
        raise QuestionValidationError("Exactly four A-D options are required.")
    if any(not isinstance(options[key], str) or not options[key].strip() for key in "ABCD"):
        raise QuestionValidationError("All A-D options must be non-empty text.")
    if len({options[key].strip().casefold() for key in "ABCD"}) != 4:
        raise QuestionValidationError("Answer options must be distinct.")
    if item.get("correct_option") not in set("ABCD"):
        raise QuestionValidationError("Exactly one correct option A-D is required.")
    if item.get("visual_type", "none") not in {
        "none", "data_structure", "diagram", "chart", "table", "gantt", "memory_blocks"
    }:
        raise QuestionValidationError("Visual type is not supported.")
    if not isinstance(item.get("visual_data", {}), dict):
        raise QuestionValidationError("visual_data must be a JSON object.")
    return item


def _store_question(bank, item, digest=None, seen_texts=None):
    digest = digest or question_content_hash(item["question_text"])
    exists = Question.query.filter_by(topic_bank_id=bank.id, content_hash=digest).first()
    if exists:
        return False, "exact_duplicate"

    comparison_texts = seen_texts if seen_texts is not None else [
        row[0] for row in Question.query.with_entities(Question.question_text).filter_by(
            topic_bank_id=bank.id, q_type="mcq"
        ).all()
    ]
    if any(_is_near_duplicate(item["question_text"], prior) for prior in comparison_texts):
        return False, "near_duplicate"

    options = item["options"]
    db.session.add(
        Question(
            topic_bank_id=bank.id,
            q_type="mcq",
            difficulty=item["difficulty"],
            story=item.get("story"),
            question_text=item["question_text"].strip(),
            options=options,
            correct_option=item["correct_option"],
            explanation=item["explanation"].strip(),
            hint=item["hint"].strip(),
            visual_type=item.get("visual_type", "none"),
            visual_data=item.get("visual_data", {}),
            is_complex=bool(item.get("is_complex")),
            time_limit_sec=current_app.config[
                "COMPLEX_TIME_LIMIT_SECONDS" if item.get("is_complex") else "MCQ_TIME_LIMIT_SECONDS"
            ],
            content_hash=digest,
        )
    )
    comparison_texts.append(item["question_text"])
    return True, None


def _append_job_log(job, message):
    lines = [line for line in (job.error or "").splitlines() if line]
    lines.append(message[:500])
    job.error = "\n".join(lines)[-8000:]


def _count_mcqs(bank_id):
    return Question.query.filter_by(topic_bank_id=bank_id, q_type="mcq").count()


def topic_bank_display_status(bank):
    """Report fresh work as preparing and expired work as paused/retryable."""
    rows = (
        db.session.query(TopicBank.status, GenerationJob.status, GenerationJob.started_at)
        .outerjoin(GenerationJob, GenerationJob.topic_bank_id == TopicBank.id)
        .filter(TopicBank.id == bank.id)
        .all()
    )
    bank_status = rows[0][0]
    job_statuses = {job_status for _bank_status, job_status, _started_at in rows if job_status}
    stale_before = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        seconds=generation_job_lease_seconds()
    )
    running_jobs = [
        started_at for _bank_status, job_status, started_at in rows
        if job_status == "running"
    ]
    if any(started_at is not None and started_at >= stale_before for started_at in running_jobs):
        return "generating"
    if running_jobs:
        return "paused"
    if bank_status == "paused" or "paused" in job_statuses:
        return "paused"
    if bank_status == "failed" or "failed" in job_statuses:
        return "failed"
    if bank_status in {"ready", "generating"}:
        return bank_status
    return "pending"


def _pause_job(bank, job, reason, detail):
    job.status = "paused"
    job.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
    _append_job_log(job, f"Paused ({reason}): {detail}")
    bank.status = "paused"
    bank.last_error = detail
    db.session.commit()


def process_generation_jobs(app, topic_bank_id, user_id=None):
    """Serialize a topic bank across backend processes before resuming its jobs."""
    with app.app_context():
        if db.engine.dialect.name != "mysql":
            return _process_generation_jobs_with_bank_lock(app, topic_bank_id, user_id)

        lock_name = f"skillquest_bank_{topic_bank_id}"
        lock_connection = db.engine.connect()
        acquired = False
        try:
            acquired = lock_connection.execute(
                text("SELECT GET_LOCK(:lock_name, 0)"), {"lock_name": lock_name}
            ).scalar() == 1
            if not acquired:
                return "generating"
            return _process_generation_jobs_with_bank_lock(app, topic_bank_id, user_id)
        finally:
            if acquired:
                try:
                    lock_connection.execute(
                        text("SELECT RELEASE_LOCK(:lock_name)"),
                        {"lock_name": lock_name},
                    ).scalar()
                    lock_connection.commit()
                except Exception:
                    lock_connection.rollback()
            lock_connection.close()


def _process_generation_jobs_with_bank_lock(app, topic_bank_id, user_id=None):
    """Resume a bank's durable jobs, preserving each committed batch."""
    with app.app_context():
        bank = db.session.get(TopicBank, topic_bank_id)
        if bank is None:
            return "missing"
        if bank.status == "ready" and _count_mcqs(bank.id) >= bank.target_count:
            return "ready"

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        lease_seconds = generation_job_lease_seconds()
        stale_before = now - timedelta(seconds=lease_seconds)
        for interrupted_job in GenerationJob.query.filter_by(
            topic_bank_id=bank.id, status="running"
        ).all():
            if interrupted_job.started_at is None or interrupted_job.started_at < stale_before:
                interrupted_job.status = "queued"
                interrupted_job.started_at = None
        bank.status = "generating"
        bank.last_error = None
        db.session.commit()

        while True:
            job = (
                GenerationJob.query.filter_by(topic_bank_id=bank.id, status="queued")
                .order_by(GenerationJob.chunk_no.asc()).first()
            )
            if job is None:
                break
            already_saved = _count_mcqs(bank.id)
            remaining_target = max(0, bank.target_count - already_saved)
            if remaining_target == 0:
                db.session.execute(
                    update(GenerationJob)
                    .where(GenerationJob.id == job.id, GenerationJob.status == "queued")
                    .values(status="done", saved_count=0, finished_at=now)
                )
                db.session.commit()
                continue

            requested_count = min(job.requested_count, remaining_target, 20)
            claim_result = db.session.execute(
                update(GenerationJob)
                .where(GenerationJob.id == job.id, GenerationJob.status == "queued")
                .values(
                    status="running",
                    started_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    finished_at=None,
                    requested_count=requested_count,
                )
            )
            db.session.commit()
            if claim_result.rowcount != 1:
                continue
            job = db.session.get(GenerationJob, job.id)
            try:
                generation_args = (
                    bank.category or "Technical interviews",
                    bank.name,
                    "mcq",
                    job.difficulty,
                    requested_count,
                    bank.language,
                )
                result = generate_question_chunk(
                    *generation_args,
                    user_id=user_id,
                    generation_job_id=job.id,
                )
                questions = result.get("questions") if isinstance(result, dict) else None
                if not isinstance(questions, list):
                    raise QuestionValidationError("The response did not contain a question list.")

                saved = 0
                invalid = 0
                exact_duplicates = 0
                near_duplicates = 0
                seen_texts = [row[0] for row in Question.query.with_entities(
                    Question.question_text
                ).filter_by(topic_bank_id=bank.id, q_type="mcq").all()]
                current_count = _count_mcqs(bank.id)
                for item in questions:
                    if saved >= requested_count or current_count + saved >= bank.target_count:
                        break
                    try:
                        validated = validate_question(item, "mcq", job.difficulty)
                    except QuestionValidationError as error:
                        invalid += 1
                        _append_job_log(job, f"Rejected invalid question: {error}")
                        continue
                    stored, rejection = _store_question(bank, validated, seen_texts=seen_texts)
                    if stored:
                        saved += 1
                    elif rejection == "exact_duplicate":
                        exact_duplicates += 1
                    elif rejection == "near_duplicate":
                        near_duplicates += 1

                if exact_duplicates:
                    _append_job_log(job, f"Rejected {exact_duplicates} exact duplicate question(s).")
                if near_duplicates:
                    _append_job_log(job, f"Rejected {near_duplicates} near-duplicate question(s).")
                job.saved_count = saved
                job.status = "done"
                job.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                bank.generated_count = _count_mcqs(bank.id)
                if saved < requested_count and not job.is_top_up:
                    next_chunk = (db.session.query(func.max(GenerationJob.chunk_no))
                                  .filter_by(topic_bank_id=bank.id).scalar() or 0) + 1
                    remaining_target = max(0, bank.target_count - bank.generated_count)
                    top_up_count = min(requested_count - saved, remaining_target)
                    if top_up_count:
                        db.session.add(GenerationJob(
                            topic_bank_id=bank.id,
                            chunk_no=next_chunk,
                            type_group="mcq",
                            difficulty=job.difficulty,
                            requested_count=top_up_count,
                            status="queued",
                            is_top_up=True,
                        ))
                db.session.commit()
            except (GeminiBudgetExceeded, GeminiRateLimited, GeminiConcurrencyLimit) as error:
                db.session.rollback()
                bank = db.session.get(TopicBank, topic_bank_id)
                job = db.session.get(GenerationJob, job.id)
                reason = (
                    "daily_budget" if isinstance(error, GeminiBudgetExceeded)
                    else "provider_rate_limit" if isinstance(error, GeminiRateLimited)
                    else "concurrency_limit"
                )
                _pause_job(bank, job, reason, str(error))
                return "paused"
            except GeminiNotConfigured:
                db.session.rollback()
                bank = db.session.get(TopicBank, topic_bank_id)
                job = db.session.get(GenerationJob, job.id)
                job.status = "failed"
                job.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                _append_job_log(job, "Generation failed: Gemini is not configured.")
                bank.status = "failed"
                bank.last_error = "Gemini is not configured."
                db.session.commit()
                return "failed"
            except GeminiResponseError as error:
                db.session.rollback()
                bank = db.session.get(TopicBank, topic_bank_id)
                job = db.session.get(GenerationJob, job.id)
                _pause_job(bank, job, "provider_error", str(error))
                return "paused"
            except Exception as error:
                db.session.rollback()
                bank = db.session.get(TopicBank, topic_bank_id)
                job = db.session.get(GenerationJob, job.id)
                job.status = "failed"
                job.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                job.retry_count += 1
                _append_job_log(job, f"Generation failed: {type(error).__name__}.")
                bank.status = "failed"
                bank.last_error = "Question generation failed; see generation job status."
                db.session.commit()
                return "failed"

        bank = db.session.get(TopicBank, topic_bank_id)
        remaining = GenerationJob.query.filter(
            GenerationJob.topic_bank_id == bank.id,
            GenerationJob.status.in_(["queued", "running", "failed", "paused"]),
        ).count()
        bank.generated_count = _count_mcqs(bank.id)
        if remaining == 0 and bank.generated_count >= bank.target_count:
            bank.status = "ready"
            bank.last_error = None
        elif remaining == 0:
            bank.status = "failed"
            bank.last_error = "Question bank is incomplete; retry generation to request only missing questions."
        db.session.commit()
        return bank.status
