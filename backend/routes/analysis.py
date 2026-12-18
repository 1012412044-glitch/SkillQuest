from flask import Blueprint, current_app
from flask_jwt_extended import jwt_required
from datetime import datetime, timezone
from threading import Thread
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import Level, Question, Subject, Syllabus, Topic, Unit
from routes.common import current_student, response
from services.bank_service import get_or_create_topic_bank, plan_generation_jobs, topic_bank_display_status
from services.level_service import create_levels_for_unit, set_label
from services.revision_service import answer_counts_by_topic, incorrect_question_counts_by_topic, is_needs_revision
from services.llm_service import (
    GeminiBudgetExceeded,
    GeminiConcurrencyLimit,
    GeminiInputTooLarge,
    GeminiNotConfigured,
    GeminiRateLimited,
    GeminiResponseError,
    extract_syllabus_structure,
    safe_exception_detail,
)
from services.analysis_status import recover_stale_analysis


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


def _mark_analysis_failed(syllabus_id, user_id, category):
    """Persist a retryable terminal state without exposing provider details to students."""
    db.session.rollback()
    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=user_id).first()
    if syllabus is None:
        return None
    syllabus.analysis_status = "failed"
    syllabus.analysis_error = category
    try:
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        current_app.logger.error(
            "Could not save failed analysis status category=database_status_update_failure syllabus_id=%s exception=%s detail=%s",
            syllabus_id, type(error).__name__, safe_exception_detail(error),
        )
        return None
    return syllabus


def _units_payload(syllabus):
    units = []
    for unit in sorted(syllabus.units, key=lambda item: (item.unit_no, item.id)):
        topics = []
        wrong_counts = incorrect_question_counts_by_topic(
            syllabus.user_id,
            (topic.topic_bank_id for topic in unit.topics),
            subject_id=syllabus.subject_id,
        )
        answer_counts = answer_counts_by_topic(syllabus.user_id, (topic.topic_bank_id for topic in unit.topics), subject_id=syllabus.subject_id)
        for topic in unit.topics:
            bank = topic.topic_bank
            bank_status = topic_bank_display_status(bank)
            topics.append(
                {
                    "id": topic.id,
                    "name": topic.name,
                    "topic_bank_id": bank.id,
                    "bank_status": bank_status,
                    "bank_status_message": bank.last_error if bank_status == "paused" else None,
                    "generated_count": bank.generated_count,
                    "target_count": bank.target_count,
                    "question_count": Question.query.filter_by(topic_bank_id=bank.id, q_type="mcq").count(),
                    "incorrect_distinct_questions": wrong_counts.get(bank.id, 0),
                    "needs_revision": is_needs_revision(answer_counts.get(bank.id, {}).get("answered", 0), answer_counts.get(bank.id, {}).get("correct", 0)),
                }
            )
        levels = [
            {
                "id": level.id,
                "level_no": level.level_no,
                "level_type": "mcq",
                "set_label": set_label(level.level_no),
                "title": set_label(level.level_no),
            }
            for level in sorted((item for item in unit.levels if item.level_no in (1, 2)), key=lambda item: item.level_no)
        ]
        units.append(
            {
                "id": unit.id,
                "syllabus_id": unit.syllabus_id,
                # The syllabus selection is the authoritative subject link.
                "subject_id": syllabus.subject_id,
                "unit_no": unit.unit_no,
                "title": unit.title,
                "has_coding": unit.has_coding,
                "topics": topics,
                "levels": levels,
            }
        )
    return units


def _perform_syllabus_analysis(syllabus_id, user_id):
    """Analyze one claimed syllabus and persist its result transactionally."""
    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=user_id).first()
    if syllabus is None:
        return None, "Syllabus not found.", 404, False
    subject = db.session.get(Subject, syllabus.subject_id)
    try:
        structure = extract_syllabus_structure(
            subject.name,
            syllabus.extracted_text,
            user_id=user_id,
            syllabus_id=syllabus_id,
        )
        subject_type, language, units_data = _validate_structure(structure)
        syllabus.subject_type = subject_type
        syllabus.language = language or subject.language

        # Upsert the detected structure by stable unit number and topic name.
        # Keeping existing unit/topic rows protects assessment and learning
        # history if a prior attempt had already saved a structure.
        existing_units = {unit.unit_no: unit for unit in syllabus.units}
        for unit_data in units_data:
            unit = existing_units.get(unit_data["unit_no"])
            if unit is None:
                unit = Unit(
                    syllabus=syllabus,
                    subject_id=syllabus.subject_id,
                    subject=subject,
                    unit_no=unit_data["unit_no"],
                    title=unit_data["title"],
                    has_coding=unit_data["has_coding"],
                )
                db.session.add(unit)
                existing_units[unit.unit_no] = unit
                db.session.flush()
            else:
                unit.title = unit_data["title"]
                unit.has_coding = unit_data["has_coding"]
                unit.subject_id = syllabus.subject_id

            create_levels_for_unit(unit)

            existing_topics = {topic.name.casefold(): topic for topic in unit.topics}
            for topic_name in unit_data["topics"]:
                if topic_name.casefold() in existing_topics:
                    continue
                bank, created = get_or_create_topic_bank(
                    subject,
                    topic_name,
                    syllabus.language if unit.has_coding else None,
                    unit.has_coding,
                )
                if created:
                    plan_generation_jobs(bank)
                topic = Topic(unit=unit, name=topic_name, topic_bank=bank)
                db.session.add(topic)
                existing_topics[topic_name.casefold()] = topic

        syllabus.analysis_status = "completed"
        syllabus.analysis_error = None
        db.session.commit()
        return (
            {"analysis_status": syllabus.analysis_status, "units": _units_payload(syllabus)},
            "Syllabus units and topics were extracted and saved.",
            200,
            True,
        )
    except GeminiNotConfigured as analysis_error:
        detail = safe_exception_detail(analysis_error)
        current_app.logger.error(
            "Syllabus analysis failed category=gemini_not_configured syllabus_id=%s exception=%s detail=%s",
            syllabus_id, type(analysis_error).__name__, detail,
        )
        _mark_analysis_failed(syllabus_id, user_id, "gemini_not_configured")
        return (
            {"analysis_status": "failed", "error_code": "gemini_not_configured"},
            "AI analysis is not configured right now. Your upload is saved; please try again later.",
            503,
            False,
        )
    except GeminiInputTooLarge:
        _mark_analysis_failed(syllabus_id, user_id, "syllabus_input_too_large")
        return (
            {"analysis_status": "failed", "error_code": "syllabus_input_too_large"},
            "This syllabus is too large to analyze in one request. Use a smaller or focused syllabus document.",
            413,
            False,
        )
    except GeminiBudgetExceeded as budget_error:
        current_app.logger.warning(
            "Syllabus analysis blocked category=%s syllabus_id=%s detail=%s",
            budget_error.category, syllabus_id, safe_exception_detail(budget_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, budget_error.category)
        return (
            {"analysis_status": "failed", "error_code": budget_error.category},
            "The daily AI request limit has been reached. Your upload is saved; please retry after the limit resets.",
            429,
            False,
        )
    except GeminiConcurrencyLimit as concurrency_error:
        current_app.logger.warning(
            "Syllabus analysis blocked category=%s syllabus_id=%s detail=%s",
            concurrency_error.category, syllabus_id, safe_exception_detail(concurrency_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, concurrency_error.category)
        return (
            {"analysis_status": "failed", "error_code": concurrency_error.category},
            "Another AI task is using Gemini. Your syllabus is saved; please retry shortly.",
            503,
            False,
        )
    except GeminiRateLimited as rate_error:
        current_app.logger.warning(
            "Syllabus analysis failed category=%s syllabus_id=%s provider_status=%s retry_after_seconds=%s detail=%s",
            rate_error.category, syllabus_id, rate_error.http_status,
            rate_error.retry_after_seconds, safe_exception_detail(rate_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, rate_error.category)
        return (
            {
                "analysis_status": "failed",
                "error_code": rate_error.category,
                "retry_after_seconds": rate_error.retry_after_seconds,
            },
            "Gemini is temporarily rate-limiting requests. Your upload is saved; please retry later.",
            503,
            False,
        )
    except (GeminiResponseError, ValueError) as analysis_error:
        category = getattr(analysis_error, "category", "invalid_analysis_response")
        provider_status = getattr(analysis_error, "http_status", None)
        retry_after = getattr(analysis_error, "retry_after_seconds", None)
        current_app.logger.error(
            "Syllabus analysis failed category=%s syllabus_id=%s provider_status=%s retry_after_seconds=%s exception=%s detail=%s",
            category, syllabus_id, provider_status, retry_after,
            type(analysis_error).__name__, safe_exception_detail(analysis_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, category)
        status_code = 503 if provider_status in {500, 502, 503, 504} else 502
        return (
            {
                "analysis_status": "failed",
                "error_code": category,
                "provider_status": provider_status,
                "retry_after_seconds": retry_after,
            },
            "We couldn't analyze this syllabus. Your upload is saved, and you can retry.",
            status_code,
            False,
        )
    except SQLAlchemyError as database_error:
        db.session.rollback()
        current_app.logger.error(
            "Syllabus analysis database failure category=analysis_result_save_failure syllabus_id=%s exception=%s detail=%s",
            syllabus_id, type(database_error).__name__, safe_exception_detail(database_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, "analysis_result_save_failure")
        return (
            {"analysis_status": "failed", "error_code": "analysis_result_save_failure"},
            "Syllabus analysis could not be saved. Your upload remains available to retry.",
            500,
            False,
        )
    except Exception as analysis_error:
        db.session.rollback()
        current_app.logger.error(
            "Unexpected syllabus analysis failure category=unexpected_analysis_failure syllabus_id=%s exception=%s detail=%s",
            syllabus_id, type(analysis_error).__name__, safe_exception_detail(analysis_error),
        )
        _mark_analysis_failed(syllabus_id, user_id, "unexpected_analysis_failure")
        return (
            {"analysis_status": "failed", "error_code": "unexpected_analysis_failure"},
            "We couldn't analyze this syllabus. Your upload is saved, and you can retry.",
            502,
            False,
        )


def _run_syllabus_analysis_in_background(app, syllabus_id, user_id):
    """Run a claimed analysis in its own request-independent Flask context."""
    with app.app_context():
        _perform_syllabus_analysis(syllabus_id, user_id)


@analysis_bp.get("/syllabi/<int:syllabus_id>/units")
@jwt_required()
def list_syllabus_units(syllabus_id):
    student, error = current_student()
    if error:
        return error
    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)
    recover_stale_analysis(syllabus)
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
        current_app.logger.error(
            "Syllabus analysis unavailable category=gemini_not_configured syllabus_id=%s",
            syllabus_id,
        )
        _mark_analysis_failed(syllabus_id, student.id, "gemini_not_configured")
        return response(
            {
                "gemini_configured": False,
                "analysis_status": "failed",
                "error_code": "gemini_not_configured",
            },
            "AI analysis is not configured right now. Your upload is saved; please try again later.",
            503,
            False,
        )

    claim = db.session.execute(
        update(Syllabus)
        .where(
            Syllabus.id == syllabus.id,
            Syllabus.user_id == student.id,
            Syllabus.analysis_status.in_(("pending", "failed")),
        )
        .values(
            analysis_status="running",
            analysis_error=None,
            analysis_started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
    )
    db.session.commit()
    if claim.rowcount != 1:
        syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
        if syllabus.analysis_status == "completed":
            return response(
                {"analysis_status": syllabus.analysis_status, "units": _units_payload(syllabus)},
                "Syllabus analysis already exists; existing units and topic banks were reused.",
            )
        return response(
            {"analysis_status": syllabus.analysis_status},
            "Syllabus analysis is already in progress.", 409, False,
        )
    app = current_app._get_current_object()
    user_id = student.id
    if app.config.get("SYLLABUS_ANALYSIS_BACKGROUND", True):
        try:
            worker = Thread(
                target=_run_syllabus_analysis_in_background,
                args=(app, syllabus_id, user_id),
                name=f"syllabus-analysis-{syllabus_id}",
                daemon=True,
            )
            worker.start()
        except Exception as worker_error:
            detail = safe_exception_detail(worker_error)
            current_app.logger.error(
                "Syllabus analysis worker could not start category=analysis_worker_start_failure syllabus_id=%s exception=%s detail=%s",
                syllabus_id, type(worker_error).__name__, detail,
            )
            _mark_analysis_failed(syllabus_id, user_id, "analysis_worker_start_failure")
            return response(
                {"analysis_status": "failed", "error_code": "analysis_worker_start_failure"},
                "Analysis could not be started. Your syllabus is saved; please retry.",
                503,
                False,
            )
        return response(
            {"analysis_status": "running", "syllabus_id": syllabus_id},
            "Syllabus analysis is queued in the background. Its status will update automatically.",
            202,
        )

    data, message, status_code, success = _perform_syllabus_analysis(syllabus_id, user_id)
    return response(data, message, status_code, success)
