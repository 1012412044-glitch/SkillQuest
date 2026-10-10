from flask import Blueprint
from flask_jwt_extended import jwt_required

from extensions import db
from models import Question, Subject, Syllabus, Topic, Unit
from routes.common import current_student, response
from services.level_service import (
    available_question_count,
    level_unlock_state,
    quiz_label,
    unit_has_passed,
)
from services.revision_service import NEEDS_REVISION_THRESHOLD, incorrect_question_counts_by_topic


subjects_bp = Blueprint("subjects", __name__)


def _latest_syllabus(user_id, subject_id):
    syllabus = (
        Syllabus.query.filter_by(user_id=user_id, subject_id=subject_id)
        .order_by(Syllabus.uploaded_at.desc(), Syllabus.id.desc())
        .first()
    )
    return syllabus.to_dict() if syllabus else None


@subjects_bp.get("")
@jwt_required()
def list_subjects():
    student, error = current_student()
    if error:
        return error

    subjects = Subject.query.order_by(Subject.id.asc()).all()
    data = [
        subject.to_dict(_latest_syllabus(student.id, subject.id))
        for subject in subjects
    ]
    return response(data, "Subjects loaded successfully.")


@subjects_bp.get("/<int:subject_id>")
@jwt_required()
def get_subject(subject_id):
    student, error = current_student()
    if error:
        return error

    subject = db.session.get(Subject, subject_id)
    if subject is None:
        return response(None, "Subject not found.", 404, False)

    return response(
        subject.to_dict(_latest_syllabus(student.id, subject.id)),
        "Subject loaded successfully.",
    )


@subjects_bp.get("/<int:subject_id>/units")
@jwt_required()
def list_subject_units(subject_id):
    student, error = current_student()
    if error:
        return error
    subject = db.session.get(Subject, subject_id)
    if subject is None:
        return response(None, "Subject not found.", 404, False)

    units = (
        Unit.query.join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(
            Unit.subject_id == subject.id,
            Syllabus.user_id == student.id,
            Syllabus.analysis_status == "completed",
        )
        .order_by(Unit.unit_no.asc(), Unit.id.asc())
        .all()
    )
    return response(
        [_unit_data(student.id, unit) for unit in units],
        "Subject units loaded successfully.",
    )


def _unit_data(user_id, unit):
    levels = sorted(
        (level for level in unit.levels if level.level_no in (1, 2)),
        key=lambda item: item.level_no,
    )
    unit_complete = unit_has_passed(user_id, unit.id)
    wrong_counts = incorrect_question_counts_by_topic(
        user_id, (topic.topic_bank_id for topic in unit.topics)
    )
    result = {
        "id": unit.id,
        "syllabus_id": unit.syllabus_id,
        "subject_id": unit.subject_id,
        "unit_no": unit.unit_no,
        "title": unit.title,
        "has_coding": unit.has_coding,
        "unit_complete": unit_complete,
        "topics": [
            {
                "id": topic.id,
                "name": topic.name,
                "topic_bank_id": topic.topic_bank_id,
                "bank_status": topic.topic_bank.status,
                "bank_status_message": (
                    topic.topic_bank.last_error if topic.topic_bank.status == "paused" else None
                ),
                "generated_count": topic.topic_bank.generated_count,
                "target_count": topic.topic_bank.target_count,
                "question_count": Question.query.filter_by(topic_bank_id=topic.topic_bank_id, q_type="mcq").count(),
                "incorrect_distinct_questions": wrong_counts.get(topic.topic_bank_id, 0),
                "needs_revision": wrong_counts.get(topic.topic_bank_id, 0) >= NEEDS_REVISION_THRESHOLD,
            }
            for topic in unit.topics
        ],
        "levels": [],
    }

    for level in levels:
        unlocked, progress = level_unlock_state(user_id, level)
        level_data = level.to_dict(
            progress=progress,
            available_questions=available_question_count(level),
        )
        level_data["status"] = "passed" if progress and progress.status == "passed" else (
            "unlocked" if unlocked else "locked"
        )
        result["levels"].append(level_data)
    return result
