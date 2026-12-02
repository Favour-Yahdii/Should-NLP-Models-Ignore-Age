#!/usr/bin/env python3
"""Generate subgroup analyses, figures, LaTeX, and a manual error sample."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score


ROOT = Path(__file__).resolve().parents[1]
CONDITIONS = (
    "original",
    "inlp",
    "random_projection",
    "shuffled_label_projection",
    "no_age",
    "age_only",
)
AGE_ORDER = ("under_5", "5_to_17", "18_to_44", "45_to_64", "65_to_74", "75_plus")
AGE_LABELS = {
    "under_5": "Under 5",
    "5_to_17": "5–17",
    "18_to_44": "18–44",
    "45_to_64": "45–64",
    "65_to_74": "65–74",
    "75_plus": "75+",
}
CONDITION_LABELS = {
    "original": "Original",
    "inlp": "INLP",
    "random_projection": "Random",
    "shuffled_label_projection": "Shuffled-label",
    "no_age": "No age",
    "age_only": "Age only",
}


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--analysis-dir", type=Path, default=ROOT / "outputs/07_analysis")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "outputs/03_eligibility_dataset")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/08_reporting")
    parser.add_argument("--bootstrap-replicates", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=20261118)
    parser.add_argument("--error-sample-per-age-group", type=int, default=5)
    return parser.parse_args()


def scores(y: np.ndarray, probability: np.ndarray) -> dict[str, float]:
    prediction = (probability >= 0.5).astype(int)
    result = {
        "accuracy": float(accuracy_score(y, prediction)),
        "macro_f1": float(f1_score(y, prediction, average="macro")),
    }
    result["roc_auc"] = float(roc_auc_score(y, probability)) if len(np.unique(y)) == 2 else np.nan
    return result


def trial_cluster_interval(frame: pd.DataFrame, replicates: int, seed: int) -> tuple[float, float, float]:
    y = frame["label"].to_numpy(dtype=int)
    original = frame["prediction_original"].to_numpy(dtype=int)
    inlp = frame["prediction_inlp"].to_numpy(dtype=int)
    observed = float(np.mean(original == y) - np.mean(inlp == y))
    trial_values = frame["trial_id"].astype(str).to_numpy()
    trials = np.unique(trial_values)
    indices = {trial: np.flatnonzero(trial_values == trial) for trial in trials}
    rng = np.random.default_rng(seed)
    values = np.empty(replicates, dtype=float)
    for index in range(replicates):
        sampled = rng.choice(trials, size=len(trials), replace=True)
        take = np.concatenate([indices[trial] for trial in sampled])
        values[index] = np.mean(original[take] == y[take]) - np.mean(inlp[take] == y[take])
    low, high = np.quantile(values, [0.025, 0.975])
    return observed, float(low), float(high)


def latex_escape(value: str) -> str:
    return value.replace("&", r"\&").replace("_", r"\_").replace("%", r"\%")


def main() -> None:
    args = arguments()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    predictions = pd.read_csv(args.analysis_dir / "ensemble_test_predictions.csv")
    test = pd.read_csv(args.data_dir / "test.csv.gz")
    rules = pd.read_csv(args.data_dir / "rules_used.csv")

    test_columns = ["example_id", "criterion_type", "criterion_text", "rule_satisfied"]
    frame = predictions.merge(test[test_columns], on="example_id", how="left", validate="one_to_one")
    rule_columns = [
        "rule_id",
        "parse_method",
        "final_minimum_age_years",
        "final_maximum_age_years",
        "final_minimum_inclusive",
        "final_maximum_inclusive",
    ]
    frame = frame.merge(rules[rule_columns], on="rule_id", how="left", validate="many_to_one")
    if frame["criterion_text"].isna().any():
        raise RuntimeError("Some ensemble predictions did not join to the frozen test set.")

    subgroup_rows: list[dict] = []
    for grouping in ("overall", "age_group", "criterion_type"):
        groups = [("all", frame)] if grouping == "overall" else frame.groupby(grouping, sort=False)
        for group, subset in groups:
            y = subset["label"].to_numpy(dtype=int)
            for condition in CONDITIONS:
                result = scores(y, subset[f"probability_{condition}"].to_numpy(dtype=float))
                subgroup_rows.append(
                    {
                        "grouping": grouping,
                        "group": str(group),
                        "condition": condition,
                        "n": int(len(subset)),
                        "trials": int(subset["trial_id"].nunique()),
                        **result,
                    }
                )
    subgroup = pd.DataFrame(subgroup_rows)
    subgroup.to_csv(args.output_dir / "subgroup_metrics.csv", index=False)

    delta_rows = []
    for index, group in enumerate(AGE_ORDER):
        subset = frame.loc[frame["age_group"] == group].reset_index(drop=True)
        estimate, low, high = trial_cluster_interval(
            subset, args.bootstrap_replicates, args.seed + index
        )
        delta_rows.append(
            {
                "age_group": group,
                "age_group_label": AGE_LABELS[group],
                "n": int(len(subset)),
                "trials": int(subset["trial_id"].nunique()),
                "original_accuracy": float(np.mean(subset["prediction_original"] == subset["label"])),
                "inlp_accuracy": float(np.mean(subset["prediction_inlp"] == subset["label"])),
                "accuracy_difference": estimate,
                "ci_low": low,
                "ci_high": high,
            }
        )
    delta_frame = pd.DataFrame(delta_rows)
    delta_frame.to_csv(args.output_dir / "age_group_differences.csv", index=False)

    original_correct = frame["prediction_original"] == frame["label"]
    inlp_correct = frame["prediction_inlp"] == frame["label"]
    frame["error_transition"] = np.select(
        [original_correct & ~inlp_correct, ~original_correct & inlp_correct, original_correct & inlp_correct],
        ["original_correct_inlp_wrong", "original_wrong_inlp_correct", "both_correct"],
        default="both_wrong",
    )
    frame["inlp_error_type"] = np.where(
        frame["prediction_inlp"] == 1, "false_eligible", "false_ineligible"
    )
    all_errors = frame.loc[frame["error_transition"] == "original_correct_inlp_wrong"].copy()
    all_errors.to_csv(args.output_dir / "all_original_correct_inlp_wrong.csv.gz", index=False, compression="gzip")

    sampled_parts = []
    for index, group in enumerate(AGE_ORDER):
        candidates = all_errors.loc[all_errors["age_group"] == group].copy()
        # Prefer distinct rules and trials so the review covers varied criteria.
        candidates = candidates.sample(frac=1, random_state=args.seed + index)
        diverse = candidates.drop_duplicates(["trial_id", "rule_id"])
        chosen = diverse.head(args.error_sample_per_age_group)
        if len(chosen) < args.error_sample_per_age_group:
            remaining = candidates.loc[~candidates["example_id"].isin(chosen["example_id"])]
            chosen = pd.concat(
                [chosen, remaining.head(args.error_sample_per_age_group - len(chosen))]
            )
        sampled_parts.append(chosen)
    error_sample = pd.concat(sampled_parts, ignore_index=True)
    error_sample["human_pattern_code"] = ""
    error_sample["human_notes"] = ""
    error_columns = [
        "example_id",
        "trial_id",
        "rule_id",
        "criterion_type",
        "criterion_text",
        "candidate_age_years",
        "age_group",
        "label",
        "prediction_original",
        "prediction_inlp",
        "probability_original",
        "probability_inlp",
        "inlp_error_type",
        "parse_method",
        "final_minimum_age_years",
        "final_maximum_age_years",
        "final_minimum_inclusive",
        "final_maximum_inclusive",
        "human_pattern_code",
        "human_notes",
    ]
    error_sample[error_columns].to_csv(args.output_dir / "error_analysis_sample.csv", index=False)

    overall = subgroup.loc[subgroup["grouping"] == "overall"].set_index("condition")
    latex_lines = [
        r"\begin{table}[t]",
        r"\centering",
        r"\small",
        r"\caption{Performance in the controlled clinical-trial eligibility experiment.}",
        r"\label{tab:chia_inlp_results}",
        r"\begin{tabular}{lrrr}",
        r"\hline",
        r"\textbf{Condition} & \textbf{Accuracy (\%)} & \textbf{Macro-F1 (\%)} & \textbf{ROC-AUC} \\",
        r"\hline",
    ]
    for condition in CONDITIONS:
        row = overall.loc[condition]
        latex_lines.append(
            f"{latex_escape(CONDITION_LABELS[condition])} & "
            f"{100 * row['accuracy']:.2f} & {100 * row['macro_f1']:.2f} & {row['roc_auc']:.3f} \\\\" 
        )
    latex_lines.extend([r"\hline", r"\end{tabular}", r"\end{table}", ""])
    (args.output_dir / "main_results_table.tex").write_text("\n".join(latex_lines), encoding="utf-8")

    comparisons = pd.read_csv(args.analysis_dir / "paired_comparisons.csv").set_index("comparison")
    primary = comparisons.loc["original_minus_inlp"]
    result_text = (
        "The three-seed ensemble achieved an accuracy of "
        f"{100 * overall.loc['original', 'accuracy']:.2f}% and macro-F1 of "
        f"{100 * overall.loc['original', 'macro_f1']:.2f}% using the original representations. "
        "After iterative nullspace projection, accuracy fell to "
        f"{100 * overall.loc['inlp', 'accuracy']:.2f}% and macro-F1 to "
        f"{100 * overall.loc['inlp', 'macro_f1']:.2f}%. The paired accuracy reduction was "
        f"{100 * primary['accuracy_delta']:.2f} percentage points (trial-cluster bootstrap 95% CI "
        f"{100 * primary['accuracy_ci_low']:.2f}--{100 * primary['accuracy_ci_high']:.2f}; "
        f"Holm-adjusted trial-cluster permutation p={primary['trial_cluster_sign_flip_holm_p']:.4f}). "
        "By comparison, rank-matched random and shuffled-label projections achieved accuracies of "
        f"{100 * overall.loc['random_projection', 'accuracy']:.2f}% and "
        f"{100 * overall.loc['shuffled_label_projection', 'accuracy']:.2f}%, respectively."
    )
    (args.output_dir / "manuscript_results_paragraph.txt").write_text(result_text + "\n", encoding="utf-8")

    # Import plotting lazily so non-figure outputs remain available if a user has
    # a minimal analysis environment.
    os.environ.setdefault("MPLCONFIGDIR", str(args.output_dir / ".matplotlib"))
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "Arial", "font.size": 10})
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    colors = ["#1F4E79", "#C00000", "#7F8C8D", "#95A5A6", "#D4A017", "#5B8C5A"]
    values = [100 * overall.loc[condition, "accuracy"] for condition in CONDITIONS]
    labels = [CONDITION_LABELS[condition] for condition in CONDITIONS]
    axes[0].bar(np.arange(len(values)), values, color=colors, width=0.72)
    axes[0].set_xticks(np.arange(len(values)), labels, rotation=25, ha="right")
    axes[0].set_ylabel("Accuracy (%)")
    axes[0].set_ylim(0, 105)
    axes[0].set_title("A. Eligibility performance")
    for index, value in enumerate(values):
        axes[0].text(index, value + 1.5, f"{value:.1f}", ha="center", va="bottom", fontsize=9)
    axes[0].spines[["top", "right"]].set_visible(False)

    x = np.arange(len(delta_frame))
    estimates = 100 * delta_frame["accuracy_difference"].to_numpy()
    errors = np.vstack(
        [
            estimates - 100 * delta_frame["ci_low"].to_numpy(),
            100 * delta_frame["ci_high"].to_numpy() - estimates,
        ]
    )
    axes[1].errorbar(x, estimates, yerr=errors, fmt="o", color="#C00000", ecolor="#555555", capsize=4)
    axes[1].axhline(0, color="#777777", linewidth=1, linestyle="--")
    axes[1].set_xticks(x, delta_frame["age_group_label"], rotation=25, ha="right")
    axes[1].set_ylabel("Accuracy reduction after INLP\n(percentage points)")
    axes[1].set_title("B. Reduction by candidate age group")
    axes[1].spines[["top", "right"]].set_visible(False)

    fig.savefig(args.output_dir / "chia_inlp_results.png", dpi=300, bbox_inches="tight")
    fig.savefig(args.output_dir / "chia_inlp_results.pdf", bbox_inches="tight")
    plt.close(fig)

    manifest = {
        "test_examples": int(len(frame)),
        "test_trials": int(frame["trial_id"].nunique()),
        "original_correct_inlp_wrong": int(len(all_errors)),
        "error_sample_rows": int(len(error_sample)),
        "bootstrap_replicates_per_age_group": args.bootstrap_replicates,
        "seed": args.seed,
        "outputs": sorted(path.name for path in args.output_dir.iterdir() if path.is_file()),
    }
    (args.output_dir / "reporting_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, indent=2))
    print("\nAge-group differences:")
    print(delta_frame.to_string(index=False))


if __name__ == "__main__":
    main()
