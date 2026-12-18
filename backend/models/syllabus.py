from sqlalchemy import func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import relationship

from extensions import db


class Syllabus(db.Model):
    __tablename__ = "syllabi"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_name = db.Column(db.String(255), nullable=False)
    storage_name = db.Column(db.String(80), nullable=False, unique=True)
    file_extension = db.Column(db.String(10), nullable=False)
    file_type = db.Column(
        db.Enum("pdf", "text", "image", name="syllabus_file_type"),
        nullable=False,
    )
    file_size_bytes = db.Column(db.Integer, nullable=False)
    extracted_text = db.Column(db.Text().with_variant(LONGTEXT(), "mysql"))
    status = db.Column(
        db.Enum("uploaded", "processing", "processed", "failed", name="syllabus_status"),
        nullable=False,
        default="uploaded",
        server_default="uploaded",
    )
    error_message = db.Column(db.Text, nullable=True)
    analysis_status = db.Column(
        db.Enum("pending", "running", "completed", "failed", name="syllabus_analysis_status"),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    analysis_error = db.Column(db.Text, nullable=True)
    analysis_started_at = db.Column(db.DateTime, nullable=True)
    subject_type = db.Column(
        db.Enum("coding", "theory", name="syllabus_subject_type"),
        nullable=True,
    )
    language = db.Column(
        db.Enum("python", "java", "cpp", name="syllabus_language"),
        nullable=True,
    )
    uploaded_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
    )

    user = relationship("User", back_populates="syllabi")
    subject = relationship("Subject", back_populates="syllabi")
    units = relationship(
        "Unit",
        back_populates="syllabus",
        cascade="all, delete-orphan",
    )

    def to_dict(self, include_text=False):
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "subject_id": self.subject_id,
            "file_name": self.file_name,
            "file_extension": self.file_extension,
            "file_type": self.file_type,
            "file_size_bytes": self.file_size_bytes,
            "status": self.status,
            "text_available": bool(self.extracted_text and self.extracted_text.strip()),
            "error_message": self.error_message,
            "analysis_status": self.analysis_status,
            "analysis_error": self.analysis_error,
            "subject_type": self.subject_type,
            "language": self.language,
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
            "subject": self.subject.to_dict() if self.subject else None,
        }
        if include_text:
            data["extracted_text"] = self.extracted_text
        return data
