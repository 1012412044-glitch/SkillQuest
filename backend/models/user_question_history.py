from sqlalchemy import UniqueConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class UserQuestionHistory(db.Model):
    __tablename__ = "user_question_history"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "question_id",
            name="uq_user_question",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    question_id = db.Column(
        db.Integer,
        db.ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    run_id = db.Column(
        db.Integer,
        db.ForeignKey("level_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    seen_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )
    answered_at = db.Column(db.DateTime, nullable=True)

    user = relationship("User")
    question = relationship("Question")
    run = relationship("LevelRun")
