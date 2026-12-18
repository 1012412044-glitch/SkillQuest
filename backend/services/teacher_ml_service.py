"""Data-driven teacher ML insights with chronological features and grouped validation."""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
from threading import RLock

import numpy as np
from sklearn.cluster import KMeans
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    silhouette_score,
)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import func

from extensions import db
from models import Attempt, Level, LevelRun, Question, Syllabus, Unit, User
from services.revision_service import is_needs_revision


TARGET_HORIZON_QUESTIONS = 5
MIN_PREFIX_ATTEMPTS = 3
MIN_TRAIN_SAMPLES = 50
MIN_TRAIN_GROUPS = 12
MIN_CLASS_GROUPS = 4
MIN_CLUSTER_GROUPS = 6
MIN_CLUSTER_ATTEMPTS = 3
RISK_THRESHOLDS = ((0.35, "Low"), (0.65, "Moderate"), (1.01, "High"))

FEATURE_NAMES = (
    "prior_attempts_log",
    "prior_wrong_distinct",
    "non_correct_rate",
    "overall_accuracy",
    "easy_accuracy",
    "moderate_accuracy",
    "hard_accuracy",
    "easy_attempts_log",
    "moderate_attempts_log",
    "hard_attempts_log",
    "mean_response_time_sec",
    "response_time_observed",
    "mean_hints_per_question",
    "timeout_rate",
)

_CACHE_LOCK = RLock()
_CACHE_FINGERPRINT = {}
_CACHE_RESULT = {}


def _value(row, name, default=None):
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def _row_time(row):
    return _value(row, "submitted_at") or _value(row, "started_at") or datetime.min


def _group_attempts(rows):
    grouped = defaultdict(list)
    for row in rows:
        key = (int(_value(row, "student_id")), int(_value(row, "topic_bank_id")))
        grouped[key].append(row)
    for attempts in grouped.values():
        attempts.sort(
            key=lambda row: (
                _row_time(row),
                int(_value(row, "attempt_id", _value(row, "id", 0))),
            )
        )
    return grouped


def _unique_wrong_count(rows):
    return len({
        _value(row, "question_id")
        for row in rows
        if _value(row, "outcome") == "wrong"
    })


def features_from_history(rows):
    """Build numeric features from only the history passed to this function."""
    count = len(rows)
    if not count:
        return None

    correct = sum(_value(row, "outcome") == "correct" for row in rows)
    wrong = sum(_value(row, "outcome") == "wrong" for row in rows)
    timeout = sum(_value(row, "outcome") == "timeout" for row in rows)
    difficulty_attempts = {difficulty: 0 for difficulty in (1, 2, 3)}
    difficulty_correct = {difficulty: 0 for difficulty in (1, 2, 3)}
    for row in rows:
        difficulty = int(_value(row, "difficulty", 0))
        if difficulty in difficulty_attempts:
            difficulty_attempts[difficulty] += 1
            difficulty_correct[difficulty] += _value(row, "outcome") == "correct"

    times = [
        max(0, float(_value(row, "time_taken_sec")))
        for row in rows
        if _value(row, "time_taken_sec") is not None
    ]
    hints = sum(max(0, int(_value(row, "hints_viewed", 0) or 0)) for row in rows)
    rates = {
        difficulty: (
            difficulty_correct[difficulty] / difficulty_attempts[difficulty]
            if difficulty_attempts[difficulty]
            else 0.5
        )
        for difficulty in (1, 2, 3)
    }
    return {
        "prior_attempts_log": math.log1p(count),
        "prior_wrong_distinct": float(_unique_wrong_count(rows)),
        "non_correct_rate": (wrong + timeout) / count,
        "overall_accuracy": correct / count,
        "easy_accuracy": rates[1],
        "moderate_accuracy": rates[2],
        "hard_accuracy": rates[3],
        "easy_attempts_log": math.log1p(difficulty_attempts[1]),
        "moderate_attempts_log": math.log1p(difficulty_attempts[2]),
        "hard_attempts_log": math.log1p(difficulty_attempts[3]),
        "mean_response_time_sec": float(np.mean(times)) if times else 0.0,
        "response_time_observed": float(bool(times)),
        "mean_hints_per_question": hints / count,
        "timeout_rate": timeout / count,
    }


def prepare_training_samples(rows):
    """Create past-only feature snapshots and next-five-question targets.

    A positive label means combined past and future performance meets the shared
    minimum-answered and accuracy revision rule.
    A negative label is emitted only when all five future questions are observed,
    avoiding treating incomplete histories as confirmed non-events.
    """
    grouped = _group_attempts(rows)
    features, labels, groups, metadata = [], [], [], []
    current_features, current_wrong_counts, current_attempt_counts, current_correct_counts = {}, {}, {}, {}

    for key, attempts in grouped.items():
        current_wrong = _unique_wrong_count(attempts)
        current_wrong_counts[key] = current_wrong
        current_attempt_counts[key] = len(attempts)
        current_correct_counts[key] = sum(_value(row, "outcome") == "correct" for row in attempts)
        if len(attempts) >= MIN_PREFIX_ATTEMPTS:
            current_features[key] = features_from_history(attempts)

        for cutoff in range(MIN_PREFIX_ATTEMPTS, len(attempts)):
            past = attempts[:cutoff]
            past_wrong = _unique_wrong_count(past)
            if is_needs_revision(len(past), sum(_value(row, "outcome") == "correct" for row in past)):
                break
            future = attempts[cutoff:cutoff + TARGET_HORIZON_QUESTIONS]
            combined = past + future
            positive = is_needs_revision(len(combined), sum(_value(row, "outcome") == "correct" for row in combined))
            if len(future) < TARGET_HORIZON_QUESTIONS and not positive:
                continue

            vector = features_from_history(past)
            if vector is None:
                continue
            features.append([vector[name] for name in FEATURE_NAMES])
            labels.append(int(positive))
            groups.append(key)
            metadata.append({
                "group": key,
                "feature_question_ids": [_value(row, "question_id") for row in past],
                "target_question_ids": [_value(row, "question_id") for row in future],
                "label": int(positive),
            })

    return {
        "features": features,
        "labels": labels,
        "groups": groups,
        "metadata": metadata,
        "current_features": current_features,
        "current_wrong_counts": current_wrong_counts,
        "current_attempt_counts": current_attempt_counts,
        "current_correct_counts": current_correct_counts,
    }


def _new_classifier():
    return make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=1000, random_state=42),
    )


def _risk_category(probability):
    for threshold, label in RISK_THRESHOLDS:
        if probability < threshold:
            return label
    return "High"


def _grouped_holdout(features, labels, groups):
    group_count = len(set(groups))
    if group_count < MIN_TRAIN_GROUPS:
        return None
    positive_groups = {group for group, label in zip(groups, labels) if label == 1}
    negative_groups = {group for group, label in zip(groups, labels) if label == 0}
    if min(len(positive_groups), len(negative_groups)) < MIN_CLASS_GROUPS:
        return None

    x = np.asarray(features, dtype=float)
    y = np.asarray(labels, dtype=int)
    group_values = np.asarray([f"{student_id}:{topic_bank_id}" for student_id, topic_bank_id in groups], dtype=object)
    for seed in range(42, 142):
        splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
        train_indices, test_indices = next(splitter.split(x, y, group_values))
        if len(set(y[train_indices])) == 2 and len(set(y[test_indices])) == 2:
            return x, y, group_values, train_indices, test_indices
    return None


def _evaluation_metrics(y_true, probabilities):
    predictions = (probabilities >= 0.5).astype(int)
    return {
        "accuracy": round(float(accuracy_score(y_true, predictions)), 3),
        "precision": round(float(precision_score(y_true, predictions, zero_division=0)), 3),
        "recall": round(float(recall_score(y_true, predictions, zero_division=0)), 3),
        "f1": round(float(f1_score(y_true, predictions, zero_division=0)), 3),
        "roc_auc": round(float(roc_auc_score(y_true, probabilities)), 3),
        "brier_score": round(float(brier_score_loss(y_true, probabilities)), 3),
    }


def _revision_risk_predictions(dataset):
    features = dataset["features"]
    labels = dataset["labels"]
    groups = dataset["groups"]
    current = dataset["current_features"]
    wrong_counts = dataset["current_wrong_counts"]
    attempts_counts = dataset["current_attempt_counts"]
    correct_counts = dataset["current_correct_counts"]

    sample_count = len(labels)
    group_count = len(set(groups))
    base_status = {
        "status": "insufficient_data_to_train",
        "message": "Insufficient historical data to train and evaluate a revision-risk model.",
        "sample_count": sample_count,
        "group_count": group_count,
        "evaluation": None,
    }
    by_group = {}

    if sample_count < MIN_TRAIN_SAMPLES or group_count < MIN_TRAIN_GROUPS:
        return base_status, by_group

    split = _grouped_holdout(features, labels, groups)
    if split is None:
        base_status["message"] = (
            "Insufficient positive and negative historical groups for a valid grouped train/test split."
        )
        return base_status, by_group

    x, y, group_values, train_indices, test_indices = split
    evaluation_model = _new_classifier()
    evaluation_model.fit(x[train_indices], y[train_indices])
    test_probabilities = evaluation_model.predict_proba(x[test_indices])[:, 1]
    metrics = _evaluation_metrics(y[test_indices], test_probabilities)
    summary = {
        "status": "ready",
        "message": "Risk estimates use past-attempt features and a student-subtopic-grouped holdout evaluation.",
        "sample_count": sample_count,
        "group_count": group_count,
        "evaluation": {
            **metrics,
            "train_samples": int(len(train_indices)),
            "test_samples": int(len(test_indices)),
            "train_groups": len(set(group_values[train_indices])),
            "test_groups": len(set(group_values[test_indices])),
            "split": "GroupShuffleSplit, 75/25 by student-subtopic",
            "target": "Needs Revision rule reached within the next five graded responses",
        },
    }

    # Cross-fit by student-subtopic so an entity's earlier snapshots cannot train
    # the model that produces its current probability.
    sample_groups = set(groups)
    group_to_model = {}
    folds = min(5, group_count)
    if folds >= 2:
        splitter = GroupKFold(n_splits=folds)
        for fit_indices, held_indices in splitter.split(x, y, group_values):
            if len(set(y[fit_indices])) < 2:
                continue
            fold_model = _new_classifier()
            fold_model.fit(x[fit_indices], y[fit_indices])
            for group in set(group_values[held_indices]):
                group_to_model[group] = fold_model

    # New histories with no labeled snapshots are absent from training groups,
    # so the final model is also out-of-group for those entities.
    final_model = _new_classifier()
    final_model.fit(x, y)
    for group, vector in current.items():
        if is_needs_revision(attempts_counts.get(group, 0), correct_counts.get(group, 0)):
            by_group[group] = {
                "status": "rule_already_needs_revision",
                "probability": None,
                "category": None,
                "message": "The independent Needs Revision rule is already met.",
            }
            continue
        if attempts_counts.get(group, 0) < MIN_PREFIX_ATTEMPTS:
            by_group[group] = {
                "status": "insufficient_history",
                "probability": None,
                "category": None,
                "message": "At least three saved attempts are needed for a risk estimate.",
            }
            continue
        group_token = f"{group[0]}:{group[1]}"
        model = group_to_model.get(group_token) if group in sample_groups else final_model
        if model is None:
            by_group[group] = {
                "status": "insufficient_fold_data",
                "probability": None,
                "category": None,
                "message": "A grouped model could not be fit without this student's subtopic history.",
            }
            continue
        probability = float(model.predict_proba(
            np.asarray([[vector[name] for name in FEATURE_NAMES]], dtype=float)
        )[0, 1])
        by_group[group] = {
            "status": "available",
            "probability": round(probability, 4),
            "category": _risk_category(probability),
            "message": "Model estimate; the Needs Revision rule is shown separately.",
        }
    return summary, by_group


def _cluster_patterns(dataset):
    features = dataset["current_features"]
    counts = dataset["current_attempt_counts"]
    eligible = {
        key: value for key, value in features.items()
        if counts.get(key, 0) >= MIN_CLUSTER_ATTEMPTS
    }
    group_count = len(eligible)
    unavailable = {
        "status": "insufficient_data",
        "message": "At least six student histories with three graded attempts each are needed for clustering.",
        "eligible_group_count": group_count,
        "cluster_count": 0,
        "silhouette": None,
    }
    if group_count < MIN_CLUSTER_GROUPS:
        return unavailable, {}

    keys = list(eligible)
    raw = np.asarray(
        [[eligible[key][name] for name in FEATURE_NAMES] for key in keys],
        dtype=float,
    )
    unique_count = len(np.unique(raw, axis=0))
    if unique_count < 2:
        unavailable["status"] = "insufficient_variation"
        unavailable["message"] = "Student-subtopic histories are identical; no meaningful clusters can be formed."
        return unavailable, {}

    scaler = StandardScaler()
    scaled = scaler.fit_transform(raw)
    max_clusters = min(3, group_count - 1, unique_count)
    candidates = []
    for cluster_count in range(2, max_clusters + 1):
        model = KMeans(n_clusters=cluster_count, n_init=10, random_state=42)
        labels = model.fit_predict(scaled)
        if len(set(labels)) != cluster_count:
            continue
        score = float(silhouette_score(scaled, labels))
        candidates.append((score, cluster_count, model, labels))
    if not candidates:
        unavailable["status"] = "unable_to_cluster"
        unavailable["message"] = "The available performance rows do not support a valid cluster separation."
        return unavailable, {}

    silhouette, cluster_count, model, labels = max(candidates, key=lambda row: row[0])
    centers = scaler.inverse_transform(model.cluster_centers_)
    ordered = sorted(
        range(cluster_count),
        key=lambda idx: centers[idx][FEATURE_NAMES.index("overall_accuracy")],
    )
    rank_labels = {cluster_id: f"Group {chr(65 + rank)}" for rank, cluster_id in enumerate(ordered)}
    global_median_time = float(np.median(raw[:, FEATURE_NAMES.index("mean_response_time_sec")]))
    global_median_hints = float(np.median(raw[:, FEATURE_NAMES.index("mean_hints_per_question")]))
    difficulty_names = ("Easy", "Moderate", "Hard")
    assignment = {}
    for row_index, key in enumerate(keys):
        cluster_id = int(labels[row_index])
        center = centers[cluster_id]
        lowest_difficulty_index = min(
            range(3),
            key=lambda idx: center[FEATURE_NAMES.index(
                ("easy_accuracy", "moderate_accuracy", "hard_accuracy")[idx]
            )],
        )
        explanation = rank_labels[cluster_id] + " observed pattern"
        accuracy = max(0.0, min(1.0, center[FEATURE_NAMES.index("overall_accuracy")]))
        explanation += f" ({accuracy:.0%} average observed accuracy)"
        difficulty_values = [
            center[FEATURE_NAMES.index(name)]
            for name in ("easy_accuracy", "moderate_accuracy", "hard_accuracy")
        ]
        if max(difficulty_values) - min(difficulty_values) >= 0.12:
            explanation += f"; lowest results are on {difficulty_names[lowest_difficulty_index]} questions"
        if center[FEATURE_NAMES.index("mean_response_time_sec")] > global_median_time:
            explanation += "; longer-than-median response times"
        if center[FEATURE_NAMES.index("mean_hints_per_question")] > global_median_hints:
            explanation += "; higher-than-median hint use"
        assignment[key] = {
            "status": "available",
            "cluster_id": cluster_id + 1,
            "label": rank_labels[cluster_id],
            "explanation": explanation + ".",
            "message": "Descriptive grouping of observed performance, not a diagnosis.",
        }
    return {
        "status": "ready",
        "message": "K-Means grouped scaled performance features; labels describe observed patterns only.",
        "eligible_group_count": group_count,
        "cluster_count": cluster_count,
        "silhouette": round(silhouette, 3),
        "features": list(FEATURE_NAMES),
    }, assignment


def _load_attempt_rows(subject_id=None):
    query = (
        db.session.query(
            Attempt.id.label("attempt_id"),
            Attempt.user_id.label("student_id"),
            Question.topic_bank_id,
            Question.id.label("question_id"),
            Attempt.served_difficulty.label("difficulty"),
            Attempt.outcome,
            Attempt.time_taken_sec,
            Attempt.hints_viewed,
            Attempt.started_at,
            Attempt.submitted_at,
        )
        .join(Question, Question.id == Attempt.question_id)
        .join(LevelRun, LevelRun.id == Attempt.run_id)
        .join(User, User.id == Attempt.user_id)
        .join(Level, Level.id == LevelRun.level_id)
        .join(Unit, Unit.id == Level.unit_id)
        .join(Syllabus, Syllabus.id == Unit.syllabus_id)
        .filter(
            User.role == "student",
            LevelRun.user_id == Attempt.user_id,
            Syllabus.user_id == User.id,
            Question.q_type == "mcq",
            Attempt.served_difficulty.in_((1, 2, 3)),
            Attempt.outcome.in_(("correct", "wrong", "timeout")),
        )
        .order_by(func.coalesce(Attempt.submitted_at, Attempt.started_at), Attempt.id)
    )
    if subject_id is not None:
        query = query.filter(Syllabus.subject_id == subject_id)
    return query.all()


def _fingerprint(rows):
    signature = [
        (
            row.attempt_id, row.student_id, row.topic_bank_id, row.question_id,
            row.difficulty, row.outcome, row.time_taken_sec, row.hints_viewed,
            row.started_at.isoformat() if row.started_at else None,
            row.submitted_at.isoformat() if row.submitted_at else None,
        )
        for row in rows
    ]
    payload = json.dumps(signature, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def teacher_ml_insights(subject_id=None):
    """Return cached, data-derived risk and cluster insights for teacher analytics."""
    rows = _load_attempt_rows(subject_id)
    fingerprint = _fingerprint(rows)
    cache_key = subject_id
    with _CACHE_LOCK:
        if fingerprint == _CACHE_FINGERPRINT.get(cache_key) and cache_key in _CACHE_RESULT:
            return deepcopy(_CACHE_RESULT[cache_key])

        dataset = prepare_training_samples(rows)
        risk_summary, risk_by_group = _revision_risk_predictions(dataset)
        cluster_summary, clusters_by_group = _cluster_patterns(dataset)
        group_keys = set(dataset["current_features"]) | set(dataset["current_wrong_counts"])
        by_student_topic = {}
        for student_id, topic_bank_id in group_keys:
            risk = risk_by_group.get((student_id, topic_bank_id))
            if risk is None:
                if risk_summary["status"] != "ready":
                    risk = {
                        "status": "insufficient_data_to_train",
                        "probability": None,
                        "category": None,
                        "message": risk_summary["message"],
                    }
                elif is_needs_revision(
                    dataset["current_attempt_counts"].get((student_id, topic_bank_id), 0),
                    dataset["current_correct_counts"].get((student_id, topic_bank_id), 0),
                ):
                    risk = {
                        "status": "rule_already_needs_revision",
                        "probability": None,
                        "category": None,
                        "message": "The independent Needs Revision rule is already met.",
                    }
                else:
                    risk = {
                        "status": "insufficient_history",
                        "probability": None,
                        "category": None,
                        "message": "At least three saved attempts are needed for a risk estimate.",
                    }
            cluster = clusters_by_group.get((student_id, topic_bank_id), {
                "status": cluster_summary["status"],
                "cluster_id": None,
                "label": None,
                "explanation": cluster_summary["message"],
                "message": cluster_summary["message"],
            })
            by_student_topic[f"{student_id}:{topic_bank_id}"] = {
                "revision_risk": risk,
                "performance_cluster": cluster,
            }

        result = {
            "revision_risk": risk_summary,
            "performance_clusters": cluster_summary,
            "by_student_topic": by_student_topic,
        }
        _CACHE_FINGERPRINT[cache_key] = fingerprint
        _CACHE_RESULT[cache_key] = deepcopy(result)
        return result


def teacher_kmeans_insights(subject_id=None):
    """Return only descriptive, data-derived K-Means groups for teacher analytics."""
    rows = _load_attempt_rows(subject_id)
    dataset = prepare_training_samples(rows)
    by_student = {}
    grouped_features = {}
    grouped_counts = {}
    for (student_id, _topic_id), vector in dataset["current_features"].items():
        grouped_features.setdefault(student_id, []).append(vector)
        grouped_counts[student_id] = grouped_counts.get(student_id, 0) + dataset["current_attempt_counts"].get((student_id, _topic_id), 0)
    student_vectors = {
        (student_id, 0): {
            feature: float(np.mean([vector[feature] for vector in vectors]))
            for feature in FEATURE_NAMES
        }
        for student_id, vectors in grouped_features.items()
    }
    cluster_dataset = {
        "current_features": student_vectors,
        "current_attempt_counts": {(student_id, 0): count for student_id, count in grouped_counts.items()},
    }
    cluster_summary, clusters_by_group = _cluster_patterns(cluster_dataset)
    by_student = {student_id: cluster for (student_id, _), cluster in clusters_by_group.items()}
    return {
        "performance_clusters": cluster_summary,
        "by_student": by_student,
    }


def clear_teacher_ml_cache():
    """Clear the process-local cache; exposed for isolated tests only."""
    with _CACHE_LOCK:
        _CACHE_FINGERPRINT.clear()
        _CACHE_RESULT.clear()
