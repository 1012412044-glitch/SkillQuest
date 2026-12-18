from sqlalchemy import UniqueConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class GenerationJob(db.Model):
    __tablename__ = "generation_jobs"
    __table_args__ = (
        UniqueConstraint("topic_bank_id", "chunk_no", name="uq_bank_generation_chunk"),
    )

    id = db.Column(db.Integer, primary_key=True)
    topic_bank_id = db.Column(
        db.Integer,
        db.ForeignKey("topic_banks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_no = db.Column(db.Integer, nullable=False)
    type_group = db.Column(db.Enum("mcq", "code", name="generation_type_group"), nullable=False)
    difficulty = db.Column(db.SmallInteger, nullable=False)
    requested_count = db.Column(db.Integer, nullable=False)
    saved_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    is_top_up = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    status = db.Column(
        db.Enum("queued", "running", "paused", "done", "failed", name="generation_job_status"),
        nullable=False,
        default="queued",
        server_default="queued",
    )
    retry_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    topic_bank = relationship("TopicBank", back_populates="generation_jobs")
