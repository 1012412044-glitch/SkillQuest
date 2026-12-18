"""Question delivery and scoring for saved MCQ bank records."""
from datetime import datetime
from copy import deepcopy
import random

from flask import current_app
from sqlalchemy import case, func, or_
from sqlalchemy.orm.attributes import flag_modified

from extensions import db
from models import Attempt, Level, LevelProgress, LevelRun, Question, UnitAssessment, User, UserQuestionHistory
from services.level_service import quiz_label, set_label, unit_has_passed


QUIZ_QUESTION_COUNT = 25
UNIT_ASSESSMENT_QUESTION_COUNT = 50
UNIT_ASSESSMENT_PASS_COUNT = 36
BASELINE_DIFFICULTY_PLAN = {1: 8, 2: 11, 3: 6}
DIFFICULTY_LABELS = {1: "Easy", 2: "Moderate", 3: "Hard"}
DIFFICULTY_TIME_LIMITS = {1: 120, 2: 180, 3: 300}
HINT_XP_COST = 10
MAX_HINTS_PER_SET = 5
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


def difficulty_time_limit(question):
    return DIFFICULTY_TIME_LIMITS.get(question.difficulty, question.time_limit_sec or 180)


def _safe_visual_data(value):
    private_keys = {
        "answer", "correct", "correctanswer", "correctoption", "explanation",
        "expectedanswer", "expectedoutput", "referencesolution", "solution", "testcases",
    }
    if isinstance(value, dict):
        return {
            key: _safe_visual_data(item)
            for key, item in value.items()
            if "".join(character for character in str(key).casefold() if character.isalnum())
            not in private_keys
        }
    if isinstance(value, list):
        return [_safe_visual_data(item) for item in value]
    return value


def _hint_usage(run):
    query = db.session.query(func.count(Attempt.id)).filter(Attempt.hints_viewed > 0)
    if run.assessment_id is not None and run.set_number is not None:
        query = query.join(LevelRun, LevelRun.id == Attempt.run_id).filter(
            LevelRun.assessment_id == run.assessment_id,
            LevelRun.set_number == run.set_number,
        )
    else:
        query = query.filter(Attempt.run_id == run.id)
    return int(query.scalar() or 0)


def _candidate_questions(run):
    topic_bank_ids = list({topic.topic_bank_id for topic in run.level.unit.topics})
    if not topic_bank_ids:
        return []
    seen = _excluded_question_ids(run.user_id)
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
        Question.difficulty.in_(DIFFICULTY_LABELS),
        ~Question.id.in_(seen),
    ).all()


def _excluded_question_ids(user_id):
    return (db.session.query(UserQuestionHistory.question_id)
            .outerjoin(LevelRun, LevelRun.id == UserQuestionHistory.run_id)
            .filter(UserQuestionHistory.user_id == user_id)
            .filter(or_(UserQuestionHistory.answered_at.isnot(None), LevelRun.status == "in_progress")))


def _has_stored_visual(question):
    visual_type = (question.visual_type or "none").casefold()
    return visual_type != "none" and bool(question.visual_data)


def unseen_question_count(level, user_id):
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return 0
    seen = _excluded_question_ids(user_id)
    return Question.query.filter(
        Question.topic_bank_id.in_(topic_bank_ids),
        Question.q_type == "mcq",
        Question.difficulty.in_(DIFFICULTY_LABELS),
        ~Question.id.in_(seen),
    ).count()


def unseen_question_counts_by_topic(level, user_id):
    topic_bank_ids = [topic.topic_bank_id for topic in level.unit.topics]
    if not topic_bank_ids:
        return {}
    seen = _excluded_question_ids(user_id)
    rows = (db.session.query(Question.topic_bank_id, func.count(Question.id))
            .filter(Question.topic_bank_id.in_(topic_bank_ids), Question.q_type == "mcq",
                    Question.difficulty.in_(DIFFICULTY_LABELS), ~Question.id.in_(seen))
            .group_by(Question.topic_bank_id).all())
    return {bank_id: count for bank_id, count in rows}


def _previous_wrong_attempt(run, seq_no):
    if seq_no <= 1:
        return None
    return Attempt.query.filter_by(run_id=run.id, seq_no=seq_no - 1, outcome="wrong").first()


def _unique_unit_topics(unit):
    topics = {}
    for topic in sorted(unit.topics, key=lambda item: item.id):
        topics.setdefault(topic.topic_bank_id, topic)
    return list(topics.values())


def build_slot_plan(unit, set_number, difficulty_mode, pool_bank_ids=None, question_count=QUIZ_QUESTION_COUNT, user_id=None, first_set_plan=None):
    """Create a deterministic quota plan; questions themselves remain selected at serve time."""
    if difficulty_mode not in {"mixed", "progressive"}:
        difficulty_mode = "progressive"
    topics = _unique_unit_topics(unit)
    if pool_bank_ids is not None:
        allowed = set(pool_bank_ids)
        topics = [topic for topic in topics if topic.topic_bank_id in allowed]
    total_topics = len(topics)
    if not total_topics:
        return None

    if total_topics > question_count:
        offset = ((set_number - 1) * question_count) % total_topics
        selected = (topics[offset:] + topics[:offset])[:question_count]
        quotas = {topic.topic_bank_id: 1 for topic in selected}
        topics = selected
    else:
        base, extra = divmod(question_count, total_topics)
        quotas = {topic.topic_bank_id: base for topic in topics}
        ordered = topics[set_number - 1:] + topics[:set_number - 1]
        # Needs Revision banks receive the remainder before rotation order.
        from services.revision_service import answer_counts_by_topic, is_needs_revision
        evidence = answer_counts_by_topic(
            user_id or 0,
            topic_bank_ids=[topic.topic_bank_id for topic in topics],
        ) if user_id else {}
        revision_flags = {topic.topic_bank_id: is_needs_revision(
            evidence.get(topic.topic_bank_id, {}).get("answered", 0),
            evidence.get(topic.topic_bank_id, {}).get("correct", 0),
        ) for topic in topics}
        first_extras = set()
        if set_number == 2 and first_set_plan:
            first_quotas = first_set_plan.get("topic_quota", {})
            first_extras = {topic.topic_bank_id for topic in topics
                            if int(first_quotas.get(str(topic.topic_bank_id), 0)) > question_count // total_topics}
        ordered.sort(key=lambda topic: (
            (topic.topic_bank_id in first_extras) if set_number == 2 else False,
            not revision_flags[topic.topic_bank_id],
            (topics.index(topic) - (set_number - 1)) % total_topics,
        ))
        for topic in ordered[:extra]:
            quotas[topic.topic_bank_id] += 1

    def difficulty_for(seq):
        if difficulty_mode == "mixed":
            return planned_difficulty_for_seq(seq)
        if set_number == 1:
            return 1
        moderate_count = int(current_app.config.get("SET2_MODERATE_COUNT", 15))
        moderate_count = min(question_count, max(0, (question_count * moderate_count + 12) // 25))
        return 2 if seq <= moderate_count else 3

    positions = list(range(1, question_count + 1))
    sorted_positions = sorted(positions, key=lambda seq: (difficulty_for(seq), seq))
    topic_by_id = {topic.topic_bank_id: topic for topic in topics}
    remaining = dict(quotas)
    pointer = 0
    assigned = {}
    bank_order = [topic.topic_bank_id for topic in topics]
    for seq in sorted_positions:
        for step in range(len(bank_order)):
            index = (pointer + step) % len(bank_order)
            bank_id = bank_order[index]
            if remaining[bank_id] > 0:
                assigned[seq] = topic_by_id[bank_id]
                remaining[bank_id] -= 1
                pointer = (index + 1) % len(bank_order)
                break

    slots = []
    for seq in positions:
        topic = assigned.get(seq)
        if topic is not None:
            slots.append({"seq": seq, "topic_bank_id": topic.topic_bank_id,
                          "topic_name": topic.name, "planned": difficulty_for(seq),
                          "status": "pending", "question_id": None})
    return {"version": 1, "set_number": set_number, "difficulty_mode": difficulty_mode,
            "topic_quota": {str(key): value for key, value in quotas.items()},
            "slots": slots, "redistributed": []}


def _slot_for_seq(run, seq_no):
    plan = run.slot_plan
    if not isinstance(plan, dict):
        return None
    return next((slot for slot in plan.get("slots", []) if slot.get("seq") == seq_no), None)


def _unit_topic_label(run, bank_id):
    topics = sorted((topic for topic in run.level.unit.topics if topic.topic_bank_id == bank_id),
                    key=lambda item: item.id)
    return topics[0].name if topics else run.level.unit.topics[0].name


def _pending_wrong_count(run):
    return Attempt.query.filter_by(run_id=run.id).filter(Attempt.outcome.in_(["wrong", "timeout"])).count()


def adaptive_offer_due(run):
    if not isinstance(run.slot_plan, dict) or run.easy_moderate_mode or run.adaptive_prompt_answer is not None:
        return False
    # Mixed mode is the compatibility path for the pre-change selector and its
    # existing run semantics. Student prompts belong to the progressive mode.
    if run.slot_plan.get("difficulty_mode") != "progressive":
        return False
    if run.status != "in_progress" or run.answered_count >= run.question_count:
        return False
    threshold = int(current_app.config.get("ADAPTIVE_WRONG_THRESHOLD", 5))
    if _pending_wrong_count(run) <= threshold:
        return False
    return any(slot.get("status") == "pending" and slot.get("planned") == 3
               for slot in run.slot_plan.get("slots", []))


def _topic_accuracy_for_unit(unit, user_id):
    rows = db.session.query(Question.topic_bank_id, Attempt.outcome).join(
        Attempt, Attempt.question_id == Question.id
    ).join(LevelRun, LevelRun.id == Attempt.run_id).join(
        Level, Level.id == LevelRun.level_id
    ).filter(Attempt.user_id == user_id, LevelRun.user_id == user_id,
             Level.unit_id == unit.id,
             Attempt.outcome.in_(["correct", "wrong", "timeout"])).all()
    result = {}
    for bank_id, outcome in rows:
        if bank_id not in {topic.topic_bank_id for topic in unit.topics}:
            continue
        stats = result.setdefault(bank_id, [0, 0])
        stats[1] += 1
        stats[0] += outcome == "correct"
    return {bank_id: correct / total for bank_id, (correct, total) in result.items() if total}


def _select_from_bank(questions, bank_id, planned_difficulty, allowed_difficulties=None, run=None):
    eligible = [q for q in questions if q.topic_bank_id == bank_id]
    if allowed_difficulties is not None:
        eligible = [q for q in eligible if q.difficulty in allowed_difficulties]
    if not eligible:
        return None, None
    available = {q.difficulty for q in eligible}
    delivered = planned_difficulty if planned_difficulty in available else min(
        available, key=lambda value: (abs(value - planned_difficulty), value)
    )
    matching = [q for q in eligible if q.difficulty == delivered]
    if matching and run is not None and run.set_number in (1, 2):
        wants_visual = run.set_number == 2
        preferred = [q for q in matching if _has_stored_visual(q) == wants_visual]
        if preferred:
            matching = preferred
    return random.choice(matching), delivered


def _topic_easier_accepted(run, bank_id):
    easier_topics = (run.slot_plan or {}).get("easier_topics", {})
    return bool(easier_topics.get(str(bank_id), {}).get("accepted"))


def _has_future_topic_questions_to_ease(run, bank_id):
    """Only offer an easier topic preference when a later slot can use it."""
    plan = run.slot_plan
    if not isinstance(plan, dict):
        return False
    return any(
        slot.get("status") == "pending"
        and str(slot.get("topic_bank_id")) == str(bank_id)
        and int(slot.get("planned") or 1) > 1
        for slot in plan.get("slots", [])
    )


def _choose_question(run):
    questions = _candidate_questions(run)
    if not questions:
        return None, None, None, False, _slot_for_seq(run, run.answered_count + 1)

    seq_no = run.answered_count + 1
    slot = _slot_for_seq(run, seq_no)
    planned_difficulty = slot.get("planned") if slot else planned_difficulty_for_seq(seq_no)
    allowed_difficulties = None
    if slot and run.slot_plan.get("difficulty_mode") == "progressive":
        allowed_difficulties = {1} if run.set_number == 1 else {2, 3}
    if run.easy_moderate_mode:
        allowed_difficulties = {1, 2}
        if planned_difficulty == 3:
            planned_difficulty = 2
    base_allowed_difficulties = allowed_difficulties
    base_planned_difficulty = planned_difficulty

    if slot:
        target_bank = slot.get("topic_bank_id")
        target_easier_accepted = _topic_easier_accepted(run, target_bank)
        target_allowed_difficulties = {1} if target_easier_accepted else base_allowed_difficulties
        target_planned_difficulty = 1 if target_easier_accepted else base_planned_difficulty
        previous_wrong = _previous_wrong_attempt(run, seq_no)
        if previous_wrong is not None:
            missed = previous_wrong.question
            missed_allowed = {1} if _topic_easier_accepted(run, missed.topic_bank_id) else base_allowed_difficulties
            easier = [q for q in questions if q.topic_bank_id == missed.topic_bank_id
                      and q.difficulty < missed.difficulty
                      and (missed_allowed is None or q.difficulty in missed_allowed)]
            pending_for_missed_bank = next((candidate for candidate in run.slot_plan.get("slots", [])
                                            if candidate.get("status") == "pending"
                                            and candidate.get("seq", 0) > seq_no
                                            and candidate.get("topic_bank_id") == missed.topic_bank_id), None)
            if easier and (missed.topic_bank_id == target_bank or pending_for_missed_bank is not None):
                easier.sort(key=lambda q: q.difficulty, reverse=True)
                picked_level = easier[0].difficulty
                question = random.choice([q for q in easier if q.difficulty == picked_level])
                slot["served_topic_bank_id"] = question.topic_bank_id
                slot["served_topic_name"] = _unit_topic_label(run, question.topic_bank_id)
                slot["status"] = "served"
                slot["question_id"] = question.id
                if pending_for_missed_bank is not None and missed.topic_bank_id != target_bank:
                    pending_for_missed_bank["topic_bank_id"] = target_bank
                    pending_for_missed_bank["topic_name"] = next(
                        (candidate.get("topic_name") for candidate in run.slot_plan["slots"]
                         if candidate.get("topic_bank_id") == target_bank),
                        run.level.unit.topics[0].name,
                    )
                run.slot_plan = deepcopy(run.slot_plan)
                flag_modified(run, "slot_plan")
                return question, planned_difficulty, picked_level, True, slot
        same_topic, delivered = _select_from_bank(
            questions, target_bank, target_planned_difficulty,
            target_allowed_difficulties, run,
        )
        if same_topic is not None:
            return same_topic, target_planned_difficulty, delivered, False, slot
        # A shortage first falls back to another available difficulty in the same subtopic.
        target_fallback_allowed = base_allowed_difficulties if run.easy_moderate_mode else None
        same_topic, delivered = _select_from_bank(
            questions, target_bank, target_planned_difficulty,
            target_fallback_allowed, run,
        )
        if same_topic is not None:
            # Progressive rules only relax the set's allowed difficulties when that bank has no legal choice.
            return same_topic, target_planned_difficulty, delivered, False, slot
        pool_ids = {int(key) for key in run.slot_plan.get("topic_quota", {})}
        pool_candidates = [q for q in questions if q.topic_bank_id in pool_ids]
        other_pool = sorted({q.topic_bank_id for q in pool_candidates},
                            key=lambda bank_id: (-sum(q.topic_bank_id == bank_id for q in pool_candidates), bank_id))
        selected = None
        for bank_id in other_pool:
            if bank_id == target_bank:
                continue
            bank_easier_accepted = _topic_easier_accepted(run, bank_id)
            bank_planned = 1 if bank_easier_accepted else base_planned_difficulty
            bank_allowed = {1} if bank_easier_accepted else base_allowed_difficulties
            selected, delivered = _select_from_bank(pool_candidates, bank_id, bank_planned, bank_allowed, run)
            if selected is None and bank_easier_accepted:
                selected, delivered = _select_from_bank(
                    pool_candidates, bank_id, bank_planned,
                    base_allowed_difficulties if run.easy_moderate_mode else None, run,
                )
            if selected:
                break
        if selected is None:
            unit_banks = {topic.topic_bank_id for topic in run.level.unit.topics}
            accuracy = _topic_accuracy_for_unit(run.level.unit, run.user_id)
            outside = sorted({q.topic_bank_id for q in questions if q.topic_bank_id in unit_banks and q.topic_bank_id not in pool_ids},
                             key=lambda bank_id: (accuracy.get(bank_id, 0), bank_id))
            for bank_id in outside:
                bank_easier_accepted = _topic_easier_accepted(run, bank_id)
                bank_planned = 1 if bank_easier_accepted else base_planned_difficulty
                bank_allowed = {1} if bank_easier_accepted else base_allowed_difficulties
                selected, delivered = _select_from_bank(questions, bank_id, bank_planned, bank_allowed, run)
                if selected is None and bank_easier_accepted:
                    selected, delivered = _select_from_bank(
                        questions, bank_id, bank_planned,
                        base_allowed_difficulties if run.easy_moderate_mode else None, run,
                    )
                if selected:
                    break
        if selected is None:
            for bank_id in sorted({q.topic_bank_id for q in questions}):
                bank_easier_accepted = _topic_easier_accepted(run, bank_id)
                bank_planned = 1 if bank_easier_accepted else base_planned_difficulty
                bank_allowed = {1} if bank_easier_accepted else (
                    base_allowed_difficulties if run.easy_moderate_mode else None
                )
                selected, delivered = _select_from_bank(
                    questions, bank_id, bank_planned, bank_allowed, run,
                )
                if selected is None and bank_easier_accepted:
                    selected, delivered = _select_from_bank(
                        questions, bank_id, bank_planned,
                        base_allowed_difficulties if run.easy_moderate_mode else None, run,
                    )
                if selected:
                    break
        if selected is None:
            return None, None, None, False, slot
        selected_topic = _unit_topic_label(run, selected.topic_bank_id)
        slot["served_topic_bank_id"] = selected.topic_bank_id
        slot["served_topic_name"] = selected_topic
        slot["status"] = "served"
        slot["question_id"] = selected.id
        note = f"Not enough questions are ready for {slot.get('topic_name')}; this question is from {selected_topic}."
        run.slot_plan.setdefault("redistributed", []).append({"seq": seq_no, "from": target_bank,
                                                               "to": selected.topic_bank_id, "note": note})
        db.session.add(run)
        flag_modified(run, "slot_plan")
        return selected, planned_difficulty, delivered, False, slot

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
            return random.choice(priority_questions), planned_difficulty, easiest_available_level, True, None

    available_difficulties = {question.difficulty for question in questions}
    delivered_difficulty = (
        planned_difficulty
        if planned_difficulty in available_difficulties
        else min(available_difficulties, key=lambda value: (abs(value - planned_difficulty), value))
    )
    eligible = [question for question in questions if question.difficulty == delivered_difficulty]
    if run.set_number in (1, 2):
        wants_visual = run.set_number == 2
        preferred = [
            question for question in eligible
            if _has_stored_visual(question) == wants_visual
        ]
        if preferred:
            eligible = preferred

    # Rotate topic banks by the student's served-question count for this run.
    bank_ids = sorted({question.topic_bank_id for question in eligible})
    offset = run.answered_count % len(bank_ids)
    bank_order = bank_ids[offset:] + bank_ids[:offset]
    chosen_bank = bank_order[0]
    question = random.choice([question for question in eligible if question.topic_bank_id == chosen_bank])
    return question, planned_difficulty, delivered_difficulty, False, None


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
    seen = _excluded_question_ids(user_id)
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
        "visual_data": _safe_visual_data(question.visual_data or {}),
        "time_limit_sec": difficulty_time_limit(question),
        "topic": question.topic_bank.name,
    }


def serve_next(run):
    if run.status != "in_progress":
        return None, "This run has already finished."
    if run.answered_count >= run.question_count:
        finish_run(run)
        return None, None

    pending_topic_offer = _pending_topic_easier_offer(run)
    if pending_topic_offer is not None:
        return {"finished": False, "attempt_id": None, "question": None,
                "pending_topic_offer": pending_topic_offer}, None

    if adaptive_offer_due(run):
        threshold = int(current_app.config.get("ADAPTIVE_WRONG_THRESHOLD", 5))
        return {"finished": False, "attempt_id": None, "question": None,
                "pending_offer": {
                    "message": f"You have at least {threshold + 1} incorrect or timed-out answers in this set. Switch to Easy and Moderate questions for the rest of this set?",
                    "accept": "Yes, switch to Easy and Moderate",
                    "decline": "No, keep the current questions",
                }}, None

    pending = Attempt.query.filter_by(run_id=run.id, outcome=None).order_by(Attempt.seq_no.desc()).first()
    if pending:
        limit = difficulty_time_limit(pending.question)
        remaining = max(0, limit - _elapsed_seconds(pending))
        slot = _slot_for_seq(run, pending.seq_no)
        planned = slot.get("planned") if slot else planned_difficulty_for_seq(pending.seq_no)
        delivered = pending.question.difficulty
        adaptive_follow_up = _is_adaptive_follow_up(run, pending)
        return {
            "finished": False,
            "attempt_id": pending.id,
            "tab_switch_count": pending.tab_switch_count,
            "seq_no": pending.seq_no,
            "progress": {"answered": run.answered_count, "total": run.question_count},
            "time_limit_sec": remaining,
            "time_limit_total_sec": limit,
            "difficulty": DIFFICULTY_LABELS.get(pending.question.difficulty, "Unknown"),
            "set_number": run.set_number,
            "set_label": set_label(run.set_number) if run.set_number else None,
            "assessment_id": run.assessment_id,
            "hints_remaining": max(0, MAX_HINTS_PER_SET - _hint_usage(run)),
            "hint_cost_xp": HINT_XP_COST,
            "xp_balance": run.user.total_xp,
            "planned_difficulty": DIFFICULTY_LABELS[planned],
            "delivered_difficulty": DIFFICULTY_LABELS.get(delivered, "Unknown"),
            "adaptive_follow_up": adaptive_follow_up,
            "difficulty_adjustment": _selection_message(planned, delivered, adaptive_follow_up),
            "topic": {"id": pending.question.topic_bank_id, "name": _unit_topic_label(run, pending.question.topic_bank_id)},
            "redistribution_note": next((entry.get("note") for entry in (run.slot_plan or {}).get("redistributed", []) if entry.get("seq") == pending.seq_no), None),
            "set_progress": _set_progress(run, pending.seq_no),
            "coverage": _coverage(run),
            "easy_moderate_mode": run.easy_moderate_mode,
            "question": _safe_question(pending.question),
        }, None

    question, planned_difficulty, delivered_difficulty, adaptive_follow_up, slot = _choose_question(run)
    if question is None:
        finish_run(run, exhausted=run.answered_count < run.question_count)
        return None, None

    if slot is not None and slot.get("status") == "pending":
        slot["status"] = "served"
        slot["question_id"] = question.id
        slot["served_topic_bank_id"] = question.topic_bank_id
        slot["served_topic_name"] = _unit_topic_label(run, question.topic_bank_id)
        run.slot_plan = deepcopy(run.slot_plan)
        flag_modified(run, "slot_plan")

    attempt = Attempt(
        run_id=run.id,
        user_id=run.user_id,
        level_id=run.level_id,
        question_id=question.id,
        seq_no=run.answered_count + 1,
        served_difficulty=question.difficulty,
        started_at=datetime.utcnow(),
    )
    if slot is not None:
        # Assign a fresh JSON value before commit so nested mutations persist.
        run.slot_plan = deepcopy(run.slot_plan)
        flag_modified(run, "slot_plan")
    db.session.add(attempt)
    history = UserQuestionHistory.query.filter_by(
        user_id=run.user_id, question_id=question.id
    ).first()
    if history is None:
        history = UserQuestionHistory(user_id=run.user_id, question_id=question.id, run_id=run.id)
        db.session.add(history)
    else:
        history.run_id = run.id
        history.seen_at = datetime.utcnow()
        history.answered_at = None
    db.session.commit()
    return {
        "finished": False,
        "attempt_id": attempt.id,
        "tab_switch_count": attempt.tab_switch_count,
        "seq_no": attempt.seq_no,
        "progress": {"answered": run.answered_count, "total": run.question_count},
        "time_limit_sec": difficulty_time_limit(question),
        "time_limit_total_sec": difficulty_time_limit(question),
        "difficulty": DIFFICULTY_LABELS.get(question.difficulty, "Unknown"),
        "set_number": run.set_number,
        "set_label": set_label(run.set_number) if run.set_number else None,
        "assessment_id": run.assessment_id,
        "hints_remaining": max(0, MAX_HINTS_PER_SET - _hint_usage(run)),
        "hint_cost_xp": HINT_XP_COST,
        "xp_balance": run.user.total_xp,
        "planned_difficulty": DIFFICULTY_LABELS[planned_difficulty],
        "delivered_difficulty": DIFFICULTY_LABELS[delivered_difficulty],
        "adaptive_follow_up": adaptive_follow_up,
        "difficulty_adjustment": _selection_message(
            planned_difficulty, delivered_difficulty, adaptive_follow_up
        ),
        "topic": {"id": question.topic_bank_id, "name": _unit_topic_label(run, question.topic_bank_id)},
        "redistribution_note": next((entry.get("note") for entry in (run.slot_plan or {}).get("redistributed", []) if entry.get("seq") == attempt.seq_no), None),
        "set_progress": _set_progress(run, attempt.seq_no),
        "coverage": _coverage(run),
        "easy_moderate_mode": run.easy_moderate_mode,
        "question": _safe_question(question),
    }, None


def _coverage(run):
    plan = run.slot_plan
    if not isinstance(plan, dict):
        return []
    served = {}
    for slot in plan.get("slots", []):
        if slot.get("status") == "served":
            bank_id = slot.get("served_topic_bank_id", slot.get("topic_bank_id"))
            served[bank_id] = served.get(bank_id, 0) + 1
    quota = plan.get("topic_quota", {})
    names = {slot.get("topic_bank_id"): slot.get("topic_name") for slot in plan.get("slots", [])}
    rows = [{"topic_bank_id": int(bank_id), "name": names.get(int(bank_id), "Subtopic"),
            "quota": count, "served": served.get(int(bank_id), 0)}
            for bank_id, count in quota.items()]
    present = {row["topic_bank_id"] for row in rows}
    for bank_id, count in served.items():
        if bank_id not in present:
            rows.append({"topic_bank_id": bank_id, "name": _unit_topic_label(run, bank_id), "quota": 0, "served": count})
    return rows


def _set_progress(run, seq_no):
    return {"seq_no": seq_no, "total": run.question_count, "set_number": run.set_number,
            "wrong_in_set": _pending_wrong_count(run),
            "difficulty_mode": (run.slot_plan or {}).get("difficulty_mode", "legacy"),
            "easy_moderate_mode": run.easy_moderate_mode,
            "tab_switches": db.session.query(func.coalesce(func.sum(Attempt.tab_switch_count), 0)).filter_by(run_id=run.id).scalar() or 0}


def choose_adaptive_mode(run, choice):
    """Record the student's one-time response without modifying any scored attempt."""
    if choice not in {"accept", "decline"}:
        return None, "Choice must be 'accept' or 'decline'.", 400
    if not adaptive_offer_due(run):
        return None, "No difficulty switch offer is currently due.", 409
    if choice == "accept":
        run.easy_moderate_mode = True
        run.adaptive_prompt_answer = "accepted"
        for slot in (run.slot_plan or {}).get("slots", []):
            if slot.get("status") == "pending" and slot.get("planned") == 3:
                slot["planned"] = 2
        run.slot_plan = deepcopy(run.slot_plan)
        flag_modified(run, "slot_plan")
    else:
        run.adaptive_prompt_answer = "declined"
    db.session.commit()
    return {"easy_moderate_mode": run.easy_moderate_mode,
            "adaptive_prompt_answer": run.adaptive_prompt_answer}, None, 200


def choose_topic_difficulty(run, topic_bank_id, choice):
    if choice not in {"accept", "decline"}:
        return None, "Choice must be 'accept' or 'decline'.", 400
    if topic_bank_id not in {topic.topic_bank_id for topic in run.level.unit.topics}:
        return None, "Subtopic does not belong to this unit.", 404
    plan = deepcopy(run.slot_plan or {})
    topics = plan.setdefault("easier_topics", {})
    state = topics.get(str(topic_bank_id))
    if not state or not state.get("offered"):
        return None, "No easier-question offer is pending for this subtopic.", 409
    if state.get("accepted") or state.get("declined"):
        return None, "A choice has already been recorded for this subtopic offer.", 409
    state["accepted"] = choice == "accept"
    state["declined"] = choice == "decline"
    run.slot_plan = plan
    flag_modified(run, "slot_plan")
    db.session.commit()
    return {"topic_bank_id": topic_bank_id, "accepted": state["accepted"]}, None, 200


def _pending_topic_easier_offer(run):
    for bank_id, state in (run.slot_plan or {}).get("easier_topics", {}).items():
        if state.get("offered") and not state.get("accepted") and not state.get("declined"):
            try:
                topic_id = int(bank_id)
            except (TypeError, ValueError):
                continue
            return {"topic_id": topic_id, "topic_name": _unit_topic_label(run, topic_id)}
    return None


def grade_attempt(attempt, answer, timed_out=False):
    locked_attempt = (
        Attempt.query.filter_by(id=attempt.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if locked_attempt is None or locked_attempt.outcome is not None:
        return None, "This question has already been submitted."
    attempt = locked_attempt
    run = (
        LevelRun.query.filter_by(id=attempt.run_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if run is None or run.status != "in_progress":
        return None, "This run has already finished."
    attempt.run = run
    question = attempt.question
    elapsed = _elapsed_seconds(attempt)
    time_limit = difficulty_time_limit(question)
    if timed_out and elapsed < time_limit:
        return None, "The question time limit has not elapsed yet."
    if elapsed >= time_limit:
        timed_out = True
    submitted = "" if answer is None else str(answer).strip()
    correct = False if timed_out else submitted.upper() == str(question.correct_option or "").upper()
    attempt.submitted_answer = submitted or None
    attempt.outcome = "timeout" if timed_out else ("correct" if correct else "wrong")
    attempt.is_correct = bool(correct)
    attempt.time_taken_sec = min(elapsed, time_limit)
    attempt.submitted_at = datetime.utcnow()
    history = UserQuestionHistory.query.filter_by(user_id=attempt.user_id, question_id=attempt.question_id).first()
    if history is not None:
        history.answered_at = attempt.submitted_at

    run.answered_count += 1
    if correct:
        run.correct_count += 1
        run.xp_earned += 10
        user = User.query.filter_by(id=run.user_id).with_for_update().populate_existing().first()
        user.total_xp += 10
    assessment = None
    if run.assessment_id is not None:
        assessment = (
            UnitAssessment.query.filter_by(id=run.assessment_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if assessment is not None and assessment.status == "in_progress" and correct:
            assessment.correct_count += 1
            assessment.xp_earned += 10
            assessment.score_pct = assessment.correct_count * 100 / assessment.question_count
    run.score_pct = (run.correct_count / max(1, run.question_count)) * 100
    topic_result = (db.session.query(func.count(Attempt.id),
                                     func.sum(case((Attempt.outcome == "correct", 1), else_=0)))
                    .join(Question, Question.id == Attempt.question_id)
                    .filter(Attempt.run_id == run.id, Question.topic_bank_id == question.topic_bank_id,
                            Attempt.outcome.in_(("correct", "wrong", "timeout"))).first())
    topic_answered, topic_correct = int(topic_result[0] or 0), int(topic_result[1] or 0)
    suggest_easier = None
    plan = deepcopy(run.slot_plan or {})
    easier_topics = plan.setdefault("easier_topics", {})
    topic_key = str(question.topic_bank_id)
    if (run.answered_count < run.question_count and topic_answered >= 3
            and topic_answered - topic_correct > topic_correct
            and _has_future_topic_questions_to_ease(run, question.topic_bank_id)
            and not easier_topics.get(topic_key, {}).get("offered")):
        easier_topics[topic_key] = {"offered": True, "accepted": False, "declined": False}
        suggest_easier = {"topic_id": question.topic_bank_id,
                          "topic_name": _unit_topic_label(run, question.topic_bank_id)}
        run.slot_plan = plan
        flag_modified(run, "slot_plan")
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
        "xp_balance": db.session.get(User, run.user_id).total_xp,
        "run_finished": run.status != "in_progress",
        "suggest_easier": suggest_easier,
        "result": result_data(run) if run.status != "in_progress" else None,
    }, None


def finish_run(run, exhausted=False):
    if run.status != "in_progress":
        return
    run.score_pct = (run.correct_count / max(1, run.question_count)) * 100
    passed = run.answered_count >= run.question_count and run.score_pct >= 70
    run.status = "passed" if passed else "failed"
    run.finished_at = datetime.utcnow()
    progress = LevelProgress.query.filter_by(user_id=run.user_id, level_id=run.level_id).first()
    if progress is None:
        progress = LevelProgress(user_id=run.user_id, level_id=run.level_id, status="unlocked")
        db.session.add(progress)
    progress.best_score_pct = max(progress.best_score_pct or 0, run.score_pct)
    if run.assessment_id is None:
        # Preserve the original completion and XP behavior for pre-migration runs.
        legacy_pass_percent = current_app.config.get("PASS_PERCENT", 70)
        if run.answered_count >= run.question_count and run.score_pct >= legacy_pass_percent:
            progress.status = "passed"
            progress.passed_at = run.finished_at
            bonus = 50 if progress.runs_count == 1 else 0
            run.xp_earned += bonus
            user = db.session.get(User, run.user_id)
            user.total_xp += bonus
        return

    assessment = (
        UnitAssessment.query.filter_by(id=run.assessment_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if assessment is None or assessment.status != "in_progress":
        return
    assessment.correct_count = sum(item.correct_count for item in assessment.runs)
    assessment.score_pct = assessment.correct_count * 100 / assessment.question_count
    if exhausted:
        assessment.status = "failed"
        assessment.finished_at = run.finished_at
    elif run.set_number == 2:
        sets_complete = (
            {item.set_number for item in assessment.runs if item.set_number in (1, 2)} == {1, 2}
            and all(
                item.question_count == QUIZ_QUESTION_COUNT
                and item.answered_count == QUIZ_QUESTION_COUNT
                for item in assessment.runs
                if item.set_number in (1, 2)
            )
        )
        assessment.status = (
            "passed"
            if sets_complete and assessment.correct_count >= UNIT_ASSESSMENT_PASS_COUNT
            else "failed"
        )
        assessment.finished_at = run.finished_at
        assessment_progress = (
            LevelProgress.query.join(Level, Level.id == LevelProgress.level_id)
            .filter(
                LevelProgress.user_id == run.user_id,
                Level.unit_id == assessment.unit_id,
            )
            .all()
        )
        if assessment.status == "passed":
            for item in assessment_progress:
                item.status = "passed"
                item.passed_at = run.finished_at
            previous_pass = UnitAssessment.query.filter(
                UnitAssessment.user_id == assessment.user_id,
                UnitAssessment.unit_id == assessment.unit_id,
                UnitAssessment.status == "passed",
                UnitAssessment.id != assessment.id,
            ).first()
            bonus = 0 if previous_pass else 50
            assessment.xp_earned += bonus
            user = db.session.get(User, assessment.user_id)
            run.xp_earned += bonus
            user.total_xp += bonus


def assessment_data(assessment):
    sets = []
    for run in assessment.runs:
        if run.set_number not in (1, 2):
            continue
        sets.append({
            "set_number": run.set_number,
            "label": f"Set {run.set_number}",
            "run_id": run.id,
            "status": run.status,
            "correct_count": run.correct_count,
            "answered_count": run.answered_count,
            "question_count": run.question_count,
            "score_pct": round(run.score_pct or 0, 1),
            "hint_usage_count": _hint_usage(run),
        })
    while len(sets) < 2:
        sets.append({"set_number": len(sets) + 1, "label": f"Set {len(sets) + 1}", "status": "not_started"})
    sets.sort(key=lambda item: item["set_number"])
    return {
        "assessment_id": assessment.id,
        "unit_id": assessment.unit_id,
        "status": assessment.status,
        "correct_count": assessment.correct_count,
        "question_count": assessment.question_count,
        "score_pct": round(assessment.score_pct or 0, 1),
        "pass_required_correct": UNIT_ASSESSMENT_PASS_COUNT,
        "pass_rule": "At least 36 of 50 correct answers are required.",
        "sets": sets,
        "hint_xp_spent": assessment.hint_xp_spent,
        "xp_earned": assessment.xp_earned,
        "xp_balance": assessment.user.total_xp,
        "finished_at": assessment.finished_at.isoformat() if assessment.finished_at else None,
    }


def grant_hint(attempt):
    """Grant a stored hint once per question, serialized against balance/limit races."""
    locked_attempt = (
        Attempt.query.filter_by(id=attempt.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    run = (
        LevelRun.query.filter_by(id=attempt.run_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if run is None or locked_attempt is None or run.status != "in_progress" or locked_attempt.outcome is not None:
        return None, "This question is no longer active.", 409

    assessment = None
    if run.assessment_id is not None:
        assessment = (
            UnitAssessment.query.filter_by(id=run.assessment_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
    hint = (locked_attempt.question.hint or "").strip()
    if not hint:
        user = db.session.get(User, run.user_id)
        return {
            "available": False,
            "hint": None,
            "xp_balance": user.total_xp,
            "hint_cost_xp": HINT_XP_COST,
            "hints_remaining": max(0, MAX_HINTS_PER_SET - _hint_usage(run)),
            "xp_deducted": 0,
        }, "No hint is available for this question.", 200

    user = (
        User.query.filter_by(id=run.user_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if locked_attempt.hints_viewed > 0:
        return {
            "available": True,
            "hint": hint,
            "xp_balance": user.total_xp,
            "hint_cost_xp": HINT_XP_COST,
            "hints_remaining": max(0, MAX_HINTS_PER_SET - _hint_usage(run)),
            "xp_deducted": 0,
            "already_granted": True,
        }, "Hint already granted for this question; no additional XP was spent.", 200

    hints_used = _hint_usage(run)
    if hints_used >= MAX_HINTS_PER_SET:
        return {
            "available": True,
            "hint": None,
            "xp_balance": user.total_xp,
            "hint_cost_xp": HINT_XP_COST,
            "hints_remaining": 0,
            "xp_deducted": 0,
        }, "You have used all five hints available in this set.", 409
    if user.total_xp < HINT_XP_COST:
        return {
            "available": True,
            "hint": None,
            "xp_balance": user.total_xp,
            "hint_cost_xp": HINT_XP_COST,
            "hints_remaining": MAX_HINTS_PER_SET - hints_used,
            "xp_deducted": 0,
        }, f"A hint costs {HINT_XP_COST} XP; earn more XP before requesting one.", 409

    user.total_xp -= HINT_XP_COST
    locked_attempt.hints_viewed = 1
    if assessment is not None:
        assessment.hint_xp_spent += HINT_XP_COST
    db.session.commit()
    remaining = max(0, MAX_HINTS_PER_SET - _hint_usage(run))
    return {
        "available": True,
        "hint": hint,
        "xp_balance": user.total_xp,
        "hint_cost_xp": HINT_XP_COST,
        "hints_remaining": remaining,
        "xp_deducted": HINT_XP_COST,
        "already_granted": False,
    }, None, 200


def result_data(run, exhausted=False):
    assessment = assessment_data(run.assessment) if run.assessment_id and run.assessment else None
    next_set_level = next(
        (level for level in run.level.unit.levels if level.level_no == 2), None
    ) if run.set_number == 1 and assessment and assessment["status"] == "in_progress" else None
    return {
        "run_id": run.id,
        "level_id": run.level_id,
        "unit_id": run.level.unit_id,
        "subject_id": run.level.unit.syllabus.subject_id,
        "quiz_label": quiz_label(run.level.level_no),
        "unit_complete": unit_has_passed(run.user_id, run.level.unit_id),
        "status": run.status,
        "answered_count": run.answered_count,
        "question_count": run.question_count,
        "correct_count": run.correct_count,
        "score_pct": round(run.score_pct or 0, 1),
        "passed": run.status == "passed",
        "xp_earned": run.xp_earned,
        "set_number": run.set_number,
        "set_label": set_label(run.set_number) if run.set_number else None,
        "assessment": assessment,
        "assessment_status": assessment["status"] if assessment else None,
        "set_correct_count": run.correct_count,
        "combined_pass_required_correct": UNIT_ASSESSMENT_PASS_COUNT if assessment else None,
        "next_set_level_id": next_set_level.id if next_set_level else None,
        "questions_exhausted": exhausted,
        "message": (
            "This set ended before all 25 questions could be served. Start a fresh assessment when 50 unseen questions are available."
            if exhausted else None
        ),
    }
