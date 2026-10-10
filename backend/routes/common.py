from flask import jsonify
from flask_jwt_extended import get_jwt_identity

from extensions import db
from models import User


def response(data, message, status=200, success=True):
    return jsonify({"success": success, "data": data, "message": message}), status


def current_student():
    """Resolve a valid student from the token; never trust a role sent by React."""
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, response(None, "The authentication token is invalid.", 401, False)

    user = db.session.get(User, user_id)
    if user is None:
        return None, response(None, "The account for this session no longer exists.", 401, False)
    if user.role != "student":
        return None, response(None, "This endpoint is available to students only.", 403, False)
    return user, None


def current_teacher():
    """Resolve a valid teacher account for class-level reporting routes."""
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, response(None, "The authentication token is invalid.", 401, False)

    user = db.session.get(User, user_id)
    if user is None:
        return None, response(None, "The account for this session no longer exists.", 401, False)
    if user.role != "teacher":
        return None, response(None, "This endpoint is available to teachers only.", 403, False)
    return user, None
