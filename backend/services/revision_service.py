"""Shared Needs Revision rules and evidence derived from saved attempts."""
from sqlalchemy import case, func

from extensions import db
from models import Attempt, Level, LevelRun, Question, Syllabus, TopicBank, Unit, User


REVISION_MIN_ANSWERED = 5
REVISION_ACCURACY_THRESHOLD = 0.60
GRADED_OUTCOMES = ("correct", "wrong", "timeout")


def is_needs_revision(answered, correct):
    """Flag sufficiently sampled subtopics with accuracy strictly below 60%."""
    return answered >= REVISION_MIN_ANSWERED and correct / answered < REVISION_ACCURACY_THRESHOLD


def answer_counts_by_topic(user_id, topic_bank_ids=None, subject_id=None):
    """Return graded response totals per bank, counting timeouts as incorrect."""
    query = (db.session.query(Question.topic_bank_id, Attempt.outcome)
             .join(Attempt, Attempt.question_id == Question.id)
             .filter(Attempt.user_id == user_id, Attempt.outcome.in_(GRADED_OUTCOMES)))
    if topic_bank_ids is not None:
        topic_bank_ids = list(topic_bank_ids)
        if not topic_bank_ids:
            return {}
        query = query.filter(Question.topic_bank_id.in_(topic_bank_ids))
    if subject_id is not None:
        query = (query.join(LevelRun, LevelRun.id == Attempt.run_id)
                 .join(Level, Level.id == LevelRun.level_id)
                 .join(Unit, Unit.id == Level.unit_id)
                 .join(Syllabus, Syllabus.id == Unit.syllabus_id)
                 .filter(LevelRun.user_id == user_id, Syllabus.user_id == user_id,
                         Syllabus.subject_id == subject_id))
    result = {}
    for bank_id, outcome in query.all():
        totals = result.setdefault(bank_id, {"answered": 0, "correct": 0})
        totals["answered"] += 1
        totals["correct"] += outcome == "correct"
    return result


def incorrect_question_counts_by_topic(user_id, topic_bank_ids=None, subject_id=None):
    """Return distinct wrongly answered question counts by subtopic bank."""
    query = (
        db.session.query(
            Question.topic_bank_id,
            func.count(func.distinct(Question.id)),
        )
        .join(Attempt, Attempt.question_id == Question.id)
        .filter(Attempt.user_id == user_id, Attempt.outcome.in_(("wrong", "timeout")))
    )
    if topic_bank_ids is not None:
        topic_bank_ids = list(topic_bank_ids)
        if not topic_bank_ids:
            return {}
        query = query.filter(Question.topic_bank_id.in_(topic_bank_ids))
    if subject_id is not None:
        query = (
            query.join(LevelRun, LevelRun.id == Attempt.run_id)
            .join(Level, Level.id == LevelRun.level_id)
            .join(Unit, Unit.id == Level.unit_id)
            .join(Syllabus, Syllabus.id == Unit.syllabus_id)
            .filter(
                LevelRun.user_id == user_id,
                Syllabus.user_id == user_id,
                Syllabus.subject_id == subject_id,
            )
        )
    return {bank_id: int(count) for bank_id, count in query.group_by(Question.topic_bank_id).all()}


def teacher_needs_revision_rows(subject_id):
    """Return only threshold-crossing subtopics with safe, aggregate evidence."""
    rows = (
        db.session.query(
            User.id,
            User.name,
            TopicBank.id,
            TopicBank.name,
            func.count(func.distinct(case(
                (Attempt.outcome.in_(("wrong", "timeout")), Question.id), else_=None
            ))).label("incorrect_question_count"),
        )
        .join(Attempt, Attempt.user_id == User.id)
        .join(LevelRun, LevelRun.id == Attempt.run_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            User.role == "student",
            Attempt.outcome.in_(GRADED_OUTCOMES),
            LevelRun.user_id == User.id,
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
        )
        .group_by(User.id, User.name, TopicBank.id, TopicBank.name)
        .order_by(User.name.asc(), TopicBank.name.asc())
        .all()
    )
    eligible = []
    for row in rows:
        student_id, _student_name, bank_id, _bank_name, wrong_distinct = row
        totals = answer_counts_by_topic(student_id, [bank_id], subject_id).get(bank_id, {})
        if is_needs_revision(totals.get("answered", 0), totals.get("correct", 0)):
            eligible.append((row, wrong_distinct))
    return [
        {
            "student_id": student_id,
            "student_name": student_name,
            "topic_bank_id": bank_id,
            "subtopic": bank_name,
            "incorrect_distinct_questions": int(incorrect_count),
            "status": "Needs Revision",
        }
        for (student_id, student_name, bank_id, bank_name, _), incorrect_count in eligible
    ]
