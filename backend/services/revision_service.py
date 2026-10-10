"""Needs Revision status derived from saved, distinct incorrect attempts."""
from sqlalchemy import func

from extensions import db
from models import Attempt, Question, TopicBank, User


NEEDS_REVISION_THRESHOLD = 5


def incorrect_question_counts_by_topic(user_id, topic_bank_ids=None):
    """Return distinct wrongly answered question counts by subtopic bank."""
    query = (
        db.session.query(
            Question.topic_bank_id,
            func.count(func.distinct(Question.id)),
        )
        .join(Attempt, Attempt.question_id == Question.id)
        .filter(Attempt.user_id == user_id, Attempt.outcome == "wrong")
    )
    if topic_bank_ids is not None:
        topic_bank_ids = list(topic_bank_ids)
        if not topic_bank_ids:
            return {}
        query = query.filter(Question.topic_bank_id.in_(topic_bank_ids))
    return {bank_id: int(count) for bank_id, count in query.group_by(Question.topic_bank_id).all()}


def teacher_needs_revision_rows():
    """Return only threshold-crossing subtopics with safe, aggregate evidence."""
    rows = (
        db.session.query(
            User.id,
            User.name,
            TopicBank.id,
            TopicBank.name,
            func.count(func.distinct(Question.id)).label("incorrect_question_count"),
        )
        .join(Attempt, Attempt.user_id == User.id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(User.role == "student", Attempt.outcome == "wrong")
        .group_by(User.id, User.name, TopicBank.id, TopicBank.name)
        .having(func.count(func.distinct(Question.id)) >= NEEDS_REVISION_THRESHOLD)
        .order_by(User.name.asc(), TopicBank.name.asc())
        .all()
    )
    return [
        {
            "student_id": student_id,
            "student_name": student_name,
            "topic_bank_id": bank_id,
            "subtopic": bank_name,
            "incorrect_distinct_questions": int(incorrect_count),
            "status": "Needs Revision",
        }
        for student_id, student_name, bank_id, bank_name, incorrect_count in rows
    ]
