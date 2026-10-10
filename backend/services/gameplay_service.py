"""Question delivery and scoring for saved MCQ bank records."""
from datetime import datetime
import random

from flask import current_app
from sqlalchemy import func

from extensions import db
from models import Attempt, LevelProgress, Question, User, UserQuestionHistory
from services.level_service import quiz_label, unit_has_passed


QUIZ_QUESTION_COUNT = 25
BASELINE_DIFFICULTY_PLAN = {1: 8, 2: 11, 3: 6}
DIFFICULTY_LABELS = {1: "Easy", 2: "Moderate", 3: "Hard"}
_HARD_SLOTS = {3, 7, 11, 15, 19, 23}
_EASY_SLOTS = {1, 4, 8, 12, 16, 20, 24, 25}
_PLANNED_DIFFICULTIES = tuple(
    3 if slot in _HARD_SLOTS else 1 if slot in _EASY_SLOTS else 2
    for slot in range(1, QUIZ_QUESTION_COUNT + 1)
)


def _elapsed_seconds(attempt, now=None):
    now = now or datetime.utcnow()
    started = attempt.started_at or now
    return max(0, int((now - started).total_seconds()))


def _candidate_questions(run):
    topic_bank_ids = [topic.topic_bank_id for topic in run.level.unit.topics]
    if not topic_bank_ids:
        return []
    seen = db.session.query(UserQuestionHistory.question_id).filter_by(user_id=run.user_id)
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
        Question.difficulty.in_(DIFFICULTY_LABELS),
        ~Question.id.in_(seen),
    ).all()


def unseen_question_count(level, user_id):
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return 0
    seen = db.session.query(UserQuestionHistory.question_id).filter_by(user_id=user_id)
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
        Question.difficulty.in_(DIFFICULTY_LABELS),
        ~Question.id.in_(seen),
    ).count()


def _previous_wrong_attempt(run, seq_no):
    if seq_no <= 1:
        return None
    return Attempt.query.filter_by(run_id=run.id, seq_no=seq_no - 1, outcome="wrong").first()


def _choose_question(run):
    questions = _candidate_questions(run)
    if not questions:
        return None, None, None, False

    seq_no = run.answered_count + 1
    planned_difficulty = planned_difficulty_for_seq(seq_no)

    previous_wrong = _previous_wrong_attempt(run, seq_no)
    if previous_wrong is not None:
        missed_question = previous_wrong.question
        easier_same_topic = [
            question for question in questions
            if question.topic_bank_id == missed_question.topic_bank_id
            and question.difficulty < missed_question.difficulty
        ]
        if easier_same_topic:
            easier_same_topic.sort(key=lambda question: question.difficulty, reverse=True)
            easiest_available_level = easier_same_topic[0].difficulty
            priority_questions = [
                question for question in easier_same_topic
                if question.difficulty == easiest_available_level
            ]
            return random.choice(priority_questions), planned_difficulty, easiest_available_level, True

    available_difficulties = {question.difficulty for question in questions}
    delivered_difficulty = (
        planned_difficulty
        if planned_difficulty in available_difficulties
        else min(available_difficulties, key=lambda value: (abs(value - planned_difficulty), value))
    )
    eligible = [question for question in questions if question.difficulty == delivered_difficulty]

    # Rotate topic banks by the student's served-question count for this run.
    bank_ids = sorted({question.topic_bank_id for question in eligible})
    offset = run.answered_count % len(bank_ids)
    bank_order = bank_ids[offset:] + bank_ids[:offset]
    chosen_bank = bank_order[0]
    question = random.choice([question for question in eligible if question.topic_bank_id == chosen_bank])
    return question, planned_difficulty, delivered_difficulty, False


def _is_adaptive_follow_up(run, attempt):
    previous_wrong = _previous_wrong_attempt(run, attempt.seq_no)
    return bool(
        previous_wrong is not None
        and attempt.question.topic_bank_id == previous_wrong.question.topic_bank_id
        and attempt.question.difficulty < previous_wrong.question.difficulty
    )


def _selection_message(planned_difficulty, delivered_difficulty, adaptive_follow_up=False):
    if adaptive_follow_up:
        return "After your incorrect answer, prioritizing an easier unseen question from the same subtopic."
    if planned_difficulty != delivered_difficulty:
        return (
            f"No unseen {DIFFICULTY_LABELS[planned_difficulty]} MCQ was available; "
            f"serving an unseen {DIFFICULTY_LABELS.get(delivered_difficulty, 'other')} question."
        )
    return None


def planned_difficulty_for_seq(seq_no):
    if seq_no < 1 or seq_no > QUIZ_QUESTION_COUNT:
        return 2
    return _PLANNED_DIFFICULTIES[seq_no - 1]


def available_difficulty_counts(level, user_id):
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return {difficulty: 0 for difficulty in DIFFICULTY_LABELS}
    seen = db.session.query(UserQuestionHistory.question_id).filter_by(user_id=user_id)
    rows = (
        db.session.query(Question.difficulty, func.count(Question.id))
        .filter(
            Question.topic_bank_id.in_(topic_bank_ids),
            Question.q_type == "mcq",
            Question.difficulty.in_(DIFFICULTY_LABELS),
            ~Question.id.in_(seen),
        )
        .group_by(Question.difficulty)
        .all()
    )
    counts = {difficulty: 0 for difficulty in DIFFICULTY_LABELS}
    counts.update(dict(rows))
    return counts


def _safe_question(question):
    return {
        "id": question.id,
        "q_type": question.q_type,
        "difficulty": question.difficulty,
        "story": question.story,
        "question_text": question.question_text,
        "options": question.options,
        "visual_type": question.visual_type,
        "visual_data": question.visual_data,
        "time_limit_sec": question.time_limit_sec,
        "topic": question.topic_bank.name,
    }


def serve_next(run):
    if run.status != "in_progress":
        return None, "This run has already finished."
    if run.answered_count >= run.question_count:
        finish_run(run)
        return None, None

    pending = Attempt.query.filter_by(run_id=run.id, outcome=None).order_by(Attempt.seq_no.desc()).first()
    if pending:
        remaining = max(0, pending.question.time_limit_sec - _elapsed_seconds(pending))
        planned = planned_difficulty_for_seq(pending.seq_no)
        delivered = pending.question.difficulty
        adaptive_follow_up = _is_adaptive_follow_up(run, pending)
        return {
            "finished": False,
            "attempt_id": pending.id,
            "seq_no": pending.seq_no,
            "progress": {"answered": run.answered_count, "total": run.question_count},
            "time_limit_sec": remaining,
            "planned_difficulty": DIFFICULTY_LABELS[planned],
            "delivered_difficulty": DIFFICULTY_LABELS.get(delivered, "Unknown"),
            "adaptive_follow_up": adaptive_follow_up,
            "difficulty_adjustment": _selection_message(planned, delivered, adaptive_follow_up),
            "question": _safe_question(pending.question),
        }, None

    question, planned_difficulty, delivered_difficulty, adaptive_follow_up = _choose_question(run)
    if question is None:
        finish_run(run)
        return None, None

    attempt = Attempt(
        run_id=run.id,
        user_id=run.user_id,
        level_id=run.level_id,
        question_id=question.id,
        seq_no=run.answered_count + 1,
        served_difficulty=question.difficulty,
        started_at=datetime.utcnow(),
    )
    db.session.add(attempt)
    db.session.add(UserQuestionHistory(user_id=run.user_id, question_id=question.id, run_id=run.id))
    db.session.commit()
    return {
        "finished": False,
        "attempt_id": attempt.id,
        "seq_no": attempt.seq_no,
        "progress": {"answered": run.answered_count, "total": run.question_count},
        "time_limit_sec": question.time_limit_sec,
        "planned_difficulty": DIFFICULTY_LABELS[planned_difficulty],
        "delivered_difficulty": DIFFICULTY_LABELS[delivered_difficulty],
        "adaptive_follow_up": adaptive_follow_up,
        "difficulty_adjustment": _selection_message(
            planned_difficulty, delivered_difficulty, adaptive_follow_up
        ),
        "question": _safe_question(question),
    }, None


def grade_attempt(attempt, answer, timed_out=False):
    if attempt.outcome is not None:
        return None, "This question has already been submitted."
    question = attempt.question
    elapsed = _elapsed_seconds(attempt)
    if timed_out and elapsed < question.time_limit_sec:
        return None, "The question time limit has not elapsed yet."
    if elapsed >= question.time_limit_sec:
        timed_out = True
    submitted = "" if answer is None else str(answer).strip()
    correct = False if timed_out else submitted.upper() == str(question.correct_option or "").upper()
    attempt.submitted_answer = submitted or None
    attempt.outcome = "timeout" if timed_out else ("correct" if correct else "wrong")
    attempt.is_correct = bool(correct)
    attempt.time_taken_sec = min(elapsed, question.time_limit_sec)
    attempt.submitted_at = datetime.utcnow()

    run = attempt.run
    run.answered_count += 1
    if correct:
        run.correct_count += 1
    run.score_pct = (run.correct_count / max(1, run.question_count)) * 100
    finished = run.answered_count >= run.question_count
    if finished:
        finish_run(run)
    db.session.commit()
    return {
        "attempt_id": attempt.id,
        "is_correct": bool(correct),
        "timed_out": bool(timed_out),
        "correct_answer": question.correct_option,
        "explanation": question.explanation,
        "score_pct": round(run.score_pct, 1),
        "answered_count": run.answered_count,
        "question_count": run.question_count,
        "run_finished": run.status != "in_progress",
        "result": result_data(run) if run.status != "in_progress" else None,
    }, None


def finish_run(run, exhausted=False):
    if run.status != "in_progress":
        return
    run.score_pct = (run.correct_count / max(1, run.question_count)) * 100
    pass_percent = current_app.config.get("PASS_PERCENT", 70)
    passed = run.answered_count >= run.question_count and run.score_pct >= pass_percent
    run.status = "passed" if passed else "failed"
    run.finished_at = datetime.utcnow()
    progress = LevelProgress.query.filter_by(user_id=run.user_id, level_id=run.level_id).first()
    if progress is None:
        progress = LevelProgress(user_id=run.user_id, level_id=run.level_id, status="unlocked")
        db.session.add(progress)
    progress.best_score_pct = max(progress.best_score_pct or 0, run.score_pct)
    if passed:
        progress.status = "passed"
        progress.passed_at = run.finished_at
        # New runs use a fixed mixed plan, so XP has no selectable-mode multiplier.
        multiplier = 1
        bonus = 50 if progress.runs_count == 1 else 0
        run.xp_earned = int(10 * run.correct_count * multiplier) + bonus
        user = db.session.get(User, run.user_id)
        user.total_xp += run.xp_earned


def result_data(run, exhausted=False):
    return {
        "run_id": run.id,
        "level_id": run.level_id,
        "quiz_label": quiz_label(run.level.level_no),
        "unit_complete": unit_has_passed(run.user_id, run.level.unit_id),
        "status": run.status,
        "answered_count": run.answered_count,
        "question_count": run.question_count,
        "correct_count": run.correct_count,
        "score_pct": round(run.score_pct or 0, 1),
        "passed": run.status == "passed",
        "xp_earned": run.xp_earned,
        "questions_exhausted": exhausted,
        "message": "You've completed every question in this unit." if exhausted else None,
    }
