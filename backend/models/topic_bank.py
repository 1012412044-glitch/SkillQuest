from sqlalchemy import func
from sqlalchemy.orm import relationship

from extensions import db


class TopicBank(db.Model):
    __tablename__ = "topic_banks"

    id = db.Column(db.Integer, primary_key=True)
    topic_key = db.Column(db.String(255), nullable=False, unique=True)
    name = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(150), nullable=True)
    language = db.Column(
        db.Enum("python", "java", "cpp", name="topic_bank_language"),
        nullable=True,
    )
    has_coding = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    status = db.Column(
        db.Enum("pending", "generating", "paused", "ready", "failed", name="topic_bank_status"),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    target_count = db.Column(db.Integer, nullable=False, default=80, server_default="80")
    generated_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    revision_notes = db.Column(db.Text, nullable=True)
    secret_clues = db.Column(db.JSON, nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    topics = relationship("Topic", back_populates="topic_bank")
    questions = relationship("Question", back_populates="topic_bank", cascade="all, delete-orphan")
    generation_jobs = relationship(
        "GenerationJob",
        back_populates="topic_bank",
        cascade="all, delete-orphan",
    )
