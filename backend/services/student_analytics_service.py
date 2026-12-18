"""Student-facing analytics derived only from the signed-in student's records."""
from extensions import db
from models import Attempt, Level, LevelRun, Question, Subject, Syllabus, TopicBank, Unit, UnitAssessment
from services.gameplay_service import assessment_data
from services.level_service import quiz_label
from services.revision_service import answer_counts_by_topic, is_needs_revision


DIFFICULTY_NAMES = {1: "easy", 2: "moderate", 3: "hard"}
GRADED_OUTCOMES = ("correct", "wrong", "timeout")


def _percent(numerator, denominator):
    return round(numerator * 100 / denominator, 1) if denominator else None


def _difficulty_breakdown():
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


def student_analytics_overview(student_id, subject_id=None):
    """Return saved quiz and subtopic performance, optionally for one subject."""
    run_query = (
        db.session.query(
            LevelRun,
            Level.level_no,
            Subject.id.label("subject_id"),
            Subject.name.label("subject"),
            Unit.id.label("unit_id"),
            Unit.unit_no,
            Unit.title.label("unit"),
        )
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .filter(
            LevelRun.user_id == student_id,
            LevelRun.assessment_id.is_(None),
            Syllabus.user_id == student_id,
        )
    )
    if subject_id is not None:
        run_query = run_query.filter(Syllabus.subject_id == subject_id)
    run_rows = run_query.order_by(LevelRun.started_at.desc(), LevelRun.id.desc()).all()

    quiz_runs = []
    completed_scores = []
    for row in run_rows:
        run = row[0]
        quiz_runs.append({
            "run_id": run.id,
            "quiz_label": quiz_label(row.level_no),
            "subject_id": row.subject_id,
            "subject": row.subject,
            "unit_id": row.unit_id,
            "unit_no": row.unit_no,
            "unit": row.unit,
            "status": run.status,
            "score_pct": round(run.score_pct or 0, 1),
            "correct_count": run.correct_count,
            "answered_count": run.answered_count,
            "question_count": run.question_count,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        })
        if run.status in {"passed", "failed"}:
            completed_scores.append(run.score_pct or 0)

    assessment_query = (
        db.session.query(UnitAssessment, Subject.id.label("subject_id"), Subject.name.label("subject"), Unit.unit_no, Unit.title.label("unit"))
        .join(Unit, Unit.id == UnitAssessment.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .filter(
            UnitAssessment.user_id == student_id,
            Syllabus.user_id == student_id,
        )
    )
    if subject_id is not None:
        assessment_query = assessment_query.filter(Syllabus.subject_id == subject_id)
    assessment_rows = assessment_query.order_by(UnitAssessment.started_at.desc(), UnitAssessment.id.desc()).all()
    for row in assessment_rows:
        assessment = row[0]
        details = assessment_data(assessment)
        set_runs = [item for item in assessment.runs if item.set_number in (1, 2)]
        quiz_runs.append({
            "run_id": None,
            "assessment_id": assessment.id,
            "quiz_label": "Combined unit assessment",
            "subject_id": row.subject_id,
            "subject": row.subject,
            "unit_id": assessment.unit_id,
            "unit_no": row.unit_no,
            "unit": row.unit,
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
        })
        if assessment.status in {"passed", "failed"}:
            completed_scores.append(assessment.score_pct or 0)

    attempt_query = (
        db.session.query(
            Attempt.outcome,
            Attempt.time_taken_sec,
            Attempt.hints_viewed,
            Attempt.tab_switch_count,
            Question.id.label("question_id"),
            Question.difficulty,
            TopicBank.id.label("topic_bank_id"),
            TopicBank.name.label("subtopic"),
            Subject.id.label("subject_id"),
            Subject.name.label("subject"),
            Unit.id.label("unit_id"),
            Unit.unit_no,
            Unit.title.label("unit"),
        )
        .join(LevelRun, LevelRun.id == Attempt.run_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .join(Subject, Subject.id == Syllabus.subject_id)
        .join(Question, Question.id == Attempt.question_id)
        .join(TopicBank, TopicBank.id == Question.topic_bank_id)
        .filter(
            Attempt.user_id == student_id,
            LevelRun.user_id == student_id,
            Syllabus.user_id == student_id,
            Question.q_type == "mcq",
            Question.difficulty.in_(DIFFICULTY_NAMES),
            Attempt.outcome.in_(GRADED_OUTCOMES),
        )
    )
    if subject_id is not None:
        attempt_query = attempt_query.filter(Syllabus.subject_id == subject_id)
    attempt_rows = attempt_query.order_by(Attempt.started_at, Attempt.id).all()
    bank_ids = {row.topic_bank_id for row in attempt_rows}
    revision_counts = answer_counts_by_topic(student_id, bank_ids, subject_id=subject_id)

    subtopics = {}
    correct_total = 0
    response_seconds = []
    hint_usage_count = 0
    tab_switch_count = 0
    wrong_question_ids_by_bank = {}
    for row in attempt_rows:
        key = (row.subject_id, row.unit_id, row.topic_bank_id)
        item = subtopics.setdefault(key, {
            "subject_id": row.subject_id,
            "subject": row.subject,
            "unit_id": row.unit_id,
            "unit_no": row.unit_no,
            "unit": row.unit,
            "topic_bank_id": row.topic_bank_id,
            "subtopic": row.subtopic,
            "question_attempts": 0,
            "correct_answers": 0,
            "incorrect_answers": 0,
            "timeouts": 0,
            "hint_usage_count": 0,
            "tab_switch_count": 0,
            "response_time_seconds": [],
            "difficulty_breakdown": _difficulty_breakdown(),
        })
        item["question_attempts"] += 1
        bucket = item["difficulty_breakdown"][DIFFICULTY_NAMES[row.difficulty]]
        bucket["question_attempts"] += 1
        if row.outcome == "correct":
            item["correct_answers"] += 1
            bucket["correct_answers"] += 1
            correct_total += 1
        elif row.outcome == "wrong":
            item["incorrect_answers"] += 1
            bucket["incorrect_answers"] += 1
            wrong_question_ids_by_bank.setdefault(row.topic_bank_id, set()).add(row.question_id)
        else:
            item["timeouts"] += 1
            bucket["timeouts"] += 1
            wrong_question_ids_by_bank.setdefault(row.topic_bank_id, set()).add(row.question_id)

        item["hint_usage_count"] += row.hints_viewed or 0
        item["tab_switch_count"] += row.tab_switch_count or 0
        hint_usage_count += row.hints_viewed or 0
        tab_switch_count += row.tab_switch_count or 0
        if row.time_taken_sec is not None:
            item["response_time_seconds"].append(row.time_taken_sec)
            response_seconds.append(row.time_taken_sec)

    serialized_subtopics = []
    for key, item in subtopics.items():
        item["accuracy_pct"] = _percent(item["correct_answers"], item["question_attempts"])
        # A bank is the subtopic identity even if the same bank is linked from
        # more than one unit for this student.
        item["incorrect_distinct_questions"] = len(
            wrong_question_ids_by_bank.get(item["topic_bank_id"], set())
        )
        evidence = revision_counts.get(item["topic_bank_id"], {})
        item["needs_revision"] = is_needs_revision(evidence.get("answered", 0), evidence.get("correct", 0))
        item["average_response_time_sec"] = (
            round(sum(item["response_time_seconds"]) / len(item["response_time_seconds"]), 1)
            if item["response_time_seconds"] else None
        )
        item["why"] = (
            f"{item['correct_answers']} of {item['question_attempts']} graded answers were correct "
            f"({item['accuracy_pct']:.1f}% accuracy)."
        )
        for bucket in item["difficulty_breakdown"].values():
            bucket["accuracy_pct"] = _percent(bucket["correct_answers"], bucket["question_attempts"])
        del item["response_time_seconds"]
        serialized_subtopics.append(item)

    serialized_subtopics.sort(key=lambda row: (
        row["subject"].casefold(), row["unit_no"], row["subtopic"].casefold()
    ))
    question_attempts = len(attempt_rows)
    summary = {
        "quiz_attempts": len(quiz_runs),
        "passed_quiz_attempts": sum(item["status"] == "passed" for item in quiz_runs),
        "failed_quiz_attempts": sum(item["status"] == "failed" for item in quiz_runs),
        "in_progress_quiz_attempts": sum(item["status"] == "in_progress" for item in quiz_runs),
        "xp_earned": sum(item.get("xp_earned", 0) or 0 for item in quiz_runs),
        "average_quiz_score_pct": round(sum(completed_scores) / len(completed_scores), 1) if completed_scores else None,
        "question_attempts": question_attempts,
        "correct_answers": correct_total,
        "accuracy_pct": _percent(correct_total, question_attempts),
        "needs_revision_count": len({
            row["topic_bank_id"] for row in serialized_subtopics if row["needs_revision"]
        }),
        "hint_usage_count": hint_usage_count,
        "tab_switch_count": tab_switch_count,
        "average_response_time_sec": round(sum(response_seconds) / len(response_seconds), 1) if response_seconds else None,
    }
    return {
        "status": "ready" if question_attempts or quiz_runs else "empty",
        "message": (
            "Your saved quiz and question activity is shown below."
            if question_attempts or quiz_runs
            else "Analytics will appear after you complete questions in a quiz."
        ),
        "summary": summary,
        "quiz_runs": quiz_runs,
        "subtopics": serialized_subtopics,
    }
