#!/usr/bin/env python3
"""Remove linearly decodable age-group information with INLP and test utility."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score

from chia_age_utils import AGE_GROUP_NAMES, macro_metrics, save_json


ROOT = Path(__file__).resolve().parents[1]


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--representations-dir", type=Path, default=ROOT / "outputs/05_representations/seed_13")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/06_inlp/seed_13")
    parser.add_argument("--seed", type=int, default=13)
    # The seed-13 protocol pilot showed that 125 directions were insufficient
    # for the prespecified erasure gate.  The final cap is deliberately high;
    # the validation threshold, not the cap, determines the stopping point.
    parser.add_argument("--max-iterations", type=int, default=100)
    parser.add_argument("--max-directions", type=int, default=512)
    parser.add_argument("--chance-tolerance", type=float, default=0.02)
    parser.add_argument("--minimum-pre-erasure-advantage", type=float, default=0.10)
    parser.add_argument("--classifier-c", type=float, default=1.0)
    return parser.parse_args()


def load_matrix(directory: Path, split: str, condition: str) -> dict[str, np.ndarray]:
    with np.load(directory / f"{split}_{condition}.npz") as loaded:
        return {key: loaded[key] for key in loaded.files}


def make_classifier(seed: int, c: float = 1.0) -> LogisticRegression:
    return LogisticRegression(
        C=c,
        max_iter=5000,
        class_weight="balanced",
        solver="lbfgs",
        random_state=seed,
    )


def project(X: np.ndarray, basis: np.ndarray) -> np.ndarray:
    if basis.size == 0:
        return X.copy()
    return X - (X @ basis.T) @ basis


def add_rowspace(existing: np.ndarray, weights: np.ndarray, maximum_new: int | None = None) -> np.ndarray:
    """Add an orthonormal basis for the novel rowspace in `weights`."""
    if weights.size == 0:
        return existing
    _, singular_values, right = np.linalg.svd(weights, full_matrices=False)
    candidates = right[singular_values > 1e-8]
    rows = [row.copy() for row in existing]
    added = 0
    for candidate in candidates:
        vector = candidate.astype(np.float64, copy=True)
        for row in rows:
            vector -= np.dot(vector, row) * row
        norm = np.linalg.norm(vector)
        if norm <= 1e-8:
            continue
        rows.append(vector / norm)
        added += 1
        if maximum_new is not None and added >= maximum_new:
            break
    if not rows:
        return np.empty((0, weights.shape[1]), dtype=np.float64)
    return np.stack(rows).astype(np.float64)


def train_inlp_basis(
    X_train: np.ndarray,
    age_train: np.ndarray,
    X_validation: np.ndarray,
    age_validation: np.ndarray,
    seed: int,
    max_iterations: int,
    max_directions: int,
    chance_threshold: float,
    c: float,
) -> tuple[np.ndarray, list[dict]]:
    basis = np.empty((0, X_train.shape[1]), dtype=np.float64)
    history: list[dict] = []
    for iteration in range(1, max_iterations + 1):
        train_projected = project(X_train, basis)
        validation_projected = project(X_validation, basis)
        classifier = make_classifier(seed + iteration, c)
        classifier.fit(train_projected, age_train)
        validation_prediction = classifier.predict(validation_projected)
        accuracy = float(accuracy_score(age_validation, validation_prediction))
        macro_f1 = float(f1_score(age_validation, validation_prediction, average="macro"))
        record = {
            "iteration": iteration,
            "directions_before": int(len(basis)),
            "validation_accuracy": accuracy,
            "validation_macro_f1": macro_f1,
        }
        if accuracy <= chance_threshold:
            record["stopped_before_projection"] = True
            history.append(record)
            break
        room = max_directions - len(basis)
        if room <= 0:
            record["stopped_at_direction_limit"] = True
            history.append(record)
            break
        updated = add_rowspace(basis, classifier.coef_, maximum_new=room)
        record["directions_after"] = int(len(updated))
        history.append(record)
        if len(updated) == len(basis):
            break
        basis = updated
    return basis, history


def shuffled_label_basis(
    X_train: np.ndarray,
    age_train: np.ndarray,
    target_directions: int,
    seed: int,
    c: float,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    basis = np.empty((0, X_train.shape[1]), dtype=np.float64)
    iteration = 0
    while len(basis) < target_directions and iteration < 10 * max(1, target_directions):
        iteration += 1
        labels = rng.permutation(age_train)
        classifier = make_classifier(seed + iteration, c)
        classifier.fit(project(X_train, basis), labels)
        basis = add_rowspace(basis, classifier.coef_, maximum_new=target_directions - len(basis))
    if len(basis) < target_directions:
        raise RuntimeError("Could not construct enough shuffled-label directions.")
    return basis


def random_basis(dimensions: int, directions: int, seed: int) -> np.ndarray:
    if directions == 0:
        return np.empty((0, dimensions), dtype=np.float64)
    rng = np.random.default_rng(seed)
    matrix = rng.normal(size=(dimensions, directions))
    q, _ = np.linalg.qr(matrix)
    return q[:, :directions].T.astype(np.float64)


def evaluate_condition(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_validation: np.ndarray,
    y_validation: np.ndarray,
    X_test: np.ndarray,
    y_test: np.ndarray,
    age_train: np.ndarray,
    age_validation: np.ndarray,
    age_test: np.ndarray,
    seed: int,
    c: float,
) -> tuple[dict, np.ndarray, np.ndarray]:
    task = make_classifier(seed, c)
    task.fit(X_train, y_train)
    task_metrics = {}
    for split, X, y in (
        ("validation", X_validation, y_validation),
        ("test", X_test, y_test),
    ):
        probability = task.predict_proba(X)[:, 1]
        prediction = (probability >= 0.5).astype(int)
        task_metrics[split] = macro_metrics(y, prediction, probability)

    probe = make_classifier(seed + 10000, c)
    probe.fit(X_train, age_train)
    probe_metrics = {}
    for split, X, y in (
        ("validation", X_validation, age_validation),
        ("test", X_test, age_test),
    ):
        prediction = probe.predict(X)
        probe_metrics[split] = {
            "accuracy": float(accuracy_score(y, prediction)),
            "macro_f1": float(f1_score(y, prediction, average="macro")),
        }
    test_probability = task.predict_proba(X_test)[:, 1]
    test_prediction = (test_probability >= 0.5).astype(int)
    return {"task": task_metrics, "age_probe": probe_metrics}, test_probability, test_prediction


def main() -> None:
    args = arguments()
    full = {split: load_matrix(args.representations_dir, split, "full") for split in ("train", "validation", "test")}
    no_age = {
        split: load_matrix(args.representations_dir, split, "no_age") for split in ("train", "validation", "test")
    }
    age_only = {
        split: load_matrix(args.representations_dir, split, "age_only") for split in ("train", "validation", "test")
    }
    group_to_int = {name: index for index, name in enumerate(AGE_GROUP_NAMES)}
    age_labels = {
        split: np.asarray([group_to_int[str(value)] for value in full[split]["age_group"]], dtype=int)
        for split in full
    }
    y = {split: full[split]["y"].astype(int) for split in full}

    full_mean = full["train"]["X"].mean(axis=0, keepdims=True, dtype=np.float64)
    X_full = {split: full[split]["X"].astype(np.float64) - full_mean for split in full}
    no_age_mean = no_age["train"]["X"].mean(axis=0, keepdims=True, dtype=np.float64)
    X_no_age = {split: no_age[split]["X"].astype(np.float64) - no_age_mean for split in no_age}
    age_only_mean = age_only["train"]["X"].mean(axis=0, keepdims=True, dtype=np.float64)
    X_age_only = {split: age_only[split]["X"].astype(np.float64) - age_only_mean for split in age_only}

    counts = np.bincount(age_labels["validation"], minlength=len(AGE_GROUP_NAMES))
    majority_accuracy = float(counts.max() / counts.sum())
    chance_threshold = majority_accuracy + args.chance_tolerance
    basis, history = train_inlp_basis(
        X_full["train"],
        age_labels["train"],
        X_full["validation"],
        age_labels["validation"],
        args.seed,
        args.max_iterations,
        args.max_directions,
        chance_threshold,
        args.classifier_c,
    )
    directions = len(basis)
    random = random_basis(X_full["train"].shape[1], directions, args.seed + 20000)
    shuffled = shuffled_label_basis(
        X_full["train"], age_labels["train"], directions, args.seed + 30000, args.classifier_c
    )

    matrices = {
        "original": X_full,
        "inlp": {split: project(X_full[split], basis) for split in X_full},
        "random_projection": {split: project(X_full[split], random) for split in X_full},
        "shuffled_label_projection": {split: project(X_full[split], shuffled) for split in X_full},
        "no_age": X_no_age,
        "age_only": X_age_only,
    }
    metrics = {}
    prediction_frame = pd.DataFrame(
        {
            "example_id": full["test"]["example_id"].astype(str),
            "trial_id": full["test"]["trial_id"].astype(str),
            "rule_id": full["test"]["rule_id"].astype(str),
            "label": y["test"],
            "age_group": full["test"]["age_group"].astype(str),
            "candidate_age_years": full["test"]["age_years"],
        }
    )
    for condition, values in matrices.items():
        condition_metrics, probability, prediction = evaluate_condition(
            values["train"],
            y["train"],
            values["validation"],
            y["validation"],
            values["test"],
            y["test"],
            age_labels["train"],
            age_labels["validation"],
            age_labels["test"],
            args.seed,
            args.classifier_c,
        )
        metrics[condition] = condition_metrics
        prediction_frame[f"probability_{condition}"] = probability
        prediction_frame[f"prediction_{condition}"] = prediction

    pre_probe = metrics["original"]["age_probe"]["validation"]["accuracy"]
    post_probe = metrics["inlp"]["age_probe"]["validation"]["accuracy"]
    summary = {
        "seed": args.seed,
        "representation_directory": str(args.representations_dir.resolve()),
        "dimensions": int(X_full["train"].shape[1]),
        "directions_removed": int(directions),
        "age_group_names": list(AGE_GROUP_NAMES),
        "validation_majority_accuracy": majority_accuracy,
        "inlp_stop_threshold": chance_threshold,
        "pre_erasure_probe_validation_accuracy": pre_probe,
        "post_erasure_probe_validation_accuracy": post_probe,
        "pre_erasure_probe_gate_passed": bool(
            pre_probe >= majority_accuracy + args.minimum_pre_erasure_advantage
        ),
        "erasure_gate_passed": bool(post_probe <= chance_threshold),
        "inlp_history": history,
        "metrics": metrics,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prediction_frame.to_csv(args.output_dir / "test_predictions.csv", index=False)
    np.savez_compressed(
        args.output_dir / "projection_bases.npz",
        inlp_basis=basis.astype(np.float32),
        random_basis=random.astype(np.float32),
        shuffled_label_basis=shuffled.astype(np.float32),
        training_mean=full_mean.astype(np.float32),
    )
    save_json(args.output_dir / "inlp_summary.json", summary)
    pd.DataFrame(history).to_csv(args.output_dir / "inlp_history.csv", index=False)
    print(json.dumps(summary, indent=2))

    if not summary["pre_erasure_probe_gate_passed"]:
        raise SystemExit(
            "STOP: age group was not sufficiently linearly decodable before INLP. "
            "The erasure experiment is not interpretable."
        )
    if not summary["erasure_gate_passed"]:
        raise SystemExit(
            "STOP: the post-INLP age probe remained above the prespecified majority-plus-tolerance threshold."
        )


if __name__ == "__main__":
    main()
