from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class LevelRun(db.Model):
    __tablename__ = "level_runs"
    __table_args__ = (
        CheckConstraint(
            "question_count IN (20, 25, 30, 35, 40)",
            name="ck_level_run_question_count",
        ),
        CheckConstraint(
            "set_number IS NULL OR set_number IN (1, 2)",
            name="ck_level_run_set_number",
        ),
        UniqueConstraint("assessment_id", "set_number", name="uq_assessment_set_number"),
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
    assessment_id = db.Column(
        db.Integer,
        ForeignKey("unit_assessments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    set_number = db.Column(db.SmallInteger, nullable=True)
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
    slot_plan = db.Column(db.JSON, nullable=True)
    easy_moderate_mode = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    adaptive_prompt_answer = db.Column(db.Enum("accepted", "declined", name="adaptive_prompt_answer"), nullable=True)
    xp_earned = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    started_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
    finished_at = db.Column(db.DateTime, nullable=True)

    user = relationship("User", back_populates="level_runs")
    level = relationship("Level", back_populates="runs")
    assessment = relationship("UnitAssessment", back_populates="runs")
    attempts = relationship(
    "Attempt",
    back_populates="run",
    cascade="all, delete-orphan",
)
