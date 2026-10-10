from sqlalchemy import func
from sqlalchemy.orm import relationship

from extensions import db


class Subject(db.Model):
    """One of the fixed, application-wide starting subjects."""

    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    domain = db.Column(db.String(100), nullable=True)
    subject_type = db.Column(
        db.Enum("coding", "theory", name="subject_type"),
        nullable=False,
        default="theory",
        server_default="theory",
    )
    language = db.Column(
        db.Enum("python", "java", "cpp", name="subject_language"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )

    syllabi = relationship("Syllabus", back_populates="subject")
    units = relationship("Unit", back_populates="subject")

    def to_dict(self, latest_syllabus=None):
        data = {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "domain": self.domain,
            "subject_type": self.subject_type,
            "language": self.language,
            "latest_syllabus": latest_syllabus,
        }
        return data