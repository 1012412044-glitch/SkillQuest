from flask import Blueprint
from flask_jwt_extended import jwt_required

from extensions import db
from models import Question, Subject, Syllabus, Topic, Unit
from routes.common import current_student, response
from services.gameplay_service import unseen_question_count
from services.bank_service import topic_bank_display_status
from services.level_service import (
    assessment_state_for_level,
    level_unlock_state,
    quiz_label,
    set_label,
    unit_has_passed,
    unit_learning_status,
)
from services.revision_service import answer_counts_by_topic, incorrect_question_counts_by_topic, is_needs_revision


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
            Syllabus.subject_id == subject.id,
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


@subjects_bp.get("/units/<int:unit_id>")
@jwt_required()
def get_student_unit(unit_id):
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
    return response(_unit_data(student.id, unit), "Unit loaded successfully.")


def _unit_data(user_id, unit):
    levels = sorted(
        (level for level in unit.levels if level.level_no in (1, 2)),
        key=lambda item: item.level_no,
    )
    unit_complete = unit_has_passed(user_id, unit.id)
    wrong_counts = incorrect_question_counts_by_topic(
        user_id,
        (topic.topic_bank_id for topic in unit.topics),
        subject_id=unit.syllabus.subject_id,
    )
    answer_counts = answer_counts_by_topic(user_id, (topic.topic_bank_id for topic in unit.topics), subject_id=unit.syllabus.subject_id)
    topics = []
    for topic in unit.topics:
        bank = topic.topic_bank
        bank_status = topic_bank_display_status(bank)
        topics.append({
            "id": topic.id,
            "name": topic.name,
            "topic_bank_id": topic.topic_bank_id,
            "bank_status": bank_status,
            "bank_status_message": bank.last_error if bank_status == "paused" else None,
            "generated_count": bank.generated_count,
            "target_count": bank.target_count,
            "question_count": Question.query.filter_by(topic_bank_id=topic.topic_bank_id, q_type="mcq").count(),
            "incorrect_distinct_questions": wrong_counts.get(topic.topic_bank_id, 0),
            "needs_revision": is_needs_revision(answer_counts.get(topic.topic_bank_id, {}).get("answered", 0), answer_counts.get(topic.topic_bank_id, {}).get("correct", 0)),
        })

    result = {
        "id": unit.id,
        "syllabus_id": unit.syllabus_id,
        "subject_id": unit.syllabus.subject_id,
        "unit_no": unit.unit_no,
        "title": unit.title,
        "has_coding": unit.has_coding,
        "unit_complete": unit_complete,
        "unit_status": unit_learning_status(user_id, unit, levels),
        "topics": topics,
        "levels": [],
    }

    for level in levels:
        unlocked, progress = level_unlock_state(user_id, level)
        state = assessment_state_for_level(user_id, level)
        level_data = level.to_dict(
            progress=progress,
            available_questions=unseen_question_count(level, user_id),
        )
        level_data["status"] = state
        level_data["set_number"] = level.level_no
        level_data["set_label"] = set_label(level.level_no)
        level_data["required_question_count"] = 50 if level.level_no == 1 and state == "unlocked" else 25
        result["levels"].append(level_data)
    return result
