from sqlalchemy import func
from sqlalchemy.orm import relationship

from extensions import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(
        db.Enum("student", "teacher", name="user_role"),
        nullable=False,
        default="student",
    )
    total_xp = db.Column(db.Integer, nullable=False, default=20)
    current_streak = db.Column(db.Integer, nullable=False, default=0)
    last_active_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )
    syllabi = relationship(
        "Syllabus",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    level_progress = relationship("LevelProgress", back_populates="user", cascade="all, delete-orphan")
    level_runs = relationship("LevelRun", back_populates="user", cascade="all, delete-orphan")
    unit_assessments = relationship("UnitAssessment", back_populates="user", cascade="all, delete-orphan")

    def to_public_dict(self):
        """Return safe account fields without the password hash."""
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "total_xp": self.total_xp,
            "current_streak": self.current_streak,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
