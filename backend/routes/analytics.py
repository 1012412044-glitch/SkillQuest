from flask import Blueprint
from flask_jwt_extended import jwt_required

from routes.common import current_student, current_teacher, response
from services.revision_service import teacher_needs_revision_rows
from services.student_analytics_service import student_analytics_overview
from services.teacher_analytics_service import teacher_analytics_overview


analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.get("/student")
@analytics_bp.get("/student/summary")
@jwt_required()
def student_overview():
    student, error = current_student()
    if error:
        return error
    return response(
        student_analytics_overview(student.id),
        "Your learning analytics loaded successfully.",
    )


@analytics_bp.get("/teacher/overview")
@jwt_required()
def teacher_overview():
    teacher, error = current_teacher()
    if error:
        return error
    return response(
        teacher_analytics_overview(),
        "Teacher analytics loaded successfully.",
    )


@analytics_bp.get("/teacher/needs-revision")
@jwt_required()
def teacher_needs_revision():
    teacher, error = current_teacher()
    if error:
        return error
    return response(
        teacher_needs_revision_rows(),
        "Needs Revision subtopics loaded successfully.",
    )
