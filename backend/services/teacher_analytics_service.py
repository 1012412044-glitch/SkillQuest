"""Teacher-facing performance summaries derived from saved MCQ attempts."""
from sqlalchemy import case, func

from extensions import db
from models import Attempt, Level, LevelRun, Question, Subject, Syllabus, TopicBank, Unit, User
from services.level_service import quiz_label
from services.revision_service import NEEDS_REVISION_THRESHOLD
from services.teacher_ml_service import teacher_ml_insights


DIFFICULTY_NAMES = {1: "easy", 2: "moderate", 3: "hard"}
GRADED_OUTCOMES = ("correct", "wrong", "timeout")


def _count(value):
    return int(value or 0)


def _percent(correct, total):
    return round(correct * 100 / total, 1) if total else None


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


def teacher_analytics_overview():
    """Build real class, student, quiz-run and subject/unit/subtopic summaries."""
    students = {
        user.id: {
            "student_id": user.id,
            "student_name": user.name,
            "quiz_attempts": 0,
            "passed_quiz_attempts": 0,
            "failed_quiz_attempts": 0,
            "in_progress_quiz_attempts": 0,
            "average_quiz_score_pct": None,
            "question_attempts": 0,
            "correct_answers": 0,
            "incorrect_answers": 0,
            "timeouts": 0,
            "accuracy_pct": None,
            "needs_revision_count": 0,
            "hint_usage_count": 0,
            "tab_switch_count": 0,
        }
        for user in User.query.filter_by(role="student").order_by(User.name.asc()).all()
    }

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
        .join(Subject, Subject.id == Unit.subject_id)
        .filter(User.role == "student", Syllabus.user_id == User.id)
        .order_by(LevelRun.started_at.desc(), LevelRun.id.desc())
        .all()
    )

    runs_by_student = {student_id: [] for student_id in students}
    serialized_runs = []
    for row in run_rows:
        run = {
            "run_id": row.id,
            "student_id": row.user_id,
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

    eligible_scores = [
        row.score_pct or 0 for row in run_rows if row.status in {"passed", "failed"}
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
        )
        .join(LevelRun, LevelRun.user_id == User.id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Unit.subject_id)
        .join(Attempt, Attempt.run_id == LevelRun.id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
            Attempt.user_id == User.id,
            Question.q_type == "mcq",
            Question.difficulty.in_(DIFFICULTY_NAMES),
        )
        .group_by(
            User.id, User.name, Subject.id, Subject.name, Unit.id, Unit.unit_no,
            Unit.title, TopicBank.id, TopicBank.name, Question.difficulty,
        )
        .all()
    )

    wrong_history_rows = (
        db.session.query(
            Attempt.user_id,
            Question.topic_bank_id,
            func.count(func.distinct(Question.id)),
        )
        .join(Question, Question.id == Attempt.question_id)
        .join(User, User.id == Attempt.user_id)
        .filter(
            User.role == "student",
            Attempt.outcome == "wrong",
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

    topic_run_rows = (
        db.session.query(
            User.id.label("student_id"),
            Subject.id.label("subject_id"),
            Unit.id.label("unit_id"),
            TopicBank.id.label("topic_bank_id"),
            LevelRun.id.label("run_id"),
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
        .join(Subject, Subject.id == Unit.subject_id)
        .join(Attempt, Attempt.run_id == LevelRun.id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            User.role == "student",
            Syllabus.user_id == User.id,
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
        item["quiz_runs"].append(
            {
                "run_id": row.run_id,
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
        item["incorrect_distinct_questions"] = wrong_counts_by_student_topic.get(
            (item["student_id"], item["topic_bank_id"]), 0
        )
        item["needs_revision"] = item["incorrect_distinct_questions"] >= NEEDS_REVISION_THRESHOLD
        item["status"] = "Needs Revision" if item["needs_revision"] else "On track"
        item["quiz_runs"].sort(key=lambda run: run["run_id"], reverse=True)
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
    all_graded = sum(student["question_attempts"] for student in students.values())
    all_correct = sum(student["correct_answers"] for student in students.values())
    terminal_run_count = sum(row.status in {"passed", "failed"} for row in run_rows)
    needs_revision_rows = [row for row in performance_rows if row["needs_revision"]]
    ml_insights = teacher_ml_insights()
    for row in performance_rows:
        ml_row = ml_insights["by_student_topic"].get(
            f"{row['student_id']}:{row['topic_bank_id']}"
        )
        if ml_row is not None:
            row["revision_risk_prediction"] = ml_row["revision_risk"]
            row["performance_cluster"] = ml_row["performance_cluster"]
        else:
            row["revision_risk_prediction"] = {
                "status": "insufficient_data_to_train",
                "probability": None,
                "category": None,
                "message": ml_insights["revision_risk"]["message"],
            }
            row["performance_cluster"] = {
                "status": ml_insights["performance_clusters"]["status"],
                "cluster_id": None,
                "label": None,
                "explanation": ml_insights["performance_clusters"]["message"],
                "message": ml_insights["performance_clusters"]["message"],
            }

    return {
        "summary": {
            "student_count": len(students),
            "quiz_attempts": len(run_rows),
            "passed_quiz_attempts": sum(row.status == "passed" for row in run_rows),
            "failed_quiz_attempts": sum(row.status == "failed" for row in run_rows),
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
        "performance": performance_rows,
        "needs_revision": needs_revision_rows,
        "quiz_runs": serialized_runs,
        "ml": {
            "revision_risk": ml_insights["revision_risk"],
            "performance_clusters": ml_insights["performance_clusters"],
        },
    }
