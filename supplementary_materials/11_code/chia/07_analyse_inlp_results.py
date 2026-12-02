#!/usr/bin/env python3
"""Aggregate encoder seeds and perform paired, trial-clustered comparisons."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score

from chia_age_utils import save_json


ROOT = Path(__file__).resolve().parents[1]
CONDITIONS = ("original", "inlp", "random_projection", "shuffled_label_projection", "no_age", "age_only")
COMPARISONS = (
    ("original", "inlp"),
    ("original", "random_projection"),
    ("inlp", "random_projection"),
    ("original", "shuffled_label_projection"),
    ("original", "no_age"),
    ("original", "age_only"),
)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dirs", type=Path, nargs="+", required=True)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/07_analysis")
    parser.add_argument("--bootstrap-replicates", type=int, default=10000)
    parser.add_argument("--permutation-replicates", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=20261117)
    return parser.parse_args()


def metrics(y: np.ndarray, probability: np.ndarray) -> dict[str, float]:
    prediction = (probability >= 0.5).astype(int)
    return {
        "accuracy": float(accuracy_score(y, prediction)),
        "macro_f1": float(f1_score(y, prediction, average="macro")),
        "roc_auc": float(roc_auc_score(y, probability)),
    }


def cluster_bootstrap(
    frame: pd.DataFrame,
    probability_a: np.ndarray,
    probability_b: np.ndarray,
    replicates: int,
    seed: int,
) -> dict[str, tuple[float, float]]:
    rng = np.random.default_rng(seed)
    trials = frame["trial_id"].astype(str).unique()
    indices = {trial: np.flatnonzero(frame["trial_id"].astype(str).to_numpy() == trial) for trial in trials}
    y = frame["label"].to_numpy(dtype=int)
    deltas = {"accuracy": [], "macro_f1": []}
    for _ in range(replicates):
        sampled = rng.choice(trials, size=len(trials), replace=True)
        take = np.concatenate([indices[trial] for trial in sampled])
        for metric_name in deltas:
            if metric_name == "accuracy":
                score_a = accuracy_score(y[take], probability_a[take] >= 0.5)
                score_b = accuracy_score(y[take], probability_b[take] >= 0.5)
            else:
                score_a = f1_score(y[take], probability_a[take] >= 0.5, average="macro")
                score_b = f1_score(y[take], probability_b[take] >= 0.5, average="macro")
            deltas[metric_name].append(float(score_a - score_b))
    return {
        metric_name: tuple(float(value) for value in np.quantile(values, [0.025, 0.975]))
        for metric_name, values in deltas.items()
    }


def cluster_sign_flip_p(
    frame: pd.DataFrame,
    prediction_a: np.ndarray,
    prediction_b: np.ndarray,
    replicates: int,
    seed: int,
) -> float:
    y = frame["label"].to_numpy(dtype=int)
    correct_delta = (prediction_a == y).astype(float) - (prediction_b == y).astype(float)
    trial_delta = (
        pd.DataFrame({"trial_id": frame["trial_id"].astype(str), "delta": correct_delta})
        .groupby("trial_id")["delta"]
        .mean()
        .to_numpy()
    )
    observed = abs(float(trial_delta.mean()))
    rng = np.random.default_rng(seed)
    exceed = 0
    for _ in range(replicates):
        signs = rng.choice([-1.0, 1.0], size=len(trial_delta))
        exceed += abs(float(np.mean(trial_delta * signs))) >= observed - 1e-15
    return float((exceed + 1) / (replicates + 1))


def holm_adjust(p_values: list[float]) -> list[float]:
    order = np.argsort(p_values)
    adjusted = np.empty(len(p_values), dtype=float)
    running = 0.0
    m = len(p_values)
    for rank, index in enumerate(order):
        value = min(1.0, (m - rank) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted.tolist()


def main() -> None:
    args = arguments()
    frames = [pd.read_csv(directory / "test_predictions.csv") for directory in args.run_dirs]
    base = frames[0][["example_id", "trial_id", "rule_id", "label", "age_group", "candidate_age_years"]].copy()
    for index, frame in enumerate(frames[1:], start=1):
        if not np.array_equal(base["example_id"].to_numpy(), frame["example_id"].to_numpy()):
            raise ValueError(f"Prediction order differs in run {args.run_dirs[index]}")
        if not np.array_equal(base["label"].to_numpy(), frame["label"].to_numpy()):
            raise ValueError(f"Labels differ in run {args.run_dirs[index]}")

    y = base["label"].to_numpy(dtype=int)
    ensemble_probability = {}
    per_seed_rows = []
    for condition in CONDITIONS:
        columns = [frame[f"probability_{condition}"].to_numpy(dtype=float) for frame in frames]
        ensemble_probability[condition] = np.mean(np.stack(columns), axis=0)
        for run_index, values in enumerate(columns):
            per_seed_rows.append(
                {"run": str(args.run_dirs[run_index]), "condition": condition, **metrics(y, values)}
            )

    summary_rows = [
        {"condition": condition, **metrics(y, probability)}
        for condition, probability in ensemble_probability.items()
    ]
    comparison_rows = []
    raw_cluster_p = []
    for comparison_index, (condition_a, condition_b) in enumerate(COMPARISONS):
        prob_a = ensemble_probability[condition_a]
        prob_b = ensemble_probability[condition_b]
        pred_a = (prob_a >= 0.5).astype(int)
        pred_b = (prob_b >= 0.5).astype(int)
        scores_a = metrics(y, prob_a)
        scores_b = metrics(y, prob_b)
        intervals = cluster_bootstrap(
            base, prob_a, prob_b, args.bootstrap_replicates, args.seed + comparison_index
        )
        a_only = int(np.sum((pred_a == y) & (pred_b != y)))
        b_only = int(np.sum((pred_a != y) & (pred_b == y)))
        mcnemar_p = float(binomtest(a_only, a_only + b_only, 0.5).pvalue) if a_only + b_only else 1.0
        cluster_p = cluster_sign_flip_p(
            base, pred_a, pred_b, args.permutation_replicates, args.seed + 100 + comparison_index
        )
        raw_cluster_p.append(cluster_p)
        comparison_rows.append(
            {
                "comparison": f"{condition_a}_minus_{condition_b}",
                "accuracy_delta": scores_a["accuracy"] - scores_b["accuracy"],
                "accuracy_ci_low": intervals["accuracy"][0],
                "accuracy_ci_high": intervals["accuracy"][1],
                "macro_f1_delta": scores_a["macro_f1"] - scores_b["macro_f1"],
                "macro_f1_ci_low": intervals["macro_f1"][0],
                "macro_f1_ci_high": intervals["macro_f1"][1],
                "a_correct_b_wrong": a_only,
                "a_wrong_b_correct": b_only,
                "exact_mcnemar_p": mcnemar_p,
                "trial_cluster_sign_flip_p": cluster_p,
            }
        )
    adjusted = holm_adjust(raw_cluster_p)
    for row, value in zip(comparison_rows, adjusted):
        row["trial_cluster_sign_flip_holm_p"] = value

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(per_seed_rows).to_csv(args.output_dir / "seed_level_metrics.csv", index=False)
    pd.DataFrame(summary_rows).to_csv(args.output_dir / "ensemble_metrics.csv", index=False)
    pd.DataFrame(comparison_rows).to_csv(args.output_dir / "paired_comparisons.csv", index=False)
    for condition, probability in ensemble_probability.items():
        base[f"probability_{condition}"] = probability
        base[f"prediction_{condition}"] = (probability >= 0.5).astype(int)
    base.to_csv(args.output_dir / "ensemble_test_predictions.csv", index=False)

    original = next(row for row in summary_rows if row["condition"] == "original")
    inlp = next(row for row in summary_rows if row["condition"] == "inlp")
    primary = next(row for row in comparison_rows if row["comparison"] == "original_minus_inlp")
    text = (
        "Controlled clinical-eligibility experiment (replace bracketed interpretation after checking gates):\n\n"
        f"The original representation achieved accuracy {original['accuracy']:.4f} and macro-F1 "
        f"{original['macro_f1']:.4f}. Following INLP, accuracy was {inlp['accuracy']:.4f} and "
        f"macro-F1 was {inlp['macro_f1']:.4f}. The paired accuracy difference (original minus "
        f"INLP) was {primary['accuracy_delta']:.4f} (trial-cluster bootstrap 95% CI "
        f"[{primary['accuracy_ci_low']:.4f}, {primary['accuracy_ci_high']:.4f}]; Holm-adjusted "
        f"trial-cluster permutation p={primary['trial_cluster_sign_flip_holm_p']:.4g}).\n"
    )
    (args.output_dir / "results_text_template.txt").write_text(text, encoding="utf-8")
    save_json(
        args.output_dir / "analysis_manifest.json",
        {
            "run_directories": [str(path.resolve()) for path in args.run_dirs],
            "test_examples": int(len(base)),
            "test_trials": int(base["trial_id"].nunique()),
            "bootstrap_replicates": args.bootstrap_replicates,
            "permutation_replicates": args.permutation_replicates,
            "ensemble_metrics": summary_rows,
            "paired_comparisons": comparison_rows,
        },
    )
    print(pd.DataFrame(summary_rows).to_string(index=False))
    print("\nPaired comparisons:")
    print(pd.DataFrame(comparison_rows).to_string(index=False))


if __name__ == "__main__":
    main()
