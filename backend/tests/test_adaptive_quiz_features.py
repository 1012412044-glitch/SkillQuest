"""Regression tests for dynamic quiz slot plans and student-facing adaptation."""
from collections import Counter
import secrets
from datetime import datetime, timedelta

import bcrypt
import pytest
from flask_jwt_extended import create_access_token

from app import db
from models import Attempt, Level, LevelRun, Question, Subject, Syllabus, Topic, TopicBank, Unit, UnitAssessment, User, UserQuestionHistory
from services.gameplay_service import _choose_question, build_slot_plan, serve_next, unseen_question_count
from services.level_service import create_levels_for_unit
from services.revision_service import answer_counts_by_topic, incorrect_question_counts_by_topic, is_needs_revision
from services.student_analytics_service import student_analytics_overview


@pytest.fixture
def app(tmp_path):
    from app import create_app

    class FeatureTestConfig:
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite://"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        JWT_SECRET_KEY = secrets.token_urlsafe(32)
        SECRET_KEY = JWT_SECRET_KEY
        JWT_ACCESS_TOKEN_EXPIRES = False
        CORS_ORIGINS = ["http://localhost:5173"]
        MAX_SYLLABUS_FILE_SIZE = 65536
        MAX_CONTENT_LENGTH = 131072
        UPLOAD_FOLDER = str(tmp_path)
        GEMINI_API_KEY = ""
        SET_DIFFICULTY_MODE = "progressive"

    test_app = create_app(FeatureTestConfig)
    with test_app.app_context():
        db.create_all()
        db.session.add(Subject(id=1, code="TEST", name="Test", subject_type="theory"))
        db.session.commit()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def make_unit(app, *, topic_count=5, questions_per_bank=80):
    with app.app_context():
        user = User(
            name="Coverage learner", email=f"{secrets.token_hex(8)}@example.invalid",
            password_hash=bcrypt.hashpw(b"test-password", bcrypt.gensalt()).decode(),
            role="student", total_xp=0,
        )
        db.session.add(user)
        db.session.flush()
        token = create_access_token(identity=str(user.id), additional_claims={"role": "student"})
        headers = {"Authorization": f"Bearer {token}"}
        syllabus = Syllabus(
            user_id=user.id, subject_id=1, file_name="coverage.txt",
            storage_name=f"{secrets.token_hex(8)}.txt", file_extension=".txt",
            file_type="text", file_size_bytes=1, extracted_text="test syllabus",
            status="processed", analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(syllabus_id=syllabus.id, subject_id=1, unit_no=1,
                    title="Coverage unit", has_coding=False)
        db.session.add(unit)
        db.session.flush()
        banks = []
        for topic_index in range(topic_count):
            bank = TopicBank(topic_key=f"coverage-{secrets.token_hex(8)}",
                             name=f"Topic bank {topic_index + 1}", status="ready",
                             generated_count=questions_per_bank)
            db.session.add(bank)
            db.session.flush()
            topic = Topic(unit_id=unit.id, name=f"Subtopic {topic_index + 1}", topic_bank_id=bank.id)
            db.session.add(topic)
            banks.append(bank)
            for question_index in range(questions_per_bank):
                difficulty = 1 if question_index < 26 else 2 if question_index < 61 else 3
                db.session.add(Question(
                    topic_bank_id=bank.id, q_type="mcq", difficulty=difficulty,
                    question_text=f"Question {topic_index}-{question_index}?",
                    options={"A": "yes", "B": "no", "C": "maybe", "D": "unknown"},
                    correct_option="A", explanation="Because it is saved test data.",
                    hint="Think carefully.", time_limit_sec=180,
                    content_hash=secrets.token_hex(32),
                ))
        levels = create_levels_for_unit(unit)
        db.session.commit()
        return user.id, headers, levels[0].id, levels[1].id, unit.id, [bank.id for bank in banks]


def next_question_data(client, run_id, headers, *, topic_choice="decline"):
    data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    if data.get("pending_topic_offer"):
        offer = data["pending_topic_offer"]
        chosen = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                             json={"topic_id": offer["topic_id"], "choice": topic_choice})
        assert chosen.status_code == 200
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    return data


def set_run_to_set_two(app, run_id, level_id):
    """Make a started fixture run use Set 2's moderate topic slots."""
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        run.level_id = level_id
        run.set_number = 2
        plan = dict(run.slot_plan or {})
        plan["slots"] = [
            {**slot, "planned": 2} for slot in plan.get("slots", [])
        ]
        run.slot_plan = plan
        db.session.commit()


@pytest.mark.parametrize(("answered", "correct", "expected"), [
    (5, 2, True), (10, 6, False), (4, 0, False), (10, 5, True),
])
def test_percentage_revision_rule_boundaries(answered, correct, expected):
    assert is_needs_revision(answered, correct) is expected


@pytest.mark.parametrize("topic_count", [6, 7])
def test_two_set_distribution_balances_total_assessment_quotas(app, topic_count):
    _user_id, _headers, _first_id, _second_id, unit_id, bank_ids = make_unit(
        app, topic_count=topic_count, questions_per_bank=0,
    )
    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        first = build_slot_plan(unit, 1, "progressive", user_id=_user_id)
        second = build_slot_plan(unit, 2, "progressive", user_id=_user_id,
                                 first_set_plan=first)
        totals = Counter(first["topic_quota"])
        totals.update(second["topic_quota"])
        assert sum(totals.values()) == 50
        assert len(totals) == topic_count
        assert max(totals.values()) - min(totals.values()) <= 1


def test_revision_counts_attempts_across_both_sets_and_deduplicates_wrong_question_ids(app):
    user_id, _headers, level1_id, level2_id, unit_id, bank_ids = make_unit(app, topic_count=1)
    with app.app_context():
        question_ids = [q.id for q in Question.query.filter_by(topic_bank_id=bank_ids[0]).limit(10)]
        runs = []
        for level_id in (level1_id, level2_id):
            run = LevelRun(user_id=user_id, level_id=level_id, difficulty_mode="intermediate",
                           question_count=25, status="failed")
            db.session.add(run)
            db.session.flush()
            runs.append(run)
        # Set 1: 2/5; Set 2: 3/5. Repeating one wrong ID remains one distinct item.
        outcomes = ["correct", "correct", "wrong", "wrong", "wrong",
                    "correct", "correct", "correct", "wrong", "wrong"]
        used_questions = question_ids[:9] + [question_ids[2]]
        for set_index, run in enumerate(runs):
            for index in range(5):
                position = set_index * 5 + index
                outcome = outcomes[position]
                db.session.add(Attempt(
                    run_id=run.id, user_id=user_id, level_id=run.level_id,
                    question_id=used_questions[position], seq_no=index + 1,
                    served_difficulty=1, outcome=outcome,
                    is_correct=outcome == "correct",
                ))
        db.session.commit()
        totals = answer_counts_by_topic(user_id, bank_ids)[bank_ids[0]]
        wrong = incorrect_question_counts_by_topic(user_id, bank_ids)[bank_ids[0]]
        assert totals == {"answered": 10, "correct": 5}
        assert wrong == 4
        assert is_needs_revision(totals["answered"], totals["correct"])
        before = student_analytics_overview(user_id)["summary"]
        assessment = UnitAssessment(user_id=user_id, unit_id=unit_id, status="in_progress")
        db.session.add(assessment)
        db.session.commit()
        after = student_analytics_overview(user_id)["summary"]
        assert after["question_attempts"] == before["question_attempts"] == 10
        assert after["accuracy_pct"] == before["accuracy_pct"] == 50.0


def test_unit_learning_map_and_dashboard_share_assessment_revision_status(app, client):
    user_id, headers, level1_id, _level2_id, unit_id, bank_ids = make_unit(app, topic_count=1)
    with app.app_context():
        assessment = UnitAssessment(user_id=user_id, unit_id=unit_id, status="in_progress")
        db.session.add(assessment)
        db.session.flush()
        run = LevelRun(user_id=user_id, level_id=level1_id, assessment_id=assessment.id,
                       set_number=1, difficulty_mode="intermediate", question_count=25,
                       status="in_progress")
        db.session.add(run)
        db.session.flush()
        questions = Question.query.filter_by(topic_bank_id=bank_ids[0]).limit(4).all()
        outcomes = ["correct", "correct", "wrong", "wrong", "wrong"]
        used = [questions[0], questions[1], questions[2], questions[3], questions[2]]
        for seq_no, (outcome, question) in enumerate(zip(outcomes, used), 1):
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=level1_id,
                                   question_id=question.id, seq_no=seq_no, served_difficulty=1,
                                   outcome=outcome, is_correct=outcome == "correct"))
        db.session.commit()
    unit_response = client.get(f"/api/subjects/units/{unit_id}", headers=headers)
    dashboard_response = client.get("/api/analytics/student", headers=headers)
    assert unit_response.status_code == dashboard_response.status_code == 200
    unit_topic = unit_response.json["data"]["topics"][0]
    analytics = dashboard_response.json["data"]
    dashboard_topic = next(row for row in analytics["subtopics"]
                           if row["topic_bank_id"] == bank_ids[0])
    assert unit_topic["needs_revision"] is dashboard_topic["needs_revision"] is True
    assert unit_topic["incorrect_distinct_questions"] == 2
    assert dashboard_topic["incorrect_distinct_questions"] == 2
    assert analytics["summary"]["needs_revision_count"] == 1


def test_timeouts_count_as_incorrect_for_revision_rule(app):
    user_id, _headers, level_id, _second_id, _unit_id, bank_ids = make_unit(app, topic_count=1)
    with app.app_context():
        run = LevelRun(user_id=user_id, level_id=level_id, difficulty_mode="intermediate",
                       question_count=25, status="in_progress")
        db.session.add(run)
        db.session.flush()
        questions = Question.query.filter_by(topic_bank_id=bank_ids[0]).limit(5).all()
        for index, question in enumerate(questions, 1):
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=level_id,
                                   question_id=question.id, seq_no=index, served_difficulty=1,
                                   outcome="timeout", is_correct=False))
        db.session.commit()
        totals = answer_counts_by_topic(user_id, bank_ids)[bank_ids[0]]
        assert totals == {"answered": 5, "correct": 0}
        assert is_needs_revision(totals["answered"], totals["correct"])


def test_unanswered_history_only_excludes_questions_for_active_runs(app):
    user_id, _headers, level_id, _second_id, _unit_id, bank_ids = make_unit(
        app, topic_count=1, questions_per_bank=10,
    )
    with app.app_context():
        level = db.session.get(Level, level_id)
        question = Question.query.filter_by(topic_bank_id=bank_ids[0]).first()
        run = LevelRun(user_id=user_id, level_id=level_id, difficulty_mode="intermediate",
                       question_count=25, status="in_progress")
        db.session.add(run)
        db.session.flush()
        db.session.add(UserQuestionHistory(user_id=user_id, question_id=question.id, run_id=run.id))
        db.session.commit()
        assert unseen_question_count(level, user_id) == 9
        run.status = "abandoned"
        db.session.commit()
        assert unseen_question_count(level, user_id) == 10
        resumed = LevelRun(user_id=user_id, level_id=level_id, difficulty_mode="intermediate",
                           question_count=25, status="in_progress")
        db.session.add(resumed)
        db.session.flush()
        for other in Question.query.filter(Question.topic_bank_id == bank_ids[0], Question.id != question.id):
            db.session.add(UserQuestionHistory(user_id=user_id, question_id=other.id,
                                               run_id=resumed.id, answered_at=datetime.utcnow()))
        db.session.commit()
        served, message = serve_next(resumed)
        assert message is None and served["question"]["id"] == question.id
        reused_history = UserQuestionHistory.query.filter_by(user_id=user_id, question_id=question.id).one()
        assert reused_history.run_id == resumed.id


def test_topic_easier_choice_is_stored_per_bank_without_run_wide_mode(app, client):
    user_id, headers, level1_id, level2_id, unit_id, bank_ids = make_unit(app, topic_count=1)
    with app.app_context():
        assessment = UnitAssessment(user_id=user_id, unit_id=unit_id, status="in_progress")
        db.session.add(assessment)
        db.session.flush()
        run = LevelRun(user_id=user_id, level_id=level2_id, assessment_id=assessment.id,
                       set_number=2, difficulty_mode="intermediate", question_count=25,
                       status="in_progress", slot_plan={"topic_quota": {str(bank_ids[0]): 25},
                       "easier_topics": {str(bank_ids[0]): {"offered": True, "accepted": False}}})
        db.session.add(run)
        db.session.commit()
        run_id = run.id
    accepted = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                           json={"topic_id": bank_ids[0], "choice": "accept"})
    assert accepted.status_code == 200
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        assert run.easy_moderate_mode is False
        assert run.slot_plan["easier_topics"][str(bank_ids[0])]["accepted"] is True
        run.slot_plan["slots"] = [{"seq": 1, "topic_bank_id": bank_ids[0], "planned": 2,
                                   "status": "pending", "question_id": None}]
        question, _planned, delivered, _adaptive, _slot = _choose_question(run)
        assert question.topic_bank_id == bank_ids[0]
        assert delivered == 1


def test_low_run_accuracy_returns_one_topic_easier_offer(app, client):
    _user_id, headers, level1_id, level2_id, _unit_id, _banks = make_unit(app, topic_count=1)
    started = client.post(f"/api/levels/{level1_id}/runs", headers=headers, json={})
    assert started.status_code == 201
    run_id = started.json["data"]["run_id"]
    set_run_to_set_two(app, run_id, level2_id)
    offer = None
    for answer in ("B", "B", "A"):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        submitted = client.post(f"/api/attempts/{served['attempt_id']}/submit",
                                headers=headers, json={"answer": answer})
        assert submitted.status_code == 200
        offer = submitted.json["data"].get("suggest_easier") or offer
    assert offer and offer["topic_name"] == "Subtopic 1"
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        assert run.slot_plan["easier_topics"][str(offer["topic_id"])]["offered"] is True
        assert all(row.answered_at is not None for row in UserQuestionHistory.query.filter_by(run_id=run_id).all())
    recovered = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert recovered["pending_topic_offer"] == offer
    assert recovered["attempt_id"] is None
    accepted = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                           json={"topic_id": offer["topic_id"], "choice": "accept"})
    assert accepted.status_code == 200
    duplicate = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                            json={"topic_id": offer["topic_id"], "choice": "accept"})
    conflict = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                           json={"topic_id": offer["topic_id"], "choice": "decline"})
    assert duplicate.status_code == conflict.status_code == 409
    next_served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert "pending_topic_offer" not in next_served
    repeated = client.post(f"/api/attempts/{next_served['attempt_id']}/submit",
                           headers=headers, json={"answer": "A"})
    assert repeated.status_code == 200
    assert repeated.json["data"].get("suggest_easier") is None


def test_set_one_does_not_offer_easier_questions_when_all_slots_are_already_easy(app, client):
    _user_id, headers, level1_id, _level2_id, _unit_id, _banks = make_unit(app, topic_count=1)
    started = client.post(f"/api/levels/{level1_id}/runs", headers=headers, json={})
    run_id = started.json["data"]["run_id"]

    suggestions = []
    for answer in ("B", "B", "A"):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        result = client.post(f"/api/attempts/{served['attempt_id']}/submit",
                             headers=headers, json={"answer": answer})
        assert result.status_code == 200
        suggestions.append(result.json["data"].get("suggest_easier"))

    assert suggestions == [None, None, None]
    with app.app_context():
        run = LevelRun.query.filter_by(id=run_id).one()
        assert run.slot_plan.get("easier_topics", {}) == {}


def test_declining_topic_offer_does_not_enable_persistent_easy_mode(app, client):
    user_id, headers, level1_id, level2_id, _unit_id, bank_ids = make_unit(app, topic_count=1)
    started = client.post(f"/api/levels/{level1_id}/runs", headers=headers, json={})
    run_id = started.json["data"]["run_id"]
    set_run_to_set_two(app, run_id, level2_id)
    offer = None
    for answer in ("B", "B", "A"):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        submitted = client.post(f"/api/attempts/{served['attempt_id']}/submit",
                                headers=headers, json={"answer": answer})
        offer = submitted.json["data"].get("suggest_easier") or offer
    assert offer
    declined = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                           json={"topic_id": offer["topic_id"], "choice": "decline"})
    assert declined.status_code == 200
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        state = run.slot_plan["easier_topics"][str(bank_ids[0])]
        assert state == {"offered": True, "accepted": False, "declined": True}
        run.level_id = level2_id
        run.set_number = 2
        plan = dict(run.slot_plan)
        plan["slots"] = [dict(slot) for slot in plan["slots"]]
        plan["slots"][3]["planned"] = 3
        run.slot_plan = plan
        db.session.commit()
        question, _planned, delivered, _adaptive, _slot = _choose_question(run)
        assert question.topic_bank_id == bank_ids[0]
        assert delivered == 3


def test_accepted_topic_preference_persists_but_does_not_change_other_topic(app, client):
    user_id, headers, _level1_id, level2_id, _unit_id, bank_ids = make_unit(app, topic_count=2)
    with app.app_context():
        slots = []
        for seq in range(1, 26):
            bank_id = bank_ids[0] if seq in (1, 2) else bank_ids[1]
            planned = {1: 2, 2: 3}.get(seq, 3)
            slots.append({"seq": seq, "topic_bank_id": bank_id, "topic_name": f"Topic {bank_id}",
                          "planned": planned, "status": "pending", "question_id": None})
        run = LevelRun(
            user_id=user_id, level_id=level2_id, set_number=2,
            difficulty_mode="intermediate", question_count=25, status="in_progress",
            slot_plan={"difficulty_mode": "progressive", "topic_quota": {
                str(bank_ids[0]): 2, str(bank_ids[1]): 23}, "slots": slots,
                "easier_topics": {str(bank_ids[0]): {"offered": True, "accepted": False,
                                                       "declined": False}}},
        )
        db.session.add(run)
        db.session.commit()
        run_id = run.id
    choice = client.post(f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                         json={"topic_id": bank_ids[0], "choice": "accept"})
    assert choice.status_code == 200
    first = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert first["topic"]["id"] == bank_ids[0]
    assert first["question"]["difficulty"] == 1
    wrong = client.post(f"/api/attempts/{first['attempt_id']}/submit", headers=headers,
                        json={"answer": "B"})
    assert wrong.status_code == 200
    second = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert second["topic"]["id"] == bank_ids[0]
    assert second["question"]["difficulty"] == 1
    correct = client.post(f"/api/attempts/{second['attempt_id']}/submit", headers=headers,
                          json={"answer": "A"})
    assert correct.status_code == 200
    other_topic = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert other_topic["topic"]["id"] == bank_ids[1]
    assert other_topic["question"]["difficulty"] == 3


def test_easy_exhaustion_falls_back_and_slot_redistribution_does_not_leak_preference(app):
    user_id, _headers, _level1_id, level2_id, _unit_id, bank_ids = make_unit(
        app, topic_count=2, questions_per_bank=80,
    )
    with app.app_context():
        easy_a = Question.query.filter_by(topic_bank_id=bank_ids[0], difficulty=1).all()
        all_a = Question.query.filter_by(topic_bank_id=bank_ids[0]).all()
        run = LevelRun(
            user_id=user_id, level_id=level2_id, set_number=2,
            difficulty_mode="intermediate", question_count=25, status="in_progress",
            slot_plan={"difficulty_mode": "progressive", "topic_quota": {
                str(bank_ids[0]): 1, str(bank_ids[1]): 24}, "slots": [
                    {"seq": 1, "topic_bank_id": bank_ids[0], "topic_name": "Topic A",
                     "planned": 3, "status": "pending", "question_id": None}],
                "easier_topics": {str(bank_ids[0]): {"offered": True, "accepted": True,
                                                       "declined": False}}},
        )
        db.session.add(run)
        db.session.flush()
        now = datetime.utcnow()
        for question in easy_a:
            db.session.add(UserQuestionHistory(user_id=user_id, question_id=question.id,
                                               run_id=run.id, answered_at=now))
        db.session.commit()
        question, _planned, delivered, _adaptive, _slot = _choose_question(run)
        assert question.topic_bank_id == bank_ids[0]
        assert delivered == 2

        for question in all_a:
            history = UserQuestionHistory.query.filter_by(user_id=user_id, question_id=question.id).first()
            if history is None:
                db.session.add(UserQuestionHistory(user_id=user_id, question_id=question.id,
                                                   run_id=run.id, answered_at=now))
            else:
                history.answered_at = now
        run.answered_count = 0
        run.slot_plan = {"difficulty_mode": "progressive", "topic_quota": {
            str(bank_ids[0]): 1, str(bank_ids[1]): 24}, "slots": [
                {"seq": 1, "topic_bank_id": bank_ids[0], "topic_name": "Topic A",
                 "planned": 3, "status": "pending", "question_id": None}],
            "easier_topics": {str(bank_ids[0]): {"offered": True, "accepted": True,
                                                   "declined": False}}}
        db.session.commit()
        question, _planned, delivered, _adaptive, slot = _choose_question(run)
        assert question.topic_bank_id == bank_ids[1]
        assert delivered == 3
        assert slot["served_topic_bank_id"] == bank_ids[1]


def test_timed_out_answers_count_toward_the_topic_easier_offer(app, client):
    _user_id, headers, level1_id, level2_id, _unit_id, _banks = make_unit(app, topic_count=1)
    run_id = client.post(f"/api/levels/{level1_id}/runs", headers=headers, json={}).json["data"]["run_id"]
    set_run_to_set_two(app, run_id, level2_id)
    first = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert client.post(f"/api/attempts/{first['attempt_id']}/submit", headers=headers,
                       json={"answer": "B"}).status_code == 200
    second = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    with app.app_context():
        attempt = db.session.get(Attempt, second["attempt_id"])
        attempt.started_at = datetime.utcnow() - timedelta(seconds=301)
        db.session.commit()
    timeout = client.post(f"/api/attempts/{second['attempt_id']}/timeout", headers=headers, json={})
    assert timeout.status_code == 200
    third = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    correct = client.post(f"/api/attempts/{third['attempt_id']}/submit", headers=headers,
                          json={"answer": "A"})
    assert correct.status_code == 200
    assert correct.json["data"]["suggest_easier"]["topic_name"] == "Subtopic 1"


@pytest.mark.parametrize("topic_count", [1, 2, 3, 5, 7, 10])
def test_progressive_slot_plan_has_dynamic_exact_quotas(app, topic_count):
    app.config["SET_DIFFICULTY_MODE"] = "progressive"
    _user, _headers, _first, _second, unit_id, bank_ids = make_unit(app, topic_count=topic_count, questions_per_bank=0)
    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        for set_number in (1, 2):
            plan = build_slot_plan(unit, set_number, "progressive", question_count=25)
            actual = Counter(slot["topic_bank_id"] for slot in plan["slots"])
            expected = {bank: count for bank, count in plan["topic_quota"].items()}
            assert {str(bank): count for bank, count in actual.items()} == expected
            assert len(plan["slots"]) == 25
            assert set(actual.values()) == {25} if topic_count == 1 else max(actual.values()) - min(actual.values()) <= 1
            if set_number == 1:
                assert {slot["planned"] for slot in plan["slots"]} == {1}
            else:
                assert Counter(slot["planned"] for slot in plan["slots"]) == {2: 15, 3: 10}
            if topic_count == 10:
                assert sorted(actual.values()) == [2] * 5 + [3] * 5
            mixed = build_slot_plan(unit, set_number, "mixed", question_count=25)
            assert Counter(slot["planned"] for slot in mixed["slots"]) == {1: 8, 2: 11, 3: 6}
            assert mixed["topic_quota"] == plan["topic_quota"]


def test_t30_uses_rotating_distinct_subtopics_and_shared_bank_is_one_pool(app):
    _user, _headers, _first, _second, unit_id, bank_ids = make_unit(app, topic_count=30, questions_per_bank=0)
    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        first = build_slot_plan(unit, 1, "progressive")
        second = build_slot_plan(unit, 2, "progressive")
        first_banks = [slot["topic_bank_id"] for slot in first["slots"]]
        second_banks = [slot["topic_bank_id"] for slot in second["slots"]]
        assert len(set(first_banks)) == 25
        assert len(set(second_banks)) == 25
        assert second_banks[:5] == bank_ids[25:30]
        topic = unit.topics[-1]
        unit.topics.append(Topic(unit_id=unit.id, name="Alias subtopic", topic_bank_id=topic.topic_bank_id))
        db.session.flush()
        deduped = build_slot_plan(unit, 1, "progressive")
        assert len(deduped["topic_quota"]) == 25
        assert len({slot["topic_bank_id"] for slot in deduped["slots"]}) == 25


def test_duplicate_topic_rows_for_one_bank_share_one_quota(app):
    _user, _headers, _first, _second, unit_id, bank_ids = make_unit(app, topic_count=5, questions_per_bank=0)
    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        unit.topics.append(Topic(unit_id=unit.id, name="Alias for first bank", topic_bank_id=bank_ids[0]))
        db.session.flush()
        plan = build_slot_plan(unit, 1, "progressive")
        assert len(plan["topic_quota"]) == 5
        assert sum(plan["topic_quota"].values()) == 25
        assert plan["topic_quota"][str(bank_ids[0])] == 5


def test_set1_and_set2_serve_only_the_progressive_difficulty_groups(app, client):
    app.config["SET_DIFFICULTY_MODE"] = "progressive"
    _user_id, headers, first_level, second_level, _unit_id, _banks = make_unit(app)
    started = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={})
    assert started.status_code == 201, started.json
    run_id = started.json["data"]["run_id"]
    set1_topics = Counter()
    for _ in range(25):
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        assert data["difficulty"] == "Easy"
        set1_topics[data["topic"]["id"]] += 1
        assert not {"correct_option", "expected_answer", "reference_solution", "explanation"} & set(data["question"])
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    assert len(set1_topics) == 5
    assert set1_topics == {bank_id: 5 for bank_id in set1_topics}
    second = client.post(f"/api/levels/{second_level}/runs", headers=headers, json={})
    assert second.status_code == 201, second.json
    run2 = second.json["data"]["run_id"]
    levels = Counter()
    for _ in range(25):
        data = client.get(f"/api/runs/{run2}/next", headers=headers).json["data"]
        levels[data["difficulty"]] += 1
        assert data["difficulty"] in {"Moderate", "Hard"}
        assert data["topic"]["name"].startswith("Subtopic ")
        assert "coverage" in data and "set_progress" in data
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    assert levels == {"Moderate": 15, "Hard": 10}


def test_get_level_exposes_xp_and_privacy_fields(app, client):
    _user_id, headers, level_id, _second_id, _unit_id, _banks = make_unit(app)
    response = client.get(f"/api/levels/{level_id}", headers=headers)
    assert response.status_code == 200
    assert response.json["data"]["xp_balance"] == 0
    assert response.json["data"]["practice_focus"] == []


def test_empty_subtopic_slots_are_redistributed_with_a_visible_note(app, client):
    _user_id, headers, level_id, _second, _unit_id, bank_ids = make_unit(app)
    with app.app_context():
        Question.query.filter_by(topic_bank_id=bank_ids[0]).delete(synchronize_session=False)
        db.session.commit()
    started = client.post(f"/api/levels/{level_id}/runs", headers=headers, json={})
    run_id = started.json["data"]["run_id"]
    notes = []
    for _ in range(25):
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        if data.get("redistribution_note"):
            notes.append(data["redistribution_note"])
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    with app.app_context():
        saved_plan = db.session.get(LevelRun, run_id).slot_plan
    assert len(notes) == 5, f"notes={notes}; last={data}; saved={saved_plan}"
    assert "Subtopic 1" in notes[0]
    with app.app_context():
        run = LevelRun.query.filter_by(id=run_id).one()
        assert len(run.slot_plan["redistributed"]) == 5
        assert run.answered_count == 25


def test_adaptive_offer_requires_six_wrong_and_accept_never_serves_hard(app, client):
    _user_id, headers, first_level, second_level, _unit_id, _banks = make_unit(app)
    started = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={})
    run1 = started.json["data"]["run_id"]
    # Finish Set 1; it has no pending Hard slots, so its wrong-count offer is suppressed.
    for index in range(25):
        data = next_question_data(client, run1, headers)
        assert data.get("pending_offer") is None
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers,
                    json={"answer": "B" if index < 6 else "A"})
    run2_response = client.post(f"/api/levels/{second_level}/runs", headers=headers, json={})
    run2 = run2_response.json["data"]["run_id"]
    for index in range(6):
        data = next_question_data(client, run2, headers)
        assert data.get("pending_offer") is None
        if index == 5:
            with app.app_context():
                attempt = db.session.get(Attempt, data["attempt_id"])
                attempt.started_at = datetime.utcnow() - timedelta(seconds=301)
                db.session.commit()
            timeout = client.post(f"/api/attempts/{data['attempt_id']}/timeout", headers=headers, json={})
            assert timeout.status_code == 200
            assert timeout.json["data"]["timed_out"] is True
        else:
            client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "B"})
        if index == 4:
            # Five wrong answers are not enough; the sixth question can still be served.
            assert data["set_progress"]["wrong_in_set"] == 4
    offer = client.get(f"/api/runs/{run2}/next", headers=headers).json["data"]
    assert offer["question"] is None
    assert offer["pending_offer"]["accept"] == "Yes, switch to Easy and Moderate"
    with app.app_context():
        attempts_before = Attempt.query.count()
    assert client.get(f"/api/runs/{run2}/next", headers=headers).json["data"]["pending_offer"]
    with app.app_context():
        assert Attempt.query.count() == attempts_before
    invalid = client.post(f"/api/runs/{run2}/difficulty-mode", headers=headers, json={"choice": "maybe"})
    assert invalid.status_code == 400
    with app.app_context():
        other = User(name="Another student", email=f"{secrets.token_hex(8)}@example.invalid",
                     password_hash=bcrypt.hashpw(b"test-password", bcrypt.gensalt()).decode(), role="student")
        db.session.add(other)
        db.session.commit()
        other_token = create_access_token(identity=str(other.id), additional_claims={"role": "student"})
    wrong_owner = client.post(f"/api/runs/{run2}/difficulty-mode",
                              headers={"Authorization": f"Bearer {other_token}"}, json={"choice": "accept"})
    assert wrong_owner.status_code == 404
    accepted = client.post(f"/api/runs/{run2}/difficulty-mode", headers=headers, json={"choice": "accept"})
    assert accepted.status_code == 200
    for _ in range(19):
        data = next_question_data(client, run2, headers)
        assert data["difficulty"] in {"Easy", "Moderate"}
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})


def test_tab_switch_response_returns_attempt_and_run_totals(app, client):
    _user_id, headers, level_id, _second, _unit_id, _banks = make_unit(app)
    run_id = client.post(f"/api/levels/{level_id}/runs", headers=headers, json={}).json["data"]["run_id"]
    data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    payload = {"event": "tab_switch", "event_index": 1, "hidden_seconds": 5}
    recorded = client.post(f"/api/attempts/{data['attempt_id']}/events", headers=headers, json=payload)
    duplicate = client.post(f"/api/attempts/{data['attempt_id']}/events", headers=headers, json=payload)
    assert recorded.json["data"]["run_tab_switch_count"] == 1
    assert duplicate.json["data"]["run_tab_switch_count"] == 1
    assert client.get(f"/api/runs/{run_id}", headers=headers).json["data"]["tab_switch_count"] == 1


def test_null_slot_plan_continues_to_use_legacy_question_selector(app, client):
    _user_id, headers, level_id, _second, _unit_id, _banks = make_unit(app)
    run_id = client.post(f"/api/levels/{level_id}/runs", headers=headers, json={}).json["data"]["run_id"]
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        run.slot_plan = None
        db.session.commit()
    data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert data["question"]["id"]
    assert data["coverage"] == []
    assert data["set_progress"]["difficulty_mode"] == "legacy"


def test_declining_adaptive_offer_keeps_normal_questions_and_suppresses_repeat(app, client):
    _user_id, headers, first_level, second_level, _unit_id, _banks = make_unit(app)
    run1 = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={}).json["data"]["run_id"]
    for _ in range(25):
        data = next_question_data(client, run1, headers)
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "B"})
    run2 = client.post(f"/api/levels/{second_level}/runs", headers=headers, json={}).json["data"]["run_id"]
    for _ in range(6):
        data = next_question_data(client, run2, headers)
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "B"})
    offer = client.get(f"/api/runs/{run2}/next", headers=headers).json["data"]
    assert offer["pending_offer"]
    declined = client.post(f"/api/runs/{run2}/difficulty-mode", headers=headers, json={"choice": "decline"})
    assert declined.status_code == 200
    next_question = client.get(f"/api/runs/{run2}/next", headers=headers).json["data"]
    assert next_question["attempt_id"]
    assert next_question.get("pending_offer") is None


def test_set2_wrong_followup_swaps_a_pending_slot_without_changing_topic_totals(app, client):
    _user_id, headers, first_level, second_level, _unit_id, banks = make_unit(app)
    first_run = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={}).json["data"]["run_id"]
    for _ in range(25):
        data = client.get(f"/api/runs/{first_run}/next", headers=headers).json["data"]
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    run_id = client.post(f"/api/levels/{second_level}/runs", headers=headers, json={}).json["data"]["run_id"]
    for seq in range(16):
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        if seq == 15:
            assert data["difficulty"] == "Hard"
            missed_bank = data["topic"]["id"]
            client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "B"})
        else:
            client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    follow_up = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert follow_up["adaptive_follow_up"] is True
    assert follow_up["topic"]["id"] == missed_bank
    client.post(f"/api/attempts/{follow_up['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    for _ in range(8):
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        served = Counter(
            attempt.question.topic_bank_id
            for attempt in run.attempts
        )
        assert served == {bank_id: 5 for bank_id in banks}


def test_failed_assessment_snapshots_weak_and_unasked_subtopics(app, client):
    user_id, headers, first_level, second_level, unit_id, banks = make_unit(app)
    with app.app_context():
        unit = db.session.get(Unit, unit_id)
        first_questions = {bank_id: Question.query.filter_by(topic_bank_id=bank_id).all()[:5]
                           for bank_id in banks[:3]}
        prior = UnitAssessment(user_id=user_id, unit_id=unit_id, status="failed",
                               question_count=50, correct_count=5, score_pct=10)
        db.session.add(prior)
        db.session.flush()
        run = LevelRun(user_id=user_id, level_id=first_level, assessment_id=prior.id,
                       set_number=1, difficulty_mode="intermediate", question_count=25,
                       status="failed", answered_count=9, correct_count=5)
        db.session.add(run)
        db.session.flush()
        for question in first_questions[banks[0]][:3]:
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=first_level,
                                   question_id=question.id, seq_no=question.id % 25 + 1,
                                   served_difficulty=question.difficulty, outcome="wrong",
                                   is_correct=False))
        for index, question in enumerate(first_questions[banks[1]][:3]):
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=first_level,
                                   question_id=question.id, seq_no=index + 1,
                                   served_difficulty=question.difficulty,
                                   outcome="correct" if index < 2 else "wrong",
                                   is_correct=index < 2))
        for index, question in enumerate(first_questions[banks[2]][:3]):
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=first_level,
                                   question_id=question.id, seq_no=index + 7,
                                   served_difficulty=question.difficulty,
                                   outcome="correct", is_correct=True))
        db.session.commit()
    level_response = client.get(f"/api/levels/{first_level}", headers=headers).json["data"]
    focus_ids = {row["topic_bank_id"] for row in level_response["practice_focus"]}
    assert banks[0] in focus_ids and banks[1] in focus_ids
    assert banks[2] not in focus_ids
    assert set(banks[3:]).issubset(focus_ids)  # Unasked subtopics are included.
    started = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={})
    assert started.status_code == 201
    with app.app_context():
        assessment = UnitAssessment.query.filter_by(user_id=user_id, status="in_progress").one()
        assert set(assessment.practice_bank_ids) == focus_ids
        current_run = db.session.get(LevelRun, started.json["data"]["run_id"])
        planned_ids = {int(key) for key in current_run.slot_plan["topic_quota"]}
        assert planned_ids == focus_ids
    current_run_id = started.json["data"]["run_id"]
    for _ in range(25):
        data = client.get(f"/api/runs/{current_run_id}/next", headers=headers).json["data"]
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    second = client.post(f"/api/levels/{second_level}/runs", headers=headers, json={})
    assert second.status_code == 201
    with app.app_context():
        set2 = db.session.get(LevelRun, second.json["data"]["run_id"])
        assert {int(key) for key in set2.slot_plan["topic_quota"]} == focus_ids


def test_small_retry_pool_spills_to_other_topics_with_a_note(app, client):
    user_id, headers, first_level, _second, unit_id, banks = make_unit(app)
    with app.app_context():
        weak_questions = Question.query.filter_by(topic_bank_id=banks[0]).order_by(Question.id).all()
        for question in weak_questions[4:]:
            db.session.delete(question)
        prior = UnitAssessment(user_id=user_id, unit_id=unit_id, status="failed",
                               question_count=50, correct_count=12, score_pct=24)
        db.session.add(prior)
        db.session.flush()
        run = LevelRun(user_id=user_id, level_id=first_level, assessment_id=prior.id,
                       set_number=1, difficulty_mode="intermediate", question_count=25,
                       status="failed", answered_count=13, correct_count=12)
        db.session.add(run)
        db.session.flush()
        evidence = [(weak_questions[0], "wrong")]
        for bank_id in banks[1:]:
            evidence.extend((question, "correct") for question in
                            Question.query.filter_by(topic_bank_id=bank_id).order_by(Question.id).limit(3).all())
        for seq, (question, outcome) in enumerate(evidence, 1):
            db.session.add(Attempt(run_id=run.id, user_id=user_id, level_id=first_level,
                                   question_id=question.id, seq_no=seq,
                                   served_difficulty=question.difficulty, outcome=outcome,
                                   is_correct=outcome == "correct"))
            db.session.add(UserQuestionHistory(user_id=user_id, question_id=question.id, run_id=run.id,
                                               answered_at=datetime.utcnow()))
        db.session.commit()
    focus = client.get(f"/api/levels/{first_level}", headers=headers).json["data"]["practice_focus"]
    assert [item["topic_bank_id"] for item in focus] == [banks[0]]
    started = client.post(f"/api/levels/{first_level}/runs", headers=headers, json={})
    assert started.status_code == 201
    run_id = started.json["data"]["run_id"]
    notes = []
    for _ in range(25):
        data = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        if data.get("redistribution_note"):
            notes.append(data["redistribution_note"])
        client.post(f"/api/attempts/{data['attempt_id']}/submit", headers=headers, json={"answer": "A"})
    assert len(notes) == 22
    assert all("Subtopic 1" in note for note in notes)

