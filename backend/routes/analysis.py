from flask import Blueprint, current_app
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import Level, Question, Subject, Syllabus, Topic, Unit
from routes.common import current_student, response
from services.bank_service import get_or_create_topic_bank, plan_generation_jobs
from services.level_service import create_levels_for_unit, quiz_label
from services.revision_service import NEEDS_REVISION_THRESHOLD, incorrect_question_counts_by_topic
from services.llm_service import (
    GeminiNotConfigured,
    GeminiResponseError,
    extract_syllabus_structure,
)


analysis_bp = Blueprint("syllabus_analysis", __name__)


def _validate_structure(result):
    if not isinstance(result, dict):
        raise ValueError("Gemini returned an invalid syllabus structure.")
    subject_type = result.get("subject_type")
    language = result.get("detected_language")
    units = result.get("units")
    if subject_type not in {"coding", "theory"}:
        raise ValueError("The detected subject type was invalid.")
    if language not in {None, "python", "java", "cpp"}:
        raise ValueError("The detected language was invalid.")
    if not isinstance(units, list) or not units:
        raise ValueError("No real syllabus units were detected.")

    clean_units = []
    used_numbers = set()
    for item in units:
        if not isinstance(item, dict):
            raise ValueError("A detected unit was malformed.")
        unit_no = item.get("unit_no")
        title = item.get("title")
        topics = item.get("topics")
        if not isinstance(unit_no, int) or unit_no < 1 or unit_no in used_numbers:
            raise ValueError("Detected unit numbers must be unique positive integers.")
        if not isinstance(title, str) or not title.strip() or not isinstance(topics, list):
            raise ValueError("Each detected unit must include a title and topic list.")
        topic_names = []
        for topic_name in topics:
            if isinstance(topic_name, str) and topic_name.strip():
                normalized = topic_name.strip()
                if normalized.casefold() not in {value.casefold() for value in topic_names}:
                    topic_names.append(normalized[:255])
        if not topic_names:
            raise ValueError("Each detected unit must contain at least one real topic.")
        used_numbers.add(unit_no)
        clean_units.append(
            {
                "unit_no": unit_no,
                "title": title.strip()[:255],
                "has_coding": bool(item.get("has_coding")),
                "topics": topic_names,
            }
        )
    clean_units.sort(key=lambda item: item["unit_no"])
    return subject_type, language, clean_units


def _units_payload(syllabus):
    units = []
    for unit in sorted(syllabus.units, key=lambda item: (item.unit_no, item.id)):
        topics = []
        wrong_counts = incorrect_question_counts_by_topic(
            syllabus.user_id, (topic.topic_bank_id for topic in unit.topics)
        )
        for topic in unit.topics:
            bank = topic.topic_bank
            topics.append(
                {
                    "id": topic.id,
                    "name": topic.name,
                    "topic_bank_id": bank.id,
                    "bank_status": bank.status,
                    "bank_status_message": bank.last_error if bank.status == "paused" else None,
                    "generated_count": bank.generated_count,
                    "target_count": bank.target_count,
                    "question_count": Question.query.filter_by(topic_bank_id=bank.id, q_type="mcq").count(),
                    "incorrect_distinct_questions": wrong_counts.get(bank.id, 0),
                    "needs_revision": wrong_counts.get(bank.id, 0) >= NEEDS_REVISION_THRESHOLD,
                }
            )
        levels = [
            {
                "id": level.id,
                "level_no": level.level_no,
                "level_type": "mcq",
                "quiz_label": quiz_label(level.level_no),
                "title": quiz_label(level.level_no),
            }
            for level in sorted((item for item in unit.levels if item.level_no in (1, 2)), key=lambda item: item.level_no)
        ]
        units.append(
            {
                "id": unit.id,
                "syllabus_id": unit.syllabus_id,
                "subject_id": unit.subject_id,
                "unit_no": unit.unit_no,
                "title": unit.title,
                "has_coding": unit.has_coding,
                "topics": topics,
                "levels": levels,
            }
        )
    return units


@analysis_bp.get("/syllabi/<int:syllabus_id>/units")
@jwt_required()
def list_syllabus_units(syllabus_id):
    student, error = current_student()
    if error:
        return error
    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)
    return response(
        {
            "analysis_status": syllabus.analysis_status,
            "analysis_error": syllabus.analysis_error,
            "units": _units_payload(syllabus),
        },
        "Syllabus units loaded successfully.",
    )


@analysis_bp.post("/syllabi/<int:syllabus_id>/analyze")
@jwt_required()
def analyze_syllabus(syllabus_id):
    student, error = current_student()
    if error:
        return error
    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)
    if syllabus.status != "processed" or not (
        syllabus.extracted_text and syllabus.extracted_text.strip()
    ):
        return response(
            {
                "file_status": syllabus.status,
                "analysis_status": syllabus.analysis_status,
                "text_available": False,
            },
            "Local text extraction is not complete. Retry text extraction before starting analysis.",
            409,
            False,
        )
    if syllabus.analysis_status == "completed":
        return response(
            {"analysis_status": syllabus.analysis_status, "units": _units_payload(syllabus)},
            "Syllabus analysis already exists; existing units and topic banks were reused.",
        )
    if syllabus.analysis_status == "running":
        return response(
            {"analysis_status": syllabus.analysis_status},
            "Syllabus analysis is already in progress.",
            409,
            False,
        )
    if not current_app.config.get("GEMINI_API_KEY", "").strip():
        return response(
            {
                "gemini_configured": False,
                "analysis_status": syllabus.analysis_status,
                "text_available": True,
            },
            "Gemini configuration is pending. Set GEMINI_API_KEY in backend/.env to analyze this syllabus.",
            503,
            False,
        )

    syllabus.analysis_status = "running"
    syllabus.analysis_error = None
    db.session.commit()
    subject = db.session.get(Subject, syllabus.subject_id)
    try:
        structure = extract_syllabus_structure(subject.name, syllabus.extracted_text)
        subject_type, language, units_data = _validate_structure(structure)

        for existing_unit in list(syllabus.units):
            db.session.delete(existing_unit)
        syllabus.subject_type = subject_type
        syllabus.language = language or subject.language

        for unit_data in units_data:
            unit = Unit(
                syllabus=syllabus,
                subject=subject,
                unit_no=unit_data["unit_no"],
                title=unit_data["title"],
                has_coding=unit_data["has_coding"],
            )
            db.session.add(unit)
            db.session.flush()
            create_levels_for_unit(unit)
            for topic_name in unit_data["topics"]:
                bank, created = get_or_create_topic_bank(
                    subject,
                    topic_name,
                    syllabus.language if unit.has_coding else None,
                    unit.has_coding,
                )
                if created:
                    plan_generation_jobs(bank)
                db.session.add(Topic(unit=unit, name=topic_name, topic_bank=bank))

        syllabus.analysis_status = "completed"
        syllabus.analysis_error = None
        db.session.commit()
    except GeminiNotConfigured:
        db.session.rollback()
        return response({"gemini_configured": False}, "Gemini configuration is pending.", 503, False)
    except (GeminiResponseError, ValueError) as analysis_error:
        db.session.rollback()
        syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
        syllabus.analysis_status = "failed"
        syllabus.analysis_error = str(analysis_error)
        db.session.commit()
        return response(
            {"analysis_status": syllabus.analysis_status, "analysis_error": syllabus.analysis_error},
            "Syllabus analysis failed; no units or topics were saved.",
            502,
            False,
        )
    except SQLAlchemyError:
        db.session.rollback()
        syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
        syllabus.analysis_status = "failed"
        syllabus.analysis_error = "Database could not save the extracted structure."
        db.session.commit()
        return response(None, "Syllabus analysis could not be saved.", 500, False)

    return response(
        {
            "analysis_status": syllabus.analysis_status,
            "units": _units_payload(syllabus),
        },
        "Syllabus units and topics were extracted and saved.",
    )
