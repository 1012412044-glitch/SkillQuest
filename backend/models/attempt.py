from sqlalchemy import func
from sqlalchemy.orm import relationship

from extensions import db


class Attempt(db.Model):
    __tablename__ = "attempts"

    id = db.Column(db.Integer, primary_key=True)

    run_id = db.Column(
        db.Integer,
        db.ForeignKey("level_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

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

    question_id = db.Column(
        db.Integer,
        db.ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    seq_no = db.Column(db.Integer, nullable=False)

    served_difficulty = db.Column(db.SmallInteger, nullable=False)

    submitted_answer = db.Column(db.Text, nullable=True)

    outcome = db.Column(
        db.Enum(
            "correct",
            "wrong",
            "timeout",
            "abandoned",
            name="attempt_outcome",
        ),
        nullable=True,
    )

    is_correct = db.Column(db.Boolean, nullable=True)

    time_taken_sec = db.Column(db.Integer, nullable=True)

    hints_viewed = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    tab_switch_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    total_hidden_sec = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    total_idle_sec = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    stop_reason = db.Column(
        db.Enum(
            "bored",
            "distracted",
            "too_time_consuming",
            "unknown",
            name="attempt_stop_reason",
        ),
        nullable=True,
    )

    code_result = db.Column(db.JSON, nullable=True)

    started_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )

    submitted_at = db.Column(db.DateTime, nullable=True)

    run = relationship("LevelRun", back_populates="attempts")
    user = relationship("User")
    level = relationship("Level")
    question = relationship("Question")