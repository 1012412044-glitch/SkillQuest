from sqlalchemy import func

from extensions import db


class LlmCallLog(db.Model):
    __tablename__ = "llm_call_log"

    id = db.Column(db.Integer, primary_key=True)
    purpose = db.Column(db.Enum("syllabus", "questions", name="llm_call_purpose"), nullable=False)
    model = db.Column(db.String(80), nullable=True)
    ok = db.Column(db.Boolean, nullable=False)
    http_status = db.Column(db.Integer, nullable=True)
    prompt_tokens = db.Column(db.Integer, nullable=True)
    output_tokens = db.Column(db.Integer, nullable=True)
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())