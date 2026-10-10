from extensions import db
from models import Level, LevelProgress, LevelRun, Question, Unit


def quiz_label(level_no):
    return {1: "Quiz A", 2: "Quiz B"}.get(level_no, f"Quiz {level_no}")


def create_levels_for_unit(unit):
    """Ensure each unit has two MCQ quiz rows without rewriting legacy rows."""
    existing = {level.level_no: level for level in unit.levels if level.level_no in (1, 2)}
    levels = []
    for level_no in (1, 2):
        level = existing.get(level_no)
        if level is None:
            level = Level(
                unit=unit,
                level_no=level_no,
                level_type="mcq",
                title=quiz_label(level_no),
            )
            db.session.add(level)
        levels.append(level)
    db.session.flush()
    return levels


def unit_has_passed(user_id, unit_id):
    """A saved pass on either quiz completes the unit, including legacy passes."""
    progress_pass = (
        LevelProgress.query.join(Level, Level.id == LevelProgress.level_id)
        .filter(
            LevelProgress.user_id == user_id,
            Level.unit_id == unit_id,
            LevelProgress.status == "passed",
        )
        .first()
    )
    if progress_pass:
        return True
    return (
        LevelRun.query.join(Level, Level.id == LevelRun.level_id)
        .filter(
            LevelRun.user_id == user_id,
            Level.unit_id == unit_id,
            LevelRun.status == "passed",
        )
        .first()
        is not None
    )


def level_unlock_state(user_id, level):
    """Quiz A and B unlock together; later units require one prior unit pass."""
    syllabus_units = (
        Unit.query.filter_by(syllabus_id=level.unit.syllabus_id)
        .order_by(Unit.unit_no.asc(), Unit.id.asc())
        .all()
    )
    unit_index = next(
        (index for index, candidate in enumerate(syllabus_units) if candidate.id == level.unit_id),
        -1,
    )
    progress = LevelProgress.query.filter_by(user_id=user_id, level_id=level.id).first()
    if unit_index < 0:
        return False, progress
    if unit_index == 0:
        return True, progress
    previous_unit = syllabus_units[unit_index - 1]
    return unit_has_passed(user_id, previous_unit.id), progress


def available_question_count(level):
    """Count stored MCQs for either quiz, ignoring legacy code-question types."""
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return 0
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
    ).count()
