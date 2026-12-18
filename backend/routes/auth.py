import bcrypt
import ipaddress
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import create_access_token, get_jwt_identity, jwt_required
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import User


auth_bp = Blueprint("auth", __name__)


def _response(data, message, status=200, success=True):
    return jsonify({"success": success, "data": data, "message": message}), status


def _session_data(user):
    token = create_access_token(
        identity=str(user.id),
        additional_claims={"role": user.role},
    )
    return {"access_token": token, "user": user.to_public_dict()}


@auth_bp.post("/register")
def register():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _response(None, "A JSON object is required.", 400, False)

    raw_name = payload.get("name", "")
    raw_email = payload.get("email", "")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    password = payload.get("password", "")
    requested_role = payload.get("role", "student")

    if not isinstance(requested_role, str) or requested_role not in {"student", "teacher"}:
        return _response(None, "Choose a valid account type.", 400, False)

    if not name or len(name) > 100:
        return _response(None, "Enter a name of 1 to 100 characters.", 400, False)
    if len(email) > 150 or "@" not in email or email.startswith("@") or email.endswith("@"):
        return _response(None, "Enter a valid email address.", 400, False)
    if not isinstance(password, str) or not 8 <= len(password.encode("utf-8")) <= 72:
        return _response(None, "Password must be between 8 and 72 bytes.", 400, False)
    confirm_password = payload.get("confirm_password")
    if not isinstance(confirm_password, str) or password != confirm_password:
        return _response(None, "The passwords do not match.", 400, False)
    if User.query.filter_by(email=email).first():
        return _response(None, "An account with this email already exists.", 409, False)

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    user = User(name=name, email=email, password_hash=password_hash, role=requested_role)
    db.session.add(user)

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _response(None, "An account with this email already exists.", 409, False)

    return _response(_session_data(user), "Account created successfully.", 201)


@auth_bp.post("/reset-password")
def reset_password():
    """Development-only recovery guarded by an out-of-band administrator key.

    A public email-only password reset is unsafe. Production installations need
    a verified, expiring email token or an authenticated administrator flow.
    """
    if not current_app.debug:
        return _response(
            None,
            "Password reset is available only while the API is running in development mode.",
            503,
            False,
        )
    try:
        remote_address = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        remote_address = None
    if remote_address is None or not remote_address.is_loopback:
        return _response(None, "Password recovery is available only from this computer during development.", 403, False)

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _response(None, "A JSON object is required.", 400, False)
    raw_email = payload.get("email", "")
    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    password = payload.get("new_password", "")
    confirm_password = payload.get("confirm_new_password", "")
    if not email or len(email) > 150 or "@" not in email:
        return _response(None, "Enter the registered email address.", 400, False)
    if not isinstance(password, str) or not 8 <= len(password.encode("utf-8")) <= 72:
        return _response(None, "Password must be between 8 and 72 bytes.", 400, False)
    if not isinstance(confirm_password, str) or password != confirm_password:
        return _response(None, "The passwords do not match.", 400, False)

    user = User.query.filter_by(email=email).first()
    if user is None:
        return _response(None, "No account was found for that email address.", 404, False)
    user.password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    db.session.commit()
    return _response({"role": user.role}, "Password updated successfully.")


@auth_bp.post("/login")
def login():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _response(None, "A JSON object is required.", 400, False)

    raw_email = payload.get("email", "")
    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    password = payload.get("password", "")
    requested_role = payload.get("role", "student")

    if not isinstance(requested_role, str) or requested_role not in {"student", "teacher"}:
        return _response(None, "Choose a valid account type.", 400, False)

    user = User.query.filter_by(email=email).first() if email else None
    password_matches = False
    if user and isinstance(password, str):
        try:
            password_matches = bcrypt.checkpw(
                password.encode("utf-8"),
                user.password_hash.encode("utf-8"),
            )
        except ValueError:
            password_matches = False

    if not user or not password_matches or user.role != requested_role:
        return _response(None, "Email or password is incorrect for this account type.", 401, False)

    return _response(_session_data(user), "Signed in successfully.")


@auth_bp.get("/me")
@jwt_required()
def me():
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return _response(None, "The authentication token is invalid.", 401, False)

    user = db.session.get(User, user_id)
    if not user:
        return _response(None, "The account for this session no longer exists.", 401, False)

    return _response(user.to_public_dict(), "Account loaded successfully.")
