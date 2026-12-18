from threading import Lock, Thread
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, request
from flask_jwt_extended import jwt_required

from extensions import db
from models import GenerationJob, Question, Syllabus, Topic, TopicBank, Unit
from routes.common import current_student, response
from services.bank_service import (
    generation_job_lease_seconds,
    plan_generation_jobs,
    process_generation_jobs,
)
from services.level_service import unit_has_passed


topic_banks_bp = Blueprint("topic_banks", __name__)
_worker_lock = Lock()
_active_bank_workers = set()


def _owned_topic_bank(student_id, topic_bank_id):
    return (
        TopicBank.query.join(Topic, Topic.topic_bank_id == TopicBank.id)
        .join(Unit, Unit.id == Topic.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(TopicBank.id == topic_bank_id, Syllabus.user_id == student_id)
        .first()
    )


def _bank_data(bank):
    jobs = GenerationJob.query.filter_by(topic_bank_id=bank.id).order_by(GenerationJob.chunk_no).all()
    count = Question.query.filter_by(topic_bank_id=bank.id).count()
    return {
        "id": bank.id,
        "topic_key": bank.topic_key,
        "name": bank.name,
        "status": bank.status,
        "status_message": (
            bank.last_error if bank.status == "paused" else None
        ),
        "target_count": bank.target_count,
        "generated_count": count,
        "gemini_configured": bool(current_app.config.get("GEMINI_API_KEY", "").strip()),
        "jobs": [
            {
                "id": job.id,
                "chunk_no": job.chunk_no,
                "type_group": job.type_group,
                "difficulty": job.difficulty,
                "requested_count": job.requested_count,
                "saved_count": job.saved_count,
                "status": job.status,
                "error": job.error,
            }
            for job in jobs
        ],
    }


def _queue_bank(bank, user_id=None):
    """Queue or resume one incomplete bank using the existing bounded worker."""
    if bank.status == "ready":
        return "ready"
    if not current_app.config.get("GEMINI_API_KEY", "").strip():
        return "waiting_for_setup"

    with _worker_lock:
        if bank.id in _active_bank_workers:
            return "generating"
        plan_generation_jobs(bank)
        for job in GenerationJob.query.filter(
            GenerationJob.topic_bank_id == bank.id,
            GenerationJob.status.in_(["failed", "paused"]),
        ).all():
            job.status = "queued"
        if bank.status != "ready":
            bank.status = "generating"
        db.session.commit()
        _active_bank_workers.add(bank.id)
        app = current_app._get_current_object()

        def run_worker():
            try:
                process_generation_jobs(app, bank.id, user_id=user_id)
            finally:
                with _worker_lock:
                    _active_bank_workers.discard(bank.id)

        Thread(target=run_worker, name=f"topic-bank-{bank.id}", daemon=True).start()
    return "generating"


def _queue_unit_banks(unit, user_id=None, retry_paused=False):
    topics = list(unit.topics)
    if not current_app.config.get("GEMINI_API_KEY", "").strip():
        return {
            topic.id: (
                "ready" if topic.topic_bank.status == "ready"
                else topic.topic_bank.status
                if topic.topic_bank.status in {"paused", "failed"}
                else "waiting_for_setup"
            )
            for topic in topics
        }

    queued_bank_ids = []
    states = {}
    worker = None
    stale_before = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        seconds=generation_job_lease_seconds()
    )
    with _worker_lock:
        for topic in topics:
            bank = topic.topic_bank
            if bank.status == "ready":
                states[topic.id] = "ready"
                continue
            if bank.status in {"paused", "failed"} and not retry_paused:
                # A transient provider failure must not turn every page refresh
                # into another billable request. Let the learner retry explicitly.
                states[topic.id] = bank.status
                continue
            fresh_running_job = GenerationJob.query.filter(
                GenerationJob.topic_bank_id == bank.id,
                GenerationJob.status == "running",
                GenerationJob.started_at >= stale_before,
            ).first()
            if fresh_running_job is not None:
                bank.status = "generating"
                states[topic.id] = "generating"
                continue
            if bank.id in _active_bank_workers:
                states[topic.id] = "generating" if bank.status == "generating" else "queued"
                continue
            if bank.id not in queued_bank_ids:
                plan_generation_jobs(bank)
                for job in GenerationJob.query.filter(
                    GenerationJob.topic_bank_id == bank.id,
                    GenerationJob.status.in_(["failed", "paused"]),
                ).all():
                    job.status = "queued"
                # The unit worker processes these banks sequentially. Keep
                # later banks pending until their jobs actually start.
                bank.status = "pending"
                queued_bank_ids.append(bank.id)
                _active_bank_workers.add(bank.id)
            states[topic.id] = "queued"
        db.session.commit()

        if queued_bank_ids:
            app = current_app._get_current_object()

            def run_unit_worker():
                try:
                    for index, bank_id in enumerate(queued_bank_ids):
                        outcome = process_generation_jobs(app, bank_id, user_id=user_id)
                        if outcome in {"paused", "failed", "missing"}:
                            # Leave later banks' durable jobs queued. They can
                            # resume when this unit is opened again after the
                            # provider or quota pause has cleared.
                            with app.app_context():
                                for waiting_id in queued_bank_ids[index + 1:]:
                                    waiting_bank = db.session.get(TopicBank, waiting_id)
                                    if waiting_bank and waiting_bank.status == "generating":
                                        waiting_bank.status = "pending"
                                db.session.commit()
                            break
                finally:
                    with _worker_lock:
                        _active_bank_workers.difference_update(queued_bank_ids)

            worker = Thread(
                target=run_unit_worker,
                name=f"unit-question-prep-{unit.id}",
                daemon=True,
            )
    if worker:
        try:
            worker.start()
        except Exception:
            with _worker_lock:
                _active_bank_workers.difference_update(queued_bank_ids)
            raise
    return states


@topic_banks_bp.get("/<int:topic_bank_id>")
@jwt_required()
def get_topic_bank(topic_bank_id):
    student, error = current_student()
    if error:
        return error
    bank = _owned_topic_bank(student.id, topic_bank_id)
    if bank is None:
        return response(None, "Topic bank not found.", 404, False)
    return response(_bank_data(bank), "Topic bank status loaded.")


@topic_banks_bp.post("/<int:topic_bank_id>/generate")
@jwt_required()
def start_topic_bank_generation(topic_bank_id):
    student, error = current_student()
    if error:
        return error
    bank = _owned_topic_bank(student.id, topic_bank_id)
    if bank is None:
        return response(None, "Topic bank not found.", 404, False)

    if bank.status == "ready":
        return response(_bank_data(bank), "Existing question bank reused; no Gemini call was made.")

    if not current_app.config.get("GEMINI_API_KEY", "").strip():
        return response(
            {
                "topic_bank_id": bank.id,
                "status": bank.status,
                "gemini_configured": False,
            },
            "Gemini configuration is pending. No generation job or question was created.",
            503,
            False,
        )

    generation_status = _queue_bank(bank, user_id=student.id)
    if generation_status == "generating" and bank.id in _active_bank_workers:
        return response(_bank_data(bank), "Question bank generation is already running or was queued.", 202)

    return response(
        {"topic_bank_id": bank.id, "status": "generating", "gemini_configured": True},
        "Question-bank generation was queued or resumed.",
        202,
    )


@topic_banks_bp.post("/units/<int:unit_id>/prepare")
@jwt_required()
def prepare_unit_banks(unit_id):
    """Prepare only missing banks belonging to the selected, owned unit."""
    student, error = current_student()
    if error:
        return error
    unit = (
        Unit.query.join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(Unit.id == unit_id, Syllabus.user_id == student.id)
        .first()
    )
    if unit is None:
        return response(None, "Unit not found.", 404, False)

    syllabus_units = Unit.query.filter_by(syllabus_id=unit.syllabus_id).order_by(Unit.unit_no, Unit.id).all()
    unit_index = next((index for index, item in enumerate(syllabus_units) if item.id == unit.id), -1)
    if unit_index < 0:
        return response(None, "Unit not found.", 404, False)
    if unit_index > 0 and not unit_has_passed(student.id, syllabus_units[unit_index - 1].id):
        return response(None, "Pass the previous unit assessment with at least 36 of 50 correct answers before preparing this unit.", 403, False)

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return response(None, "A JSON object is required.", 400, False)
    retry_paused = payload.get("retry_paused", False)
    if not isinstance(retry_paused, bool):
        return response(None, "retry_paused must be true or false.", 400, False)

    topic_states = _queue_unit_banks(
        unit, user_id=student.id, retry_paused=retry_paused
    )
    states = []
    for topic in unit.topics:
        bank = topic.topic_bank
        states.append({
            "topic_id": topic.id,
            "topic_name": topic.name,
            "status": topic_states[topic.id],
            "generated_count": bank.generated_count,
            "target_count": bank.target_count,
        })
    message = (
        "Question preparation is waiting for Gemini setup."
        if any(item["status"] == "waiting_for_setup" for item in states)
        else "Preparing questions for this unit."
        if any(item["status"] in {"generating", "queued"} for item in states)
        else "Some topics are paused after a provider error. Retry preparation when you are ready."
        if any(item["status"] == "paused" for item in states)
        else "Some topics need attention. Retry preparation to resume their saved jobs."
        if any(item["status"] == "failed" for item in states)
        else "This unit's saved question banks are ready."
    )
    return response(
        {"unit_id": unit.id, "topics": states},
        message,
        202,
    )
