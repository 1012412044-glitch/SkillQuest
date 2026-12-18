from flask import Blueprint, current_app, request
from flask_jwt_extended import jwt_required

from extensions import db
from models import Attempt, Level, LevelProgress, LevelRun, Question, Syllabus, Topic, Unit, UnitAssessment
from routes.common import current_student, response
from services.level_service import assessment_state_for_level, level_unlock_state, quiz_label, set_label, unit_has_passed
from services.gameplay_service import (
    BASELINE_DIFFICULTY_PLAN,
    DIFFICULTY_LABELS,
    QUIZ_QUESTION_COUNT,
    available_difficulty_counts,
    grade_attempt,
    grant_hint,
    HINT_XP_COST,
    MAX_HINTS_PER_SET,
    UNIT_ASSESSMENT_QUESTION_COUNT,
    UNIT_ASSESSMENT_PASS_COUNT,
    assessment_data,
    build_slot_plan,
    choose_adaptive_mode,
    choose_topic_difficulty,
    result_data,
    serve_next,
    unseen_question_count,
    unseen_question_counts_by_topic,
)
from services.revision_service import is_needs_revision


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


def _active_assessment(user_id, unit_id, *, lock=False):
    query = UnitAssessment.query.filter_by(
        user_id=user_id, unit_id=unit_id, status="in_progress"
    ).order_by(UnitAssessment.id.desc())
    if lock:
        query = query.with_for_update().populate_existing()
    return query.first()


def _practice_recommendation(user_id, unit, before_id=None):
    """Compute the most recent failed assessment's weak-bank pool and display data."""
    query = UnitAssessment.query.filter_by(user_id=user_id, unit_id=unit.id)
    if before_id is not None:
        query = query.filter(UnitAssessment.id < before_id)
    previous = query.order_by(UnitAssessment.id.desc()).first()
    if previous is None or previous.status != "failed":
        return None, []
    topics = {}
    for topic in sorted(unit.topics, key=lambda item: item.id):
        topics.setdefault(topic.topic_bank_id, topic)
    bank_ids = set(topics)
    outcomes = {}
    runs = [run for run in previous.runs]
    rows = (db.session.query(Question.topic_bank_id, Attempt.outcome)
            .join(Attempt, Attempt.question_id == Question.id)
            .filter(Attempt.run_id.in_([run.id for run in runs] or [-1]),
                    Attempt.outcome.in_(["correct", "wrong", "timeout"])).all())
    for bank_id, outcome in rows:
        if bank_id not in bank_ids:
            continue
        stat = outcomes.setdefault(bank_id, [0, 0])
        stat[1] += 1
        stat[0] += outcome == "correct"
    practice = []
    focus = []
    threshold = float(current_app.config.get("PRACTICE_ACCURACY_THRESHOLD", 0.70))
    for bank_id, topic in topics.items():
        correct, total = outcomes.get(bank_id, (0, 0))
        accuracy = correct / total if total else 0.0
        if total == 0 or accuracy < threshold or is_needs_revision(total, correct):
            practice.append(bank_id)
            focus.append({"topic_bank_id": bank_id, "name": topic.name,
                          "accuracy_pct": round(accuracy * 100, 1) if total else 0.0})
    return (practice or None), (focus if practice else [])


def _run_start_response(run, level, available_by_difficulty, *, status=201, message=None, short_subtopics=None):
    data = {
        "run_id": run.id,
        "level_id": level.id,
        "assessment_id": run.assessment_id,
        "set_number": run.set_number,
        "question_count": run.question_count,
        "quiz_label": quiz_label(level.level_no),
        "set_label": set_label(level.level_no),
        "status": run.status,
        "difficulty_plan": {
            DIFFICULTY_LABELS[difficulty]: count
            for difficulty, count in BASELINE_DIFFICULTY_PLAN.items()
        },
        "available_by_difficulty": {
            DIFFICULTY_LABELS[difficulty]: count
            for difficulty, count in available_by_difficulty.items()
        },
        "combined_question_count": UNIT_ASSESSMENT_QUESTION_COUNT,
        "pass_required_correct": UNIT_ASSESSMENT_PASS_COUNT,
        "short_subtopics": short_subtopics or [],
    }
    return response(data, message or f"Set {run.set_number} is ready.", status)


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
        state = assessment_state_for_level(student.id, level)
        data = level.to_dict(
            progress=progress,
            available_questions=unseen_question_count(level, student.id),
        )
        data["status"] = state
        data["set_number"] = level.level_no
        data["required_question_count"] = (
            UNIT_ASSESSMENT_QUESTION_COUNT
            if level.level_no == 1 and state == "unlocked"
            else QUIZ_QUESTION_COUNT
        )
        levels.append(data)
    return response(
        {
            "unit_id": unit.id,
            "unit_complete": unit_has_passed(student.id, unit.id),
            "pass_required_correct": UNIT_ASSESSMENT_PASS_COUNT,
            "assessment_question_count": UNIT_ASSESSMENT_QUESTION_COUNT,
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
    state = assessment_state_for_level(student.id, level)
    active_assessment = _active_assessment(student.id, level.unit_id)
    practice_bank_ids, practice_focus = _practice_recommendation(
        student.id, level.unit, before_id=active_assessment.id if active_assessment else None
    )
    data = level.to_dict(
        progress=progress,
        available_questions=unseen_question_count(level, student.id),
    )
    data.update(
        {
            "status": state,
            "set_label": set_label(level.level_no),
            "run_label": set_label(level.level_no),
            "set_number": level.level_no,
            "assessment_id": active_assessment.id if active_assessment else None,
            "xp_balance": student.total_xp,
            "practice_focus": practice_focus,
            "difficulty_mode": current_app.config.get("SET_DIFFICULTY_MODE", "progressive"),
            "assessment_state": active_assessment.status if active_assessment else None,
            "unit_title": level.unit.title,
            "unit_no": level.unit.unit_no,
            "has_coding": level.unit.has_coding,
            "difficulty_plan": {
                DIFFICULTY_LABELS[difficulty]: count
                for difficulty, count in BASELINE_DIFFICULTY_PLAN.items()
            },
            "required_question_count": (
                UNIT_ASSESSMENT_QUESTION_COUNT
                if level.level_no == 1 and state == "unlocked"
                else QUIZ_QUESTION_COUNT
            ),
            "assessment_question_count": UNIT_ASSESSMENT_QUESTION_COUNT,
            "pass_required_correct": UNIT_ASSESSMENT_PASS_COUNT,
            "pass_rule": "At least 36 of 50 correct answers are required after both sets.",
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

    state = assessment_state_for_level(student.id, level)
    if state == "locked":
        return response(None, "This set is locked until Set 1 is complete and the previous unit has passed.", 403, False)
    if state == "passed":
        return response(None, "This unit assessment has already passed.", 409, False)
    if state == "completed":
        return response(None, "Set 1 is complete. Start Set 2 to finish the unit assessment.", 409, False)

    assessment = _active_assessment(student.id, level.unit_id, lock=True)
    if level.level_no == 1 and assessment is not None:
        existing_first = LevelRun.query.filter_by(
            assessment_id=assessment.id, set_number=1
        ).first()
        if existing_first is not None and existing_first.status == "in_progress":
            available_by_difficulty = available_difficulty_counts(level, student.id)
            return _run_start_response(
                existing_first,
                level,
                available_by_difficulty,
                status=200,
                message="Resuming your active Set 1.",
            )
        return response(None, "Set 1 is complete. Start Set 2 to finish this assessment.", 409, False)

    if level.level_no == 2:
        if assessment is None:
            return response(None, "Complete all 25 questions in Set 1 before starting Set 2.", 409, False)
        first_set = LevelRun.query.filter_by(
            assessment_id=assessment.id, set_number=1
        ).first()
        if first_set is None or first_set.status not in {"passed", "failed"}:
            return response(None, "Complete all 25 questions in Set 1 before starting Set 2.", 409, False)
        existing_second = LevelRun.query.filter_by(
            assessment_id=assessment.id, set_number=2
        ).first()
        if existing_second is not None:
            if existing_second.status == "in_progress":
                available_by_difficulty = available_difficulty_counts(level, student.id)
                return _run_start_response(
                    existing_second,
                    level,
                    available_by_difficulty,
                    status=200,
                    message="Resuming your active Set 2.",
                )
            return response(None, "This combined assessment has already finished.", 409, False)

    available = unseen_question_count(level, student.id)
    required = (
        UNIT_ASSESSMENT_QUESTION_COUNT
        if level.level_no == 1 and assessment is None
        else QUIZ_QUESTION_COUNT
    )
    available_by_difficulty = available_difficulty_counts(level, student.id)
    by_topic_available = unseen_question_counts_by_topic(level, student.id)
    distinct_banks = {topic.topic_bank_id: topic.name for topic in level.unit.topics}
    if assessment is None:
        practice_bank_ids, _practice_focus = _practice_recommendation(student.id, level.unit)
        first_plan_preview = build_slot_plan(
            level.unit, 1, current_app.config.get("SET_DIFFICULTY_MODE", "progressive"),
            pool_bank_ids=practice_bank_ids, question_count=QUIZ_QUESTION_COUNT, user_id=student.id,
        )
        second_plan_preview = build_slot_plan(
            level.unit, 2, current_app.config.get("SET_DIFFICULTY_MODE", "progressive"),
            pool_bank_ids=practice_bank_ids, question_count=QUIZ_QUESTION_COUNT, user_id=student.id,
            first_set_plan=first_plan_preview,
        )
        target_quotas = dict(first_plan_preview.get("topic_quota", {})) if first_plan_preview else {}
        if second_plan_preview:
            for bank_id, count in second_plan_preview["topic_quota"].items():
                target_quotas[bank_id] = target_quotas.get(bank_id, 0) + count
        planned_slot_plan = first_plan_preview
    else:
        practice_bank_ids = assessment.practice_bank_ids
        planned_slot_plan = build_slot_plan(
            level.unit, level.level_no, current_app.config.get("SET_DIFFICULTY_MODE", "progressive"),
            pool_bank_ids=practice_bank_ids, question_count=QUIZ_QUESTION_COUNT, user_id=student.id,
            first_set_plan=first_set.slot_plan if level.level_no == 2 and first_set else None,
        )
        target_quotas = planned_slot_plan.get("topic_quota", {}) if planned_slot_plan else {}
    short_subtopics = [
        {"topic_bank_id": bank_id, "name": name, "available_questions": by_topic_available.get(bank_id, 0),
         "planned_questions": target_quotas.get(str(bank_id), 0)}
        for bank_id, name in distinct_banks.items()
        if target_quotas.get(str(bank_id), 0) > 0
        and by_topic_available.get(bank_id, 0) < target_quotas.get(str(bank_id), 0)
    ]
    if available < required:
        return response(
            {
                "level_id": level.id,
                "available_questions": available,
                "required_questions": required,
                "available_by_difficulty": {
                    DIFFICULTY_LABELS[difficulty]: count
                    for difficulty, count in available_by_difficulty.items()
                },
                "short_subtopics": short_subtopics,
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
            f"This assessment set needs {required} unseen saved MCQs. {available} are available; no run was created.",
            409,
            False,
        )

    progress = LevelProgress.query.filter_by(user_id=student.id, level_id=level.id).first()
    if progress is None:
        progress = LevelProgress(user_id=student.id, level_id=level.id, status="unlocked", runs_count=0)
        db.session.add(progress)
    progress.runs_count += 1

    if assessment is None:
        assessment = UnitAssessment(
            user_id=student.id,
            unit_id=level.unit_id,
            status="in_progress",
            question_count=UNIT_ASSESSMENT_QUESTION_COUNT,
            practice_bank_ids=practice_bank_ids,
        )
        db.session.add(assessment)
        db.session.flush()

    run = LevelRun(
        user_id=student.id,
        level_id=level.id,
        # Keep the non-null legacy column populated without exposing a mode choice.
        difficulty_mode="intermediate",
        question_count=QUIZ_QUESTION_COUNT,
        assessment_id=assessment.id,
        set_number=level.level_no,
        slot_plan=planned_slot_plan,
    )
    db.session.add(run)
    db.session.commit()
    return _run_start_response(run, level, available_by_difficulty,
                               message=f"{set_label(level.level_no)} started. Complete both sets; at least 36 of 50 correct answers pass.",
                               short_subtopics=short_subtopics)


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
            "set_label": set_label(run.set_number) if run.set_number else None,
            "set_number": run.set_number,
            "question_count": run.question_count,
            "answered_count": run.answered_count,
            "correct_count": run.correct_count,
            "status": run.status,
            "score_pct": round(run.score_pct or 0, 1),
            "tab_switch_count": db.session.query(db.func.coalesce(db.func.sum(Attempt.tab_switch_count), 0)).filter_by(run_id=run.id).scalar() or 0,
            "xp_earned": run.xp_earned,
            "set_number": run.set_number,
            "assessment": assessment_data(run.assessment) if run.assessment_id and run.assessment else None,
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

    data, message, status = grant_hint(attempt)
    if status != 200:
        return response(data, message, status, False)
    return response(data, message or "Hint loaded successfully.")


@levels_bp.post("/attempts/<int:attempt_id>/events")
@jwt_required()
def record_attempt_event(attempt_id):
    student, error = current_student()
    if error:
        return error
    attempt = Attempt.query.filter_by(id=attempt_id, user_id=student.id).with_for_update().first()
    if attempt is None:
        return response(None, "Question attempt not found.", 404, False)
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or payload.get("event") != "tab_switch":
        return response(None, "Only quiz tab-switch events are accepted.", 400, False)

    event_index = payload.get("event_index")
    hidden_seconds = payload.get("hidden_seconds")
    if (not isinstance(event_index, int) or isinstance(event_index, bool) or event_index < 1
            or not isinstance(hidden_seconds, int) or isinstance(hidden_seconds, bool) or hidden_seconds < 3):
        return response(None, "A valid tab-switch event and hidden duration are required.", 400, False)
    if event_index <= attempt.tab_switch_count:
        return response(
            {"attempt_id": attempt.id, "tab_switch_count": attempt.tab_switch_count,
             "total_hidden_sec": attempt.total_hidden_sec,
             "run_tab_switch_count": db.session.query(db.func.coalesce(db.func.sum(Attempt.tab_switch_count), 0)).filter_by(run_id=attempt.run_id).scalar() or 0,
             "already_recorded": True},
            "Tab-switch event was already recorded.",
        )
    if event_index != attempt.tab_switch_count + 1:
        return response(None, "Tab-switch events must be recorded in order.", 409, False)
    # Observational evidence only; it never changes attempt or run outcome.
    attempt.tab_switch_count += 1
    attempt.total_hidden_sec += hidden_seconds
    db.session.commit()
    return response(
        {"attempt_id": attempt.id, "tab_switch_count": attempt.tab_switch_count,
         "total_hidden_sec": attempt.total_hidden_sec,
         "run_tab_switch_count": db.session.query(db.func.coalesce(db.func.sum(Attempt.tab_switch_count), 0)).filter_by(run_id=attempt.run_id).scalar() or 0},
        "Tab-switch event recorded.",
    )


@levels_bp.post("/runs/<int:run_id>/difficulty-mode")
@jwt_required()
def choose_run_difficulty_mode(run_id):
    student, error = current_student()
    if error:
        return error
    run = LevelRun.query.filter_by(id=run_id, user_id=student.id).with_for_update().first()
    if run is None:
        return response(None, "Run not found.", 404, False)
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return response(None, "A JSON object is required.", 400, False)
    data, message, status = choose_adaptive_mode(run, payload.get("choice"))
    if status != 200:
        return response(data, message, status, False)
    return response(data, "Difficulty preference saved.")


@levels_bp.post("/runs/<int:run_id>/topic-difficulty")
@jwt_required()
def choose_topic_run_difficulty(run_id):
    student, error = current_student()
    if error:
        return error
    run = LevelRun.query.filter_by(id=run_id, user_id=student.id).with_for_update().first()
    if run is None:
        return response(None, "Run not found.", 404, False)
    if run.status != "in_progress":
        return response(None, "This run has already finished; its subtopic choice cannot be changed.", 409, False)
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return response(None, "A JSON object is required.", 400, False)
    topic_id = payload.get("topic_id")
    if not isinstance(topic_id, int) or isinstance(topic_id, bool):
        return response(None, "A valid subtopic ID is required.", 400, False)
    data, message, status = choose_topic_difficulty(run, topic_id, payload.get("choice"))
    if status != 200:
        return response(data, message, status, False)
    return response(data, "Subtopic difficulty preference saved.")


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
        if run.assessment_id is not None:
            assessment = UnitAssessment.query.filter_by(id=run.assessment_id).with_for_update().first()
            if assessment is not None and assessment.status == "in_progress":
                assessment.status = "abandoned"
                assessment.finished_at = db.func.current_timestamp()
        db.session.commit()
    return response(result_data(run), "Run abandoned.")
