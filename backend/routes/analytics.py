from datetime import date, datetime, time, timedelta, timezone

from flask import Blueprint, current_app, request
from flask_jwt_extended import jwt_required
from sqlalchemy import func

from extensions import db
from models import LlmCallLog, Subject
from routes.common import current_student, current_teacher, response
from services.revision_service import teacher_needs_revision_rows
from services.student_analytics_service import student_analytics_overview
from services.teacher_analytics_service import teacher_analytics_overview


analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.get("/teacher/llm-usage")
@jwt_required()
def teacher_llm_usage():
    teacher, error = current_teacher()
    if error:
        return error
    today = datetime.now(timezone.utc).date()
    try:
        start_day = date.fromisoformat(request.args.get("start_date", today.isoformat()))
        end_day = date.fromisoformat(request.args.get("end_date", today.isoformat()))
    except ValueError:
        return response(None, "Dates must use YYYY-MM-DD format.", 400, False)
    if end_day < start_day or (end_day - start_day).days > 89:
        return response(None, "Choose a valid date range of at most 90 days.", 400, False)
    start = datetime.combine(start_day, time.min, tzinfo=timezone.utc).replace(tzinfo=None)
    end = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=timezone.utc).replace(tzinfo=None)
    rows = LlmCallLog.query.filter(
        LlmCallLog.created_at >= start, LlmCallLog.created_at < end
    ).order_by(LlmCallLog.created_at.asc()).all()
    by_model = {}
    by_feature = {}
    errors = {}
    quality = {"exact": 0, "estimated": 0, "unavailable": 0}
    for row in rows:
        for bucket, key in ((by_model, row.model or "unknown"), (by_feature, row.purpose)):
            values = bucket.setdefault(key, {"attempts": 0, "successful": 0, "failed": 0,
                "input_tokens": 0, "estimated_input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "retries": 0})
            values["attempts"] += 1
            values["successful" if row.ok else "failed"] += 1
            values["input_tokens"] += row.prompt_tokens or 0
            values["estimated_input_tokens"] += row.estimated_input_tokens or 0
            values["output_tokens"] += row.output_tokens or 0
            values["total_tokens"] += row.total_tokens or 0
            values["retries"] += bool(row.is_retry)
        quality[row.usage_quality] = quality.get(row.usage_quality, 0) + 1
        if not row.ok:
            code = str(row.provider_error_code or row.http_status or row.error or "unknown")
            errors[code] = errors.get(code, 0) + 1
    requests_budget = max(0, int(current_app.config.get("LLM_DAILY_REQUEST_BUDGET", 15)))
    tokens_budget = max(0, int(current_app.config.get("LLM_DAILY_TOKEN_BUDGET", 0)))
    today_start = datetime.combine(today, time.min, tzinfo=timezone.utc).replace(tzinfo=None)
    tomorrow = today_start + timedelta(days=1)
    todays = LlmCallLog.query.filter(
        LlmCallLog.created_at >= today_start, LlmCallLog.created_at < tomorrow
    )
    today_request_count = todays.count()
    used_tokens = db.session.query(func.coalesce(func.sum(LlmCallLog.reserved_tokens), 0)).filter(
        LlmCallLog.created_at >= today_start, LlmCallLog.created_at < tomorrow
    ).scalar() or 0
    payload = {
        "timezone": "UTC", "start_date": start_day.isoformat(), "end_date": end_day.isoformat(),
        "total_attempts": len(rows), "successful_attempts": sum(bool(row.ok) for row in rows),
        "failed_attempts": sum(not row.ok for row in rows), "retry_count": sum(bool(row.is_retry) for row in rows),
        "input_tokens": sum(row.prompt_tokens or 0 for row in rows),
        "estimated_input_tokens": sum(row.estimated_input_tokens or 0 for row in rows),
        "output_tokens": sum(row.output_tokens or 0 for row in rows),
        "total_tokens": sum(row.total_tokens or 0 for row in rows),
        "usage_quality_counts": quality, "by_model": by_model, "by_feature": by_feature,
        "error_counts": errors,
        "today_budget": {
            "requests": requests_budget or None,
            "requests_remaining": max(0, requests_budget - today_request_count) if requests_budget else None,
            "tokens": tokens_budget or None,
            "reserved_tokens_used": used_tokens,
            "tokens_remaining": max(0, tokens_budget - used_tokens) if tokens_budget else None,
        },
    }
    return response(payload, "Application-side Gemini usage loaded successfully.")


def _requested_subject_id(required=False):
    raw_subject_id = request.args.get("subject_id")
    if raw_subject_id is None or not raw_subject_id.strip():
        if required:
            return None, response(None, "Choose a subject before loading detailed analytics.", 400, False)
        return None, None
    try:
        subject_id = int(raw_subject_id)
    except (TypeError, ValueError):
        return None, response(None, "Subject ID must be a valid integer.", 400, False)
    subject = Subject.query.filter_by(id=subject_id).first()
    if subject is not None:
        return subject.id, None
    return None, response(None, "Subject not found.", 404, False)


@analytics_bp.get("/student")
@analytics_bp.get("/student/summary")
@jwt_required()
def student_overview():
    student, error = current_student()
    if error:
        return error
    subject_id, error = _requested_subject_id()
    if error:
        return error
    return response(
        student_analytics_overview(student.id, subject_id),
        "Your learning analytics loaded successfully.",
    )


@analytics_bp.get("/teacher/subjects")
@jwt_required()
def teacher_subjects():
    teacher, error = current_teacher()
    if error:
        return error
    return response(
        [
            {"id": subject.id, "code": subject.code, "name": subject.name}
            for subject in Subject.query.order_by(Subject.id.asc()).all()
        ],
        "Analytics subjects loaded successfully.",
    )


@analytics_bp.get("/teacher/overview")
@jwt_required()
def teacher_overview():
    teacher, error = current_teacher()
    if error:
        return error
    subject_id, error = _requested_subject_id(required=True)
    if error:
        return error
    return response(
        teacher_analytics_overview(subject_id),
        "Teacher analytics loaded successfully.",
    )


@analytics_bp.get("/teacher/needs-revision")
@jwt_required()
def teacher_needs_revision():
    teacher, error = current_teacher()
    if error:
        return error
    subject_id, error = _requested_subject_id(required=True)
    if error:
        return error
    return response(
        teacher_needs_revision_rows(subject_id),
        "Needs Revision subtopics loaded successfully.",
    )
