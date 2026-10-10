from threading import Lock, Thread

from flask import Blueprint, current_app
from flask_jwt_extended import jwt_required

from extensions import db
from models import GenerationJob, Question, Syllabus, Topic, TopicBank, Unit
from routes.common import current_student, response
from services.bank_service import plan_generation_jobs, process_generation_jobs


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

    with _worker_lock:
        if bank.id in _active_bank_workers:
            return response(_bank_data(bank), "Question bank generation is already running.", 202)
        plan_generation_jobs(bank)
        for job in GenerationJob.query.filter(
            GenerationJob.topic_bank_id == bank.id,
            GenerationJob.status.in_(["failed", "paused"]),
        ).all():
            job.status = "queued"
        db.session.commit()
        _active_bank_workers.add(bank.id)
        app = current_app._get_current_object()

        def run_worker():
            try:
                process_generation_jobs(app, bank.id)
            finally:
                with _worker_lock:
                    _active_bank_workers.discard(bank.id)

        Thread(target=run_worker, name=f"topic-bank-{bank.id}", daemon=True).start()

    return response(
        {"topic_bank_id": bank.id, "status": "generating", "gemini_configured": True},
        "Question-bank generation was queued or resumed.",
        202,
    )
