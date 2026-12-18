from datetime import datetime, timedelta

from services.teacher_ml_service import (
    FEATURE_NAMES,
    _cluster_patterns,
    _grouped_holdout,
    _revision_risk_predictions,
    features_from_history,
    prepare_training_samples,
)


def make_attempt(student_id, topic_bank_id, index, outcome, *, difficulty=None, seconds=None, hints=None):
    return {
        "student_id": student_id,
        "topic_bank_id": topic_bank_id,
        "attempt_id": index + 1,
        "question_id": f"{student_id}-{topic_bank_id}-{index}",
        "difficulty": difficulty or (index % 3) + 1,
        "outcome": outcome,
        "time_taken_sec": seconds if seconds is not None else 30 + index * 5,
        "hints_viewed": hints if hints is not None else index % 2,
        "started_at": datetime(2026, 1, 1) + timedelta(minutes=index),
        "submitted_at": datetime(2026, 1, 1) + timedelta(minutes=index, seconds=20),
    }


def training_histories():
    rows = []
    # Positive histories reach the shared low-accuracy revision rule.
    for student_id in range(1, 9):
        outcomes = ["wrong"] * 5 + ["correct"] * 7
        rows.extend(
            make_attempt(student_id, 1, index, outcome)
            for index, outcome in enumerate(outcomes)
        )
    # Negative histories have a full future horizon but do not reach the rule.
    for student_id in range(20, 32):
        outcomes = ["wrong" if student_id % 3 == 0 else "correct"] + ["correct"] * 11
        rows.extend(
            make_attempt(student_id, 1, index, outcome)
            for index, outcome in enumerate(outcomes)
        )
    # An unlabeled current history can receive an out-of-group prediction.
    rows.extend(
        make_attempt(99, 1, index, outcome)
        for index, outcome in enumerate(["correct", "wrong", "correct", "correct"])
    )
    return rows


def test_feature_preparation_uses_past_attempts_only_and_chronological_targets():
    history = [
        make_attempt(1, 7, index, outcome)
        for index, outcome in enumerate(["correct", "wrong", "correct", "wrong", "wrong", "correct", "correct", "correct"])
    ]
    dataset = prepare_training_samples(list(reversed(history)))
    assert dataset["features"]
    assert len(dataset["features"][0]) == len(FEATURE_NAMES)
    assert dataset["metadata"]
    for sample in dataset["metadata"]:
        assert set(sample["feature_question_ids"]).isdisjoint(sample["target_question_ids"])
        assert sample["feature_question_ids"][-1] < sample["target_question_ids"][0]

    original_data = prepare_training_samples(history)
    changed_history = [dict(row) for row in history]
    changed_history[3]["outcome"] = (
        "wrong" if changed_history[3]["outcome"] != "wrong" else "correct"
    )
    changed_data = prepare_training_samples(changed_history)
    assert original_data["features"][0] == changed_data["features"][0]


def test_logistic_regression_reports_metrics_and_probability_when_data_is_sufficient():
    dataset = prepare_training_samples(training_histories())
    summary, predictions = _revision_risk_predictions(dataset)
    assert summary["status"] == "ready"
    assert summary["sample_count"] >= 30
    assert summary["group_count"] >= 10
    assert summary["evaluation"]["split"] == "GroupShuffleSplit, 75/25 by student-subtopic"
    assert {"accuracy", "precision", "recall", "f1", "roc_auc", "brier_score"} <= set(summary["evaluation"])
    current = predictions[(99, 1)]
    assert current["status"] == "available"
    assert 0 <= current["probability"] <= 1
    assert current["category"] in {"Low", "Moderate", "High"}


def test_train_test_split_holds_out_whole_student_subtopics():
    dataset = prepare_training_samples(training_histories())
    split = _grouped_holdout(dataset["features"], dataset["labels"], dataset["groups"])
    assert split is not None
    _x, _y, groups, train_indices, test_indices = split
    assert set(groups[train_indices]).isdisjoint(set(groups[test_indices]))


def test_insufficient_training_history_returns_explicit_status():
    dataset = prepare_training_samples([
        make_attempt(1, 1, index, "correct")
        for index in range(4)
    ])
    summary, predictions = _revision_risk_predictions(dataset)
    cluster_summary, clusters = _cluster_patterns(dataset)
    assert summary["status"] == "insufficient_data_to_train"
    assert "Insufficient" in summary["message"]
    assert summary["evaluation"] is None
    assert predictions == {}
    assert cluster_summary["status"] == "insufficient_data"
    assert clusters == {}


def test_kmeans_clusters_scaled_student_subtopic_performance():
    rows = []
    for student_id in range(1, 9):
        correct_count = 3 + (student_id % 4)
        outcomes = ["correct"] * correct_count + ["wrong"] * (8 - correct_count)
        rows.extend(
            make_attempt(
                student_id,
                5,
                index,
                outcome,
                seconds=20 + student_id * 10,
                hints=student_id % 3,
            )
            for index, outcome in enumerate(outcomes)
        )
    dataset = prepare_training_samples(rows)
    summary, assignments = _cluster_patterns(dataset)
    assert summary["status"] == "ready"
    assert summary["cluster_count"] in {2, 3}
    assert summary["eligible_group_count"] == 8
    assert len(assignments) == 8
    assert all(item["status"] == "available" for item in assignments.values())
    assert all("observed" in item["explanation"] for item in assignments.values())
    assert all("diagnosis" in item["message"] for item in assignments.values())


def test_kmeans_handles_identical_histories_without_fabricating_clusters():
    rows = []
    for student_id in range(1, 7):
        rows.extend(
            make_attempt(student_id, 3, index, "correct", seconds=60, hints=1)
            for index in range(4)
        )
    dataset = prepare_training_samples(rows)
    summary, assignments = _cluster_patterns(dataset)
    assert summary["status"] == "insufficient_variation"
    assert assignments == {}


def test_empty_ml_dataset_is_safe():
    dataset = prepare_training_samples([])
    risk_summary, predictions = _revision_risk_predictions(dataset)
    cluster_summary, clusters = _cluster_patterns(dataset)
    assert risk_summary["status"] == "insufficient_data_to_train"
    assert predictions == {}
    assert cluster_summary["status"] == "insufficient_data"
    assert clusters == {}
