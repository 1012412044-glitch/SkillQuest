"""Teacher-facing performance summaries derived from saved MCQ attempts."""
from datetime import datetime, timezone
from sqlalchemy import case, func

from extensions import db
from models import Attempt, Level, LevelRun, Question, Subject, Syllabus, TopicBank, Unit, UnitAssessment, User
from services.gameplay_service import assessment_data
from services.level_service import quiz_label
from services.revision_service import answer_counts_by_topic, is_needs_revision
from services.teacher_ml_service import teacher_kmeans_insights


DIFFICULTY_NAMES = {1: "easy", 2: "moderate", 3: "hard"}
GRADED_OUTCOMES = ("correct", "wrong", "timeout")


def _count(value):
    return int(value or 0)


def _percent(correct, total):
    return round(correct * 100 / total, 1) if total else None


def _outcome_order(run):
    """Order saved outcomes by completion time, with stable ID tie-breaking."""
    outcome_at = run.get("finished_at") if run.get("status") in {"passed", "failed"} else None
    outcome_at = outcome_at or run.get("started_at")
    try:
        parsed = datetime.fromisoformat(str(outcome_at).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        timestamp = 0
    record_id = run.get("assessment_id") or run.get("run_id") or 0
    return timestamp, int(record_id), int(run.get("assessment_id") is not None)


def _latest_saved_outcome(rows):
    """Prefer the latest completed result; use progress only without one."""
    completed = [row for row in rows if row.get("status") in {"passed", "failed"}]
    candidates = completed or [row for row in rows if row.get("status") == "in_progress"]
    return max(candidates, key=_outcome_order) if candidates else None


def _latest_student_outcome(rows):
    """Use the furthest unit with a completed result for a class-level status."""
    by_unit = {}
    for row in rows:
        by_unit.setdefault(row.get("unit_no"), []).append(row)
    unit_outcomes = [
        outcome
        for unit_rows in by_unit.values()
        if (outcome := _latest_saved_outcome(unit_rows)) is not None
    ]
    completed = [row for row in unit_outcomes if row["status"] in {"passed", "failed"}]
    candidates = completed or [row for row in unit_outcomes if row["status"] == "in_progress"]
    return max(candidates, key=lambda row: (row.get("unit_no") or 0, *_outcome_order(row))) if candidates else None


def _outcome_summary(run):
    if run is None:
        return {"status": "no_data", "unit_no": None, "unit": None, "completed_at": None}
    return {
        "status": run["status"],
        "unit_no": run["unit_no"],
        "unit": run["unit"],
        "assessment_id": run.get("assessment_id"),
        "run_id": run.get("run_id"),
        "completed_at": run.get("finished_at") if run["status"] in {"passed", "failed"} else None,
        "started_at": run.get("started_at"),
    }


def _base_difficulty_breakdown():
    return {
        name: {
            "question_attempts": 0,
            "correct_answers": 0,
            "incorrect_answers": 0,
            "timeouts": 0,
            "accuracy_pct": None,
        }
        for name in DIFFICULTY_NAMES.values()
    }


def _student_summary(student_id, student_name, student_email=None):
    return {
        "student_id": student_id,
        "student_name": student_name,
        "student_email": student_email,
        "quiz_attempts": 0,
        "passed_quiz_attempts": 0,
        "failed_quiz_attempts": 0,
        "in_progress_quiz_attempts": 0,
        "average_quiz_score_pct": None,
        "latest_outcome": None,
        "question_attempts": 0,
        "correct_answers": 0,
        "incorrect_answers": 0,
        "timeouts": 0,
        "accuracy_pct": None,
        "needs_revision_count": 0,
        "hint_usage_count": 0,
        "tab_switch_count": 0,
    }


def teacher_analytics_overview(subject_id):
    """Build class, student and subtopic summaries for one saved subject."""
    subject = db.session.get(Subject, subject_id)
    if subject is None:
        raise ValueError("A valid subject is required for teacher analytics.")

    processed_syllabus_count = Syllabus.query.filter_by(
        subject_id=subject_id, status="processed", analysis_status="completed"
    ).count()
    processed_students = (
        User.query.join(Syllabus, Syllabus.user_id == User.id)
        .filter(
            User.role == "student",
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
        )
        .distinct()
        .order_by(User.name.asc())
        .all()
    )
    students = {user.id: _student_summary(user.id, user.name, user.email) for user in processed_students}

    unit_rows = (
        db.session.query(Unit.unit_no, Unit.id, Unit.title)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(User, User.id == Syllabus.user_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
        )
        .order_by(Unit.unit_no.asc(), Unit.syllabus_id.asc(), Unit.id.asc())
        .all()
    )
    unit_catalog = {}
    for unit_no, unit_id, unit_title in unit_rows:
        unit_catalog.setdefault(unit_no, {"unit_no": unit_no, "unit_id": unit_id, "unit": unit_title})

    run_rows = (
        db.session.query(
            LevelRun.id,
            LevelRun.user_id,
            LevelRun.level_id,
            LevelRun.status,
            LevelRun.score_pct,
            LevelRun.correct_count,
            LevelRun.answered_count,
            LevelRun.question_count,
            LevelRun.started_at,
            LevelRun.finished_at,
            User.name.label("student_name"),
            User.email.label("student_email"),
            Level.level_no,
            Unit.id.label("unit_id"),
            Unit.unit_no,
            Unit.title.label("unit_title"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
        )
        .join(User, User.id == LevelRun.user_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
            LevelRun.assessment_id.is_(None),
        )
        .order_by(LevelRun.started_at.desc(), LevelRun.id.desc())
        .all()
    )

    runs_by_student = {student_id: [] for student_id in students}
    serialized_runs = []
    for row in run_rows:
        if row.user_id not in students:
            students[row.user_id] = _student_summary(row.user_id, row.student_name, row.student_email)
        run = {
            "run_id": row.id,
            "student_id": row.user_id,
            "student_name": row.student_name,
            "quiz_label": quiz_label(row.level_no),
            "subject_id": row.subject_id,
            "subject": row.subject_name,
            "unit_id": row.unit_id,
            "unit_no": row.unit_no,
            "unit": row.unit_title,
            "status": row.status,
            "score_pct": round(row.score_pct or 0, 1),
            "correct_count": _count(row.correct_count),
            "answered_count": _count(row.answered_count),
            "question_count": row.question_count,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        }
        serialized_runs.append(run)
        runs_by_student.setdefault(row.user_id, []).append(run)
        summary = students[row.user_id]
        summary["quiz_attempts"] += 1
        if row.status == "passed":
            summary["passed_quiz_attempts"] += 1
        elif row.status == "failed":
            summary["failed_quiz_attempts"] += 1
        elif row.status == "in_progress":
            summary["in_progress_quiz_attempts"] += 1

    assessment_rows = (
        db.session.query(
            UnitAssessment,
            User.id.label("student_id"),
            User.name.label("student_name"),
            User.email.label("student_email"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Unit.unit_no,
            Unit.title.label("unit_title"),
        )
        .join(User, User.id == UnitAssessment.user_id)
        .join(Unit, Unit.id == UnitAssessment.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
        )
        .order_by(UnitAssessment.started_at.desc(), UnitAssessment.id.desc())
        .all()
    )
    assessment_reports = {}
    for row in assessment_rows:
        assessment = row[0]
        details = assessment_data(assessment)
        set_runs = [item for item in assessment.runs if item.set_number in (1, 2)]
        report = {
            "run_id": None,
            "assessment_id": assessment.id,
            "student_id": row.student_id,
            "student_name": row.student_name,
            "quiz_label": "Combined unit assessment",
            "subject_id": row.subject_id,
            "subject": row.subject_name,
            "unit_id": assessment.unit_id,
            "unit_no": row.unit_no,
            "unit": row.unit_title,
            "status": assessment.status,
            "score_pct": round(assessment.score_pct or 0, 1),
            "correct_count": assessment.correct_count,
            "answered_count": sum(item.answered_count for item in set_runs),
            "question_count": assessment.question_count,
            "sets": details["sets"],
            "hint_xp_spent": assessment.hint_xp_spent,
            "xp_earned": assessment.xp_earned,
            "started_at": assessment.started_at.isoformat() if assessment.started_at else None,
            "finished_at": assessment.finished_at.isoformat() if assessment.finished_at else None,
        }
        assessment_reports[assessment.id] = report
        if row.student_id not in students:
            students[row.student_id] = _student_summary(row.student_id, row.student_name, row.student_email)
        serialized_runs.append(report)
        runs_by_student.setdefault(row.student_id, []).append(report)
        summary = students[row.student_id]
        summary["quiz_attempts"] += 1
        if assessment.status == "passed":
            summary["passed_quiz_attempts"] += 1
        elif assessment.status == "failed":
            summary["failed_quiz_attempts"] += 1
        elif assessment.status == "in_progress":
            summary["in_progress_quiz_attempts"] += 1

    serialized_runs.sort(key=lambda item: item["started_at"] or "", reverse=True)
    records_by_student = {student_id: [] for student_id in students}
    records_by_student_unit = {}
    records_by_unit = {}
    for run in serialized_runs:
        unit_no = run.get("unit_no")
        records_by_unit.setdefault(unit_no, []).append(run)
        if run["status"] not in {"passed", "failed", "in_progress"}:
            continue
        records_by_student.setdefault(run["student_id"], []).append(run)
        records_by_student_unit.setdefault((run["student_id"], unit_no), []).append(run)

    overall_outcome_counts = {"passed": 0, "failed": 0, "in_progress": 0, "no_data": 0}
    student_outcomes = []
    for student in students.values():
        latest = _latest_student_outcome(records_by_student.get(student["student_id"], []))
        student["latest_outcome"] = _outcome_summary(latest)
        status = student["latest_outcome"]["status"]
        overall_outcome_counts[status] += 1
        student_outcomes.append({"student_id": student["student_id"], **student["latest_outcome"]})
        student["unit_outcomes"] = {}
        for unit_no in sorted(unit_catalog):
            unit_latest = _latest_saved_outcome(
                records_by_student_unit.get((student["student_id"], unit_no), [])
            )
            outcome = _outcome_summary(unit_latest)
            if unit_latest is None:
                outcome["unit_no"] = unit_no
                outcome["unit"] = unit_catalog[unit_no]["unit"]
            student["unit_outcomes"][str(unit_no)] = outcome

    unit_outcomes = []
    unit_failure_rates = []
    for unit_no in sorted(set(unit_catalog) | set(records_by_unit)):
        unit_meta = unit_catalog.get(unit_no, {"unit_no": unit_no, "unit_id": None, "unit": f"Unit {unit_no}"})
        ids_by_status = {"passed": [], "failed": [], "in_progress": [], "not_attempted": []}
        for student_id in students:
            latest = _latest_saved_outcome(records_by_student_unit.get((student_id, unit_no), []))
            status = latest["status"] if latest else "not_attempted"
            ids_by_status[status].append(student_id)
        unit_rows_for_no = records_by_unit.get(unit_no, [])
        completed_students = len(ids_by_status["passed"]) + len(ids_by_status["failed"])
        failed_attempts = sum(row["status"] == "failed" for row in unit_rows_for_no)
        unit_outcome = {
            **unit_meta,
            "name": f"Unit {unit_no}",
            "quiz_attempts": len(unit_rows_for_no),
            "failed_attempts": failed_attempts,
            "passed_attempts": sum(row["status"] == "passed" for row in unit_rows_for_no),
            "student_count": len(students),
            "students_with_activity": len({row["student_id"] for row in unit_rows_for_no}),
            "no_data": not unit_rows_for_no,
            "passed": len(ids_by_status["passed"]),
            "failed": len(ids_by_status["failed"]),
            "in_progress": len(ids_by_status["in_progress"]),
            "not_attempted": len(ids_by_status["not_attempted"]),
            "student_ids_by_status": ids_by_status,
        }
        unit_outcomes.append(unit_outcome)
        completed_attempts = unit_outcome["passed_attempts"] + failed_attempts
        unit_failure_rates.append({
            "subject_id": subject_id,
            "unit_no": unit_no,
            "unit": unit_meta["unit"],
            "quiz_attempts": len(unit_rows_for_no),
            "passed_runs": unit_outcome["passed_attempts"],
            "failed_runs": failed_attempts,
            "student_count": unit_outcome["students_with_activity"],
            "passed": unit_outcome["passed"],
            "failed": unit_outcome["failed"],
            "in_progress": unit_outcome["in_progress"],
            "completed_runs": completed_attempts,
            "failure_rate_pct": _percent(unit_outcome["failed"], completed_students),
        })
    student_outcomes.sort(key=lambda item: str(item["student_id"]))

    eligible_scores = [
        row["score_pct"] for row in serialized_runs if row["status"] in {"passed", "failed"}
    ]
    for summary in students.values():
        scores = [
            run["score_pct"]
            for run in runs_by_student.get(summary["student_id"], [])
            if run["status"] in {"passed", "failed"}
        ]
        summary["average_quiz_score_pct"] = round(sum(scores) / len(scores), 1) if scores else None

    graded_attempt_count = func.sum(
        case((Attempt.outcome.in_(GRADED_OUTCOMES), 1), else_=0)
    ).label("question_attempts")
    correct_count = func.sum(case((Attempt.outcome == "correct", 1), else_=0)).label("correct_answers")
    wrong_count = func.sum(case((Attempt.outcome == "wrong", 1), else_=0)).label("incorrect_answers")
    timeout_count = func.sum(case((Attempt.outcome == "timeout", 1), else_=0)).label("timeouts")
    question_rows = (
        db.session.query(
            User.id.label("student_id"),
            User.name.label("student_name"),
            User.email.label("student_email"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject_name"),
            Unit.id.label("unit_id"),
            Unit.unit_no,
            Unit.title.label("unit_title"),
            TopicBank.id.label("topic_bank_id"),
            TopicBank.name.label("subtopic"),
            Question.difficulty,
            graded_attempt_count,
            correct_count,
            wrong_count,
            timeout_count,
            func.coalesce(func.sum(Attempt.hints_viewed), 0).label("hint_usage_count"),
            func.coalesce(func.sum(Attempt.tab_switch_count), 0).label("tab_switch_count"),
            func.coalesce(func.sum(Attempt.time_taken_sec), 0).label("response_time_total"),
            func.count(Attempt.time_taken_sec).label("timed_attempt_count"),
        )
        .join(LevelRun, LevelRun.user_id == User.id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .join(Attempt, Attempt.run_id == LevelRun.id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
            Attempt.user_id == User.id,
            Question.q_type == "mcq",
            Question.difficulty.in_(DIFFICULTY_NAMES),
        )
        .group_by(
            User.id, User.name, User.email, Subject.id, Subject.name, Unit.id, Unit.unit_no,
            Unit.title, TopicBank.id, TopicBank.name, Question.difficulty,
        )
        .all()
    )

    wrong_history_rows = (
        db.session.query(
            Attempt.user_id,
            Question.topic_bank_id,
            func.count(func.distinct(case(
                (Attempt.outcome.in_(("wrong", "timeout")), Question.id), else_=None
            ))),
        )
        .join(Question, Question.id == Attempt.question_id)
        .join(User, User.id == Attempt.user_id)
        .join(LevelRun, LevelRun.id == Attempt.run_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(
            User.role == "student",
            Attempt.outcome.in_(GRADED_OUTCOMES),
            LevelRun.user_id == User.id,
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
        )
        .group_by(Attempt.user_id, Question.topic_bank_id)
        .all()
    )
    wrong_counts_by_student_topic = {
        (student_id, topic_bank_id): _count(count)
        for student_id, topic_bank_id, count in wrong_history_rows
    }
    performance = {}
    for row in question_rows:
        key = (row.student_id, row.subject_id, row.unit_id, row.topic_bank_id)
        item = performance.setdefault(
            key,
            {
                "student_id": row.student_id,
                "student_name": row.student_name,
                "subject_id": row.subject_id,
                "subject": row.subject_name,
                "unit_id": row.unit_id,
                "unit_no": row.unit_no,
                "unit": row.unit_title,
                "topic_bank_id": row.topic_bank_id,
                "subtopic": row.subtopic,
                "question_attempts": 0,
                "correct_answers": 0,
                "incorrect_answers": 0,
                "timeouts": 0,
                "incorrect_distinct_questions": 0,
                "accuracy_pct": None,
                "needs_revision": False,
                "status": "On track",
                "difficulty_breakdown": _base_difficulty_breakdown(),
                "quiz_runs": [],
                "quiz_attempts": 0,
                "passed_quiz_attempts": 0,
                "failed_quiz_attempts": 0,
                "average_quiz_score_pct": None,
                "hint_usage_count": 0,
                "tab_switch_count": 0,
                "response_time_total": 0,
                "timed_attempt_count": 0,
            },
        )
        attempts = _count(row.question_attempts)
        correct = _count(row.correct_answers)
        incorrect = _count(row.incorrect_answers)
        timeouts = _count(row.timeouts)
        bucket = item["difficulty_breakdown"][DIFFICULTY_NAMES[row.difficulty]]
        bucket["question_attempts"] += attempts
        bucket["correct_answers"] += correct
        bucket["incorrect_answers"] += incorrect
        bucket["timeouts"] += timeouts
        bucket["accuracy_pct"] = _percent(bucket["correct_answers"], bucket["question_attempts"])
        item["question_attempts"] += attempts
        item["correct_answers"] += correct
        item["incorrect_answers"] += incorrect
        item["timeouts"] += timeouts
        item["hint_usage_count"] += _count(row.hint_usage_count)
        item["tab_switch_count"] += _count(row.tab_switch_count)
        item["response_time_total"] += _count(row.response_time_total)
        item["timed_attempt_count"] += _count(row.timed_attempt_count)

    topic_run_rows = (
        db.session.query(
            User.id.label("student_id"),
            Subject.id.label("subject_id"),
            Unit.id.label("unit_id"),
            TopicBank.id.label("topic_bank_id"),
            LevelRun.id.label("run_id"),
            LevelRun.assessment_id.label("assessment_id"),
            LevelRun.status,
            LevelRun.score_pct,
            LevelRun.correct_count,
            LevelRun.answered_count,
            LevelRun.question_count,
            Level.level_no,
        )
        .join(LevelRun, LevelRun.user_id == User.id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .join(Attempt, Attempt.run_id == LevelRun.id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Syllabus.subject_id == subject_id,
            Syllabus.status == "processed",
            Syllabus.analysis_status == "completed",
            Attempt.user_id == User.id,
            Question.q_type == "mcq",
        )
        .distinct()
        .all()
    )
    for row in topic_run_rows:
        key = (row.student_id, row.subject_id, row.unit_id, row.topic_bank_id)
        item = performance.get(key)
        if item is None:
            continue
        if row.assessment_id is not None:
            if any(run.get("assessment_id") == row.assessment_id for run in item["quiz_runs"]):
                continue
            report = assessment_reports.get(row.assessment_id)
            if report is None:
                continue
            item["quiz_runs"].append({
                "run_id": None,
                "assessment_id": row.assessment_id,
                "quiz_label": report["quiz_label"],
                "status": report["status"],
                "score_pct": report["score_pct"],
                "correct_count": report["correct_count"],
                "answered_count": report["answered_count"],
                "question_count": report["question_count"],
                "sets": report["sets"],
            })
        else:
            item["quiz_runs"].append(
                {
                "run_id": row.run_id,
                "student_name": students[row.student_id]["student_name"],
                "quiz_label": quiz_label(row.level_no),
                "status": row.status,
                "score_pct": round(row.score_pct or 0, 1),
                "correct_count": _count(row.correct_count),
                "answered_count": _count(row.answered_count),
                "question_count": row.question_count,
                }
            )

    flagged_student_topics = set()
    for item in performance.values():
        item["accuracy_pct"] = _percent(item["correct_answers"], item["question_attempts"])
        item["average_response_time_sec"] = (
            round(item["response_time_total"] / item["timed_attempt_count"], 1)
            if item["timed_attempt_count"] else None
        )
        item["incorrect_distinct_questions"] = wrong_counts_by_student_topic.get(
            (item["student_id"], item["topic_bank_id"]), 0
        )
        evidence = answer_counts_by_topic(item["student_id"], [item["topic_bank_id"]], subject_id).get(item["topic_bank_id"], {})
        item["needs_revision"] = is_needs_revision(evidence.get("answered", 0), evidence.get("correct", 0))
        item["status"] = "Needs Revision" if item["needs_revision"] else "On track"
        item["quiz_runs"].sort(
            key=lambda run: (run.get("assessment_id") is not None, run.get("assessment_id") or run.get("run_id") or 0),
            reverse=True,
        )
        item["quiz_attempts"] = len(item["quiz_runs"])
        item["passed_quiz_attempts"] = sum(run["status"] == "passed" for run in item["quiz_runs"])
        item["failed_quiz_attempts"] = sum(run["status"] == "failed" for run in item["quiz_runs"])
        completed_scores = [
            run["score_pct"] for run in item["quiz_runs"]
            if run["status"] in {"passed", "failed"}
        ]
        item["average_quiz_score_pct"] = (
            round(sum(completed_scores) / len(completed_scores), 1) if completed_scores else None
        )
        student = students[item["student_id"]]
        for field in (
            "question_attempts", "correct_answers", "incorrect_answers", "timeouts",
            "hint_usage_count", "tab_switch_count",
        ):
            student[field] += item[field]
        if item["needs_revision"]:
            flagged_student_topics.add((item["student_id"], item["topic_bank_id"]))

    for student_id, _topic_bank_id in flagged_student_topics:
        students[student_id]["needs_revision_count"] += 1

    for student in students.values():
        student["accuracy_pct"] = _percent(student["correct_answers"], student["question_attempts"])

    performance_rows = sorted(
        performance.values(),
        key=lambda row: (
            row["student_name"].casefold(), row["subject"].casefold(),
            row["unit_no"], row["subtopic"].casefold(),
        ),
    )
    missed_question_rows = (
        db.session.query(
            Attempt.user_id.label("student_id"), Question.topic_bank_id,
            Question.hint, Question.explanation,
        )
        .join(Question, Question.id == Attempt.question_id)
        .join(LevelRun, LevelRun.id == Attempt.run_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(
            Syllabus.subject_id == subject_id, Syllabus.user_id == Attempt.user_id,
            Syllabus.status == "processed", Syllabus.analysis_status == "completed",
            Attempt.outcome.in_(("wrong", "timeout")), Question.q_type == "mcq",
        )
        .distinct()
        .all()
    )
    recommendations = {}
    for missed in missed_question_rows:
        key = (missed.student_id, missed.topic_bank_id)
        advice = recommendations.setdefault(key, [])
        for value in (missed.hint, missed.explanation):
            if value and value not in advice and len(advice) < 6:
                advice.append(value)
    for row in performance_rows:
        row["saved_learning_support"] = recommendations.get(
            (row["student_id"], row["topic_bank_id"]), []
        )
    all_graded = sum(student["question_attempts"] for student in students.values())
    all_correct = sum(student["correct_answers"] for student in students.values())
    terminal_run_count = sum(row["status"] in {"passed", "failed"} for row in serialized_runs)
    needs_revision_rows = [row for row in performance_rows if row["needs_revision"]]
    ml_insights = teacher_kmeans_insights(subject_id)
    for row in performance_rows:
        row["performance_cluster"] = ml_insights["by_student"].get(
            row["student_id"],
            {"status": ml_insights["performance_clusters"]["status"], "cluster_id": None,
             "label": None, "explanation": ml_insights["performance_clusters"]["message"]},
        )
    weakness_groups = {}
    for row in performance_rows:
        key = (row["subject_id"], row["unit_no"], row["topic_bank_id"])
        item = weakness_groups.setdefault(key, {
            "subject_id": row["subject_id"],
            "unit_no": row["unit_no"],
            "unit": row["unit"],
            "topic_bank_id": row["topic_bank_id"],
            "subtopic": row["subtopic"],
            "student_ids": set(),
            "student_names": set(),
            "question_attempts": 0,
            "correct_answers": 0,
            "incorrect_answers": 0,
            "incorrect_distinct_questions": 0,
            "needs_revision_students": 0,
        })
        item["student_ids"].add(row["student_id"])
        item["student_names"].add(row["student_name"])
        for field in (
            "question_attempts", "correct_answers", "incorrect_answers",
            "incorrect_distinct_questions",
        ):
            item[field] += row[field]
        item["needs_revision_students"] += int(row["needs_revision"])

    class_weaknesses = []
    for item in weakness_groups.values():
        item["student_count"] = len(item.pop("student_ids"))
        item["student_names"] = sorted(item["student_names"], key=str.casefold)
        item["accuracy_pct"] = _percent(item["correct_answers"], item["question_attempts"])
        if item["student_count"] < 2:
            item["classification"] = "individual_gap"
            item["message"] = "Individual learning gap; class-wide conclusions need attempts from more students."
        elif item["accuracy_pct"] is not None and item["accuracy_pct"] < 70:
            item["classification"] = "common_weakness"
            item["message"] = "Below 70% accuracy across multiple students."
        else:
            item["classification"] = "monitor"
            item["message"] = "Current accuracy is at least 70% across multiple students."
        class_weaknesses.append(item)
    class_weaknesses.sort(
        key=lambda item: (
            item["classification"] != "common_weakness",
            -item["incorrect_answers"],
            item["accuracy_pct"] if item["accuracy_pct"] is not None else 101,
        )
    )

    has_attempts = bool(serialized_runs or performance_rows)
    status_message = (
        "No processed syllabus is saved for this subject yet."
        if processed_syllabus_count == 0
        else "No quiz attempts have been saved for this subject yet."
        if not has_attempts
        else "Subject-filtered analytics are based on saved attempts and quiz runs."
    )

    return {
        "subject_id": subject.id,
        "subject": subject.name,
        "status": "ready" if has_attempts else "empty",
        "message": status_message,
        "has_processed_syllabi": processed_syllabus_count > 0,
        "processed_syllabus_count": processed_syllabus_count,
        "has_attempts": has_attempts,
        "summary": {
            "student_count": len(students),
            "quiz_attempts": len(serialized_runs),
            "passed_quiz_attempts": sum(row["status"] == "passed" for row in serialized_runs),
            "failed_quiz_attempts": sum(row["status"] == "failed" for row in serialized_runs),
            "passed_student_count": overall_outcome_counts["passed"],
            "failed_student_count": overall_outcome_counts["failed"],
            "in_progress_student_count": overall_outcome_counts["in_progress"],
            "no_assessment_student_count": overall_outcome_counts["no_data"],
            "students_with_failed_attempts": len({
                row["student_id"] for row in serialized_runs if row["status"] == "failed"
            }),
            "average_quiz_score_pct": (
                round(sum(eligible_scores) / terminal_run_count, 1) if terminal_run_count else None
            ),
            "question_attempts": all_graded,
            "correct_answers": all_correct,
            "accuracy_pct": _percent(all_correct, all_graded),
            "needs_revision_count": len(flagged_student_topics),
            "tab_switch_count": sum(student["tab_switch_count"] for student in students.values()),
            "hint_usage_count": sum(student["hint_usage_count"] for student in students.values()),
        },
        "students": sorted(students.values(), key=lambda row: row["student_name"].casefold()),
        "student_outcomes": student_outcomes,
        "unit_outcomes": unit_outcomes,
        "performance": performance_rows,
        "needs_revision": needs_revision_rows,
        "quiz_runs": serialized_runs,
        "class_weaknesses": class_weaknesses,
        "unit_failure_rates": unit_failure_rates,
        "ml": {
            "performance_clusters": ml_insights["performance_clusters"],
            # Keep the legacy response key for older clients; no risk model is run.
            "revision_risk": {
                "status": "insufficient_data_to_train",
                "message": "Revision-risk prediction is disabled. Use the rule-based Needs Revision result.",
            },
        },
    }
