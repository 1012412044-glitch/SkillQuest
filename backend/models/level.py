from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import relationship

from extensions import db


class Level(db.Model):
    __tablename__ = "levels"
    __table_args__ = (UniqueConstraint("unit_id", "level_no", name="uq_unit_level_no"),)

    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("units.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    level_no = db.Column(db.Integer, nullable=False)
    level_type = db.Column(db.Enum("mcq", "code", name="level_type"), nullable=False)
    title = db.Column(db.String(150), nullable=False)

    unit = relationship("Unit", back_populates="levels")
    progress = relationship("LevelProgress", back_populates="level", cascade="all, delete-orphan")
    runs = relationship("LevelRun", back_populates="level", cascade="all, delete-orphan")

    def to_dict(self, progress=None, available_questions=0):
        quiz_label = {1: "Quiz A", 2: "Quiz B"}.get(self.level_no, f"Quiz {self.level_no}")
        set_label = {1: "Set 1", 2: "Set 2"}.get(self.level_no, f"Set {self.level_no}")
        return {
            "id": self.id,
            "unit_id": self.unit_id,
            "level_no": self.level_no,
            # Legacy rows can retain `code` in storage; gameplay/API now expose MCQ quizzes.
            "level_type": "mcq",
            "quiz_label": quiz_label,
            "set_label": set_label,
            "title": set_label,
            "status": progress.status if progress else "locked",
            "best_score_pct": progress.best_score_pct if progress else 0,
            "available_questions": available_questions,
        }
