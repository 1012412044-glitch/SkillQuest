from sqlalchemy import func

from extensions import db


class LlmCallLog(db.Model):
    __tablename__ = "llm_call_log"

    id = db.Column(db.Integer, primary_key=True)
    purpose = db.Column(db.Enum("syllabus", "questions", name="llm_call_purpose"), nullable=False)
    model = db.Column(db.String(80), nullable=True)
    ok = db.Column(db.Boolean, nullable=False)
    http_status = db.Column(db.Integer, nullable=True)
    provider_error_code = db.Column(db.String(80), nullable=True)
    prompt_tokens = db.Column(db.Integer, nullable=True)
    input_tokens = db.Column(db.Integer, nullable=True)
    estimated_input_tokens = db.Column(db.Integer, nullable=True)
    output_tokens = db.Column(db.Integer, nullable=True)
    total_tokens = db.Column(db.Integer, nullable=True)
    reserved_tokens = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    usage_quality = db.Column(
        db.Enum("exact", "estimated", "unavailable", name="llm_usage_quality"),
        nullable=False,
        default="unavailable",
        server_default="unavailable",
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    syllabus_id = db.Column(
        db.Integer,
        db.ForeignKey("syllabi.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    generation_job_id = db.Column(
        db.Integer,
        db.ForeignKey("generation_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    attempt_no = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    retry_after_seconds = db.Column(db.Integer, nullable=True)
    is_retry = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    duration_ms = db.Column(db.Integer, nullable=True)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())


class GeminiUsageGate(db.Model):
    """One row serializes cross-process request and token budget reservations."""

    __tablename__ = "gemini_usage_gate"

    id = db.Column(db.Integer, primary_key=True)
    touched_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
