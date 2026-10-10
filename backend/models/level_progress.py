from sqlalchemy import UniqueConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class LevelProgress(db.Model):
    __tablename__ = "level_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "level_id", name="uq_user_level_progress"),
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
    status = db.Column(
        db.Enum("locked", "unlocked", "passed", name="level_progress_status"),
        nullable=False,
        default="locked",
        server_default="locked",
    )
    best_score_pct = db.Column(db.Float, nullable=False, default=0, server_default="0")
    runs_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    hint_unlocked = db.Column(db.String(500), nullable=True)
    passed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())

    user = relationship("User", back_populates="level_progress")
    level = relationship("Level", back_populates="progress")