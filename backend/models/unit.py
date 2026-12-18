from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import relationship

from extensions import db


class Unit(db.Model):
    """Empty extraction target populated only after syllabus analysis is enabled."""

    __tablename__ = "units"
    __table_args__ = (
        UniqueConstraint("syllabus_id", "unit_no", name="uq_syllabus_unit_no"),
    )

    id = db.Column(db.Integer, primary_key=True)
    syllabus_id = db.Column(
        db.Integer,
        db.ForeignKey("syllabi.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_no = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(255), nullable=False)
    has_coding = db.Column(db.Boolean, nullable=False, default=False)

    syllabus = relationship("Syllabus", back_populates="units")
    subject = relationship("Subject", back_populates="units")
    topics = relationship("Topic", back_populates="unit", cascade="all, delete-orphan")
    levels = relationship("Level", back_populates="unit", cascade="all, delete-orphan")
    assessments = relationship("UnitAssessment", back_populates="unit", cascade="all, delete-orphan")
