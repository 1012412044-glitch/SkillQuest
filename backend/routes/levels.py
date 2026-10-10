from flask import Blueprint, request
from flask_jwt_extended import jwt_required

from extensions import db
from models import Attempt, Level, LevelProgress, LevelRun, Syllabus, Unit
from routes.common import current_student, response
from services.level_service import level_unlock_state, quiz_label, unit_has_passed
from services.gameplay_service import (
    BASELINE_DIFFICULTY_PLAN,
    DIFFICULTY_LABELS,
    QUIZ_QUESTION_COUNT,
    available_difficulty_counts,
    grade_attempt,
    result_data,
    serve_next,
    unseen_question_count,
)


levels_bp = Blueprint("levels", __name__)


def _owned_unit(student_id, unit_id):
    return (
        Unit.query.join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(Unit.id == unit_id, Syllabus.user_id == student_id)
        .first()
    )


def _owned_level(student_id, level_id):
    return (
        Level.query.join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(Level.id == level_id, Syllabus.user_id == student_id)
        .first()
    )


def _owned_active_attempt(student_id, attempt_id):
    attempt = Attempt.query.filter_by(id=attempt_id, user_id=student_id).first()
    if attempt is None:
        return None, response(None, "Question attempt not found.", 404, False)
    latest_attempt = (
        Attempt.query.filter_by(run_id=attempt.run_id)
        .order_by(Attempt.seq_no.desc(), Attempt.id.desc())
        .first()
    )
    if (
        attempt.outcome is not None
        or attempt.run.status != "in_progress"
        or latest_attempt is None
        or latest_attempt.id != attempt.id
    ):
        return None, response(None, "This question is no longer active.", 409, False)
    return attempt, None


@levels_bp.get("/units/<int:unit_id>/levels")
@jwt_required()
def list_levels(unit_id):
    student, error = current_student()
    if error:
        return error
    unit = _owned_unit(student.id, unit_id)
    if unit is None:
        return response(None, "Unit not found.", 404, False)

    levels = []
    for level in sorted((item for item in unit.levels if item.level_no in (1, 2)), key=lambda item: item.level_no):
        unlocked, progress = level_unlock_state(student.id, level)
        data = level.to_dict(
            progress=progress,
            available_questions=unseen_question_count(level, student.id),
        )
        data["status"] = "passed" if progress and progress.status == "passed" else (
            "unlocked" if unlocked else "locked"
        )
        levels.append(data)
    return response(
        {
            "unit_id": unit.id,
            "unit_complete": unit_has_passed(student.id, unit.id),
            "levels": levels,
        },
        "Level map loaded successfully.",
    )


@levels_bp.get("/levels/<int:level_id>")
@jwt_required()
def get_level(level_id):
    student, error = current_student()
    if error:
        return error
    level = _owned_level(student.id, level_id)
    if level is None or level.level_no not in (1, 2):
        return response(None, "Level not found.", 404, False)
    unlocked, progress = level_unlock_state(student.id, level)
    data = level.to_dict(
        progress=progress,
        available_questions=unseen_question_count(level, student.id),
    )
    data.update(
        {
            "status": "passed" if progress and progress.status == "passed" else (
                "unlocked" if unlocked else "locked"
            ),
            "unit_title": level.unit.title,
            "unit_no": level.unit.unit_no,
            "has_coding": level.unit.has_coding,
            "difficulty_plan": {
                DIFFICULTY_LABELS[difficulty]: count
                for difficulty, count in BASELINE_DIFFICULTY_PLAN.items()
            },
            "required_question_count": QUIZ_QUESTION_COUNT,
        }
    )
    return response(data, "Level loaded successfully.")


@levels_bp.post("/levels/<int:level_id>/runs")
@jwt_required()
def start_run(level_id):
    student, error = current_student()
    if error:
        return error
    level = _owned_level(student.id, level_id)
    if level is None or level.level_no not in (1, 2):
        return response(None, "Level not found.", 404, False)

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return response(None, "A JSON object is required.", 400, False)
    if "difficulty_mode" in payload or "question_count" in payload:
        return response(
            {"question_count": QUIZ_QUESTION_COUNT},
            "Quiz size and difficulty are fixed for Quiz A and Quiz B.",
            400,
            False,
        )

    unlocked, progress = level_unlock_state(student.id, level)
    if not unlocked:
        return response(None, "This quiz is locked until either quiz in the previous unit is passed.", 403, False)

    available = unseen_question_count(level, student.id)
    available_by_difficulty = available_difficulty_counts(level, student.id)
    if available < QUIZ_QUESTION_COUNT:
        return response(
            {
                "level_id": level.id,
                "available_questions": available,
                "required_questions": QUIZ_QUESTION_COUNT,
                "available_by_difficulty": {
                    DIFFICULTY_LABELS[difficulty]: count
                    for difficulty, count in available_by_difficulty.items()
                },
                "topic_banks": [
                    {
                        "id": topic.topic_bank.id,
                        "name": topic.topic_bank.name,
                        "status": topic.topic_bank.status,
                        "generated_count": topic.topic_bank.generated_count,
                        "target_count": topic.topic_bank.target_count,
                    }
                    for topic in level.unit.topics
                ],
            },
            "At least 25 unseen saved MCQs are required. No run was created.",
            409,
            False,
        )

    if progress is None:
        progress = LevelProgress(user_id=student.id, level_id=level.id, status="unlocked", runs_count=0)
        db.session.add(progress)
    progress.runs_count += 1

    run = LevelRun(
        user_id=student.id,
        level_id=level.id,
        # Keep the non-null legacy column populated without exposing a mode choice.
        difficulty_mode="intermediate",
        question_count=QUIZ_QUESTION_COUNT,
    )
    db.session.add(run)
    db.session.commit()
    return response(
        {
            "run_id": run.id,
            "level_id": level.id,
            "question_count": run.question_count,
            "quiz_label": quiz_label(level.level_no),
            "status": run.status,
            "difficulty_plan": {
                DIFFICULTY_LABELS[difficulty]: count
                for difficulty, count in BASELINE_DIFFICULTY_PLAN.items()
            },
            "available_by_difficulty": {
                DIFFICULTY_LABELS[difficulty]: count
                for difficulty, count in available_by_difficulty.items()
            },
        },
        "Run started. Your questions are ready.",
        201,
    )


@levels_bp.get("/runs/<int:run_id>")
@jwt_required()
def get_run(run_id):
    student, error = current_student()
    if error:
        return error
    run = LevelRun.query.filter_by(id=run_id, user_id=student.id).first()
    if run is None:
        return response(None, "Run not found.", 404, False)
    return response(
        {
            "run_id": run.id,
            "level_id": run.level_id,
            "quiz_label": quiz_label(run.level.level_no),
            "question_count": run.question_count,
            "answered_count": run.answered_count,
            "correct_count": run.correct_count,
            "status": run.status,
            "score_pct": round(run.score_pct or 0, 1),
            "xp_earned": run.xp_earned,
            "result": result_data(run) if run.status != "in_progress" else None,
        },
        "Run loaded successfully.",
    )


@levels_bp.get("/runs/<int:run_id>/next")
@jwt_required()
def next_question(run_id):
    student, error = current_student()
    if error:
        return error
    run = LevelRun.query.filter_by(id=run_id, user_id=student.id).first()
    if run is None:
        return response(None, "Run not found.", 404, False)
    question, message = serve_next(run)
    if message:
        return response(None, message, 409, False)
    if question is None:
        db.session.commit()
        exhausted = run.answered_count < run.question_count
        return response({"finished": True, "result": result_data(run, exhausted=exhausted)}, "Run finished.")
    return response(question, "Next question loaded.")


@levels_bp.get("/attempts/<int:attempt_id>/hint")
@jwt_required()
def get_attempt_hint(attempt_id):
    student, error = current_student()
    if error:
        return error
    attempt, error = _owned_active_attempt(student.id, attempt_id)
    if error:
        return error

    hint = (attempt.question.hint or "").strip()
    if not hint:
        return response(
            {"available": False, "hint": None},
            "No hint is available for this question.",
        )

    attempt.hints_viewed += 1
    db.session.commit()
    return response(
        {"available": True, "hint": hint},
        "Hint loaded successfully.",
    )


@levels_bp.post("/attempts/<int:attempt_id>/events")
@jwt_required()
def record_attempt_event(attempt_id):
    student, error = current_student()
    if error:
        return error
    attempt, error = _owned_active_attempt(student.id, attempt_id)
    if error:
        return error
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or payload.get("event") != "tab_switch":
        return response(None, "Only active quiz tab-switch events are accepted.", 400, False)

    # This counter is evidence only; it never changes attempt or run outcome.
    attempt.tab_switch_count += 1
    db.session.commit()
    return response(
        {"attempt_id": attempt.id, "tab_switch_count": attempt.tab_switch_count},
        "Tab-switch event recorded.",
    )


@levels_bp.post("/attempts/<int:attempt_id>/submit")
@jwt_required()
def submit_attempt(attempt_id):
    student, error = current_student()
    if error:
        return error
    attempt = Attempt.query.filter_by(id=attempt_id, user_id=student.id).first()
    if attempt is None:
        return response(None, "Question attempt not found.", 404, False)
    if attempt.question.q_type != "mcq":
        return response(None, "Only MCQ answers are supported in this gameplay phase.", 409, False)
    payload = request.get_json(silent=True) or {}
    answer = payload.get("answer") if isinstance(payload, dict) else None
    if not isinstance(answer, str) or answer not in {"A", "B", "C", "D"}:
        return response(None, "Choose one of the four answer options.", 400, False)
    data, message = grade_attempt(attempt, answer)
    if message:
        return response(None, message, 409, False)
    return response(data, "Answer submitted.")


@levels_bp.post("/attempts/<int:attempt_id>/timeout")
@jwt_required()
def timeout_attempt(attempt_id):
    student, error = current_student()
    if error:
        return error
    attempt = Attempt.query.filter_by(id=attempt_id, user_id=student.id).first()
    if attempt is None:
        return response(None, "Question attempt not found.", 404, False)
    data, message = grade_attempt(attempt, None, timed_out=True)
    if message:
        return response(None, message, 409, False)
    return response(data, "Question time expired.")


@levels_bp.post("/runs/<int:run_id>/abandon")
@jwt_required()
def abandon_run(run_id):
    student, error = current_student()
    if error:
        return error
    run = LevelRun.query.filter_by(id=run_id, user_id=student.id).first()
    if run is None:
        return response(None, "Run not found.", 404, False)
    if run.status == "in_progress":
        pending = Attempt.query.filter_by(run_id=run.id, outcome=None).first()
        if pending:
            pending.outcome = "abandoned"
            pending.submitted_at = db.func.current_timestamp()
        run.status = "abandoned"
        run.finished_at = db.func.current_timestamp()
        db.session.commit()
    return response(result_data(run), "Run abandoned.")
