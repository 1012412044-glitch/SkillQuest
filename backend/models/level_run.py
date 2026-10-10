from sqlalchemy import CheckConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class LevelRun(db.Model):
    __tablename__ = "level_runs"
    __table_args__ = (
        CheckConstraint(
            "question_count IN (20, 25, 30, 35, 40)",
            name="ck_level_run_question_count",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    level_id = db.Column(
        db.Integer,
        db.ForeignKey("levels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    difficulty_mode = db.Column(
        db.Enum("beginner", "intermediate", "hard", name="run_difficulty_mode"),
        nullable=False,
    )
    question_count = db.Column(db.Integer, nullable=False)
    status = db.Column(
        db.Enum("in_progress", "passed", "failed", "abandoned", name="level_run_status"),
        nullable=False,
        default="in_progress",
        server_default="in_progress",
    )
    answered_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    correct_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    score_pct = db.Column(db.Float, nullable=False, default=0, server_default="0")
    adaptive_state = db.Column(
        db.Enum("normal", "lacking", name="adaptive_state"),
        nullable=False,
        default="normal",
        server_default="normal",
    )
    xp_earned = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    started_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
    finished_at = db.Column(db.DateTime, nullable=True)

    user = relationship("User", back_populates="level_runs")
    level = relationship("Level", back_populates="runs")
    attempts = relationship(
    "Attempt",
    back_populates="run",
    cascade="all, delete-orphan",
)