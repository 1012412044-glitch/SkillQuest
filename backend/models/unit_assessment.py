from sqlalchemy import CheckConstraint, Index, func
from sqlalchemy.orm import relationship

from extensions import db


class UnitAssessment(db.Model):
    """One student's combined two-set assessment for a unit."""

    __tablename__ = "unit_assessments"
    __table_args__ = (
        CheckConstraint("question_count = 50", name="ck_unit_assessment_question_count"),
        CheckConstraint(
            "correct_count >= 0 AND correct_count <= question_count",
            name="ck_unit_assessment_correct_count",
        ),
        Index("ix_unit_assessments_user_unit_status", "user_id", "unit_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("units.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(
        db.Enum("in_progress", "passed", "failed", "abandoned", name="unit_assessment_status"),
        nullable=False,
        default="in_progress",
        server_default="in_progress",
    )
    question_count = db.Column(db.Integer, nullable=False, default=50, server_default="50")
    correct_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    score_pct = db.Column(db.Float, nullable=False, default=0, server_default="0")
    practice_bank_ids = db.Column(db.JSON, nullable=True)
    hint_xp_spent = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    xp_earned = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    started_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())
    finished_at = db.Column(db.DateTime, nullable=True)

    user = relationship("User", back_populates="unit_assessments")
    unit = relationship("Unit", back_populates="assessments")
    runs = relationship("LevelRun", back_populates="assessment", order_by="LevelRun.set_number")
