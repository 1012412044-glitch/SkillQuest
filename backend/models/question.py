from sqlalchemy import Index, UniqueConstraint, func
from sqlalchemy.orm import relationship

from extensions import db


class Question(db.Model):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("topic_bank_id", "content_hash", name="uq_bank_question_hash"),
        Index("ix_questions_bank_type_difficulty", "topic_bank_id", "q_type", "difficulty"),
    )

    id = db.Column(db.Integer, primary_key=True)
    topic_bank_id = db.Column(
        db.Integer,
        db.ForeignKey("topic_banks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    q_type = db.Column(
        db.Enum("mcq", "predict_output", "fill_blank", "find_bug", "write_code", name="question_type"),
        nullable=False,
    )
    difficulty = db.Column(db.SmallInteger, nullable=False)
    story = db.Column(db.Text, nullable=True)
    question_text = db.Column(db.Text, nullable=False)
    options = db.Column(db.JSON, nullable=True)
    correct_option = db.Column(db.String(1), nullable=True)
    expected_answer = db.Column(db.Text, nullable=True)
    code_snippet = db.Column(db.Text, nullable=True)
    language = db.Column(db.String(20), nullable=True)
    starter_code = db.Column(db.Text, nullable=True)
    reference_solution = db.Column(db.Text, nullable=True)
    test_cases = db.Column(db.JSON, nullable=True)
    explanation = db.Column(db.Text, nullable=False)
    hint = db.Column(db.Text, nullable=True)
    visual_type = db.Column(
        db.Enum("none", "data_structure", "diagram", "chart", "table", "gantt", "memory_blocks", name="question_visual_type"),
        nullable=False,
        default="none",
        server_default="none",
    )
    visual_data = db.Column(db.JSON, nullable=True)
    is_complex = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    time_limit_sec = db.Column(db.Integer, nullable=False, default=180, server_default="180")
    content_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=func.current_timestamp())

    topic_bank = relationship("TopicBank", back_populates="questions")