from extensions import db
from models import Level, LevelProgress, LevelRun, Question, Unit, UnitAssessment


def quiz_label(level_no):
    return {1: "Quiz A", 2: "Quiz B"}.get(level_no, f"Quiz {level_no}")


def set_label(set_number):
    return {1: "Set 1", 2: "Set 2"}.get(set_number, f"Set {set_number}")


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
                title=set_label(level_no),
            )
            db.session.add(level)
        levels.append(level)
    db.session.flush()
    return levels


def unit_has_passed(user_id, unit_id):
    """Use combined passes for new assessments and preserve historical passes."""
    if UnitAssessment.query.filter_by(
        user_id=user_id, unit_id=unit_id, status="passed"
    ).first():
        return True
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
            LevelRun.assessment_id.is_(None),
            LevelRun.status == "passed",
        )
        .first()
        is not None
    )


def unit_learning_status(user_id, unit, levels=None):
    """Describe the unit from saved assessment/run records and unlock state."""
    if unit_has_passed(user_id, unit.id):
        return "passed"

    units = (
        Unit.query.filter_by(syllabus_id=unit.syllabus_id)
        .order_by(Unit.unit_no.asc(), Unit.id.asc())
        .all()
    )
    unit_index = next((index for index, candidate in enumerate(units) if candidate.id == unit.id), -1)
    if unit_index < 0:
        return "locked"
    if unit_index > 0 and not unit_has_passed(user_id, units[unit_index - 1].id):
        return "locked"

    records = []
    assessments = UnitAssessment.query.filter(
        UnitAssessment.user_id == user_id,
        UnitAssessment.unit_id == unit.id,
        UnitAssessment.status.in_(("in_progress", "failed")),
    ).all()
    for assessment in assessments:
        when = assessment.finished_at if assessment.status == "failed" else assessment.started_at
        records.append((when, assessment.id, 1, assessment.status))

    standalone_runs = (
        LevelRun.query.join(Level, Level.id == LevelRun.level_id)
        .filter(
            LevelRun.user_id == user_id,
            Level.unit_id == unit.id,
            LevelRun.assessment_id.is_(None),
            LevelRun.status.in_(("in_progress", "failed")),
        )
        .all()
    )
    for run in standalone_runs:
        when = run.finished_at if run.status == "failed" else run.started_at
        records.append((when, run.id, 0, run.status))

    if records:
        return max(records, key=lambda item: (item[0].timestamp() if item[0] else 0, item[1], item[2]))[3]

    levels = levels if levels is not None else unit.levels
    states = [assessment_state_for_level(user_id, level) for level in levels]
    if "completed" in states or "in_progress" in states:
        return "in_progress"
    if "unlocked" in states:
        return "ready"
    return "locked"


def assessment_state_for_level(user_id, level):
    """Return the UI/start state for one set in the latest unit assessment."""
    if unit_has_passed(user_id, level.unit_id):
        return "passed"

    units = (
        Unit.query.filter_by(syllabus_id=level.unit.syllabus_id)
        .order_by(Unit.unit_no.asc(), Unit.id.asc())
        .all()
    )
    unit_index = next(
        (index for index, candidate in enumerate(units) if candidate.id == level.unit_id), -1
    )
    if unit_index < 0:
        return "locked"
    if unit_index > 0 and not unit_has_passed(user_id, units[unit_index - 1].id):
        return "locked"

    assessment = (
        UnitAssessment.query.filter_by(user_id=user_id, unit_id=level.unit_id, status="in_progress")
        .order_by(UnitAssessment.id.desc())
        .first()
    )
    if assessment is None:
        return "unlocked" if level.level_no == 1 else "locked"

    runs_by_set = {run.set_number: run for run in assessment.runs if run.set_number in (1, 2)}
    run = runs_by_set.get(level.level_no)
    if run is not None:
        return "in_progress" if run.status == "in_progress" else "completed"
    if level.level_no == 1:
        return "unlocked"
    first_set = runs_by_set.get(1)
    if first_set is not None and first_set.status in {"passed", "failed"}:
        return "unlocked"
    return "locked"


def level_unlock_state(user_id, level):
    """Whether a set may be started or resumed, plus its saved progress row."""
    progress = LevelProgress.query.filter_by(user_id=user_id, level_id=level.id).first()
    state = assessment_state_for_level(user_id, level)
    return state in {"unlocked", "in_progress"}, progress


def available_question_count(level):
    """Count stored MCQs for either quiz, ignoring legacy code-question types."""
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return 0
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
    ).count()
