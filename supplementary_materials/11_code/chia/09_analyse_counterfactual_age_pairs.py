#!/usr/bin/env python3
"""Evaluate naive and rule-aware counterfactual age-swap behaviour on CHIA.

The analysis pairs every two candidate ages attached to the same held-out age
rule.  A pair is label-preserving when both ages have the same gold eligibility
label and label-changing when the ages fall on opposite sides of the rule's
eligibility boundary.  This separates desirable invariance from desirable
sensitivity, which an unconditional counterfactual-invariance score conflates.
"""

from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PREDICTIONS = ROOT / "outputs/07_analysis/ensemble_test_predictions.csv"
DEFAULT_DATASET = ROOT / "outputs/03_eligibility_dataset/test.csv.gz"
DEFAULT_OUTPUT = ROOT / "outputs/10_counterfactual_analysis"

CONDITIONS = (
    "original",
    "inlp",
    "random_projection",
    "shuffled_label_projection",
    "no_age",
    "age_only",
)

CONDITION_LABELS = {
    "original": "Original",
    "inlp": "INLP",
    "random_projection": "Random",
    "shuffled_label_projection": "Shuffled-label",
    "no_age": "No age",
    "age_only": "Age only",
}

COMPARISONS = tuple(("original", condition) for condition in CONDITIONS if condition != "original")

METRICS = {
    "naive_invariance": (
        "prediction_same",
        "all_pairs",
        "Prediction unchanged across all age swaps, regardless of whether the gold label should change.",
    ),
    "naive_change_rate": (
        "prediction_changed",
        "all_pairs",
        "Prediction changed across the age swap; a naive invariance audit would flag every such pair.",
    ),
    "rule_aware_relation_fidelity": (
        "predicted_relation_matches_gold",
        "all_pairs",
        "The prediction changes if and only if the gold eligibility label changes.",
    ),
    "strict_pair_accuracy": (
        "both_endpoints_correct",
        "all_pairs",
        "Both endpoints of the counterfactual pair are classified correctly.",
    ),
    "appropriate_invariance": (
        "correctly_invariant",
        "gold_preserving",
        "Prediction remains unchanged among label-preserving age swaps.",
    ),
    "false_sensitivity": (
        "incorrectly_changed",
        "gold_preserving",
        "Prediction changes even though the gold eligibility label remains unchanged.",
    ),
    "directionally_correct_change": (
        "correctly_changed",
        "gold_changing",
        "Prediction changes in the correct direction among label-changing age swaps.",
    ),
    "false_invariance": (
        "incorrectly_invariant",
        "gold_changing",
        "Prediction remains unchanged even though the gold eligibility label changes.",
    ),
    "wrong_direction_change": (
        "changed_wrong_direction",
        "gold_changing",
        "Prediction changes on a label-changing swap but both endpoint labels are reversed.",
    ),
    "justified_fraction_of_naive_flags": (
        "correctly_changed",
        "prediction_changed",
        "Fraction of naive change flags that are correct, directionally appropriate responses to the rule.",
    ),
}


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions", type=Path, default=DEFAULT_PREDICTIONS)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--bootstrap-replicates", type=int, default=10000)
    parser.add_argument("--permutation-replicates", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=20261201)
    return parser.parse_args()


def holm_adjust(p_values: list[float]) -> list[float]:
    order = np.argsort(p_values)
    adjusted = np.empty(len(p_values), dtype=float)
    running = 0.0
    total = len(p_values)
    for rank, index in enumerate(order):
        value = min(1.0, (total - rank) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted.tolist()


def make_pairs(predictions: pd.DataFrame, dataset: pd.DataFrame) -> pd.DataFrame:
    metadata_columns = ["example_id", "criterion_type", "criterion_text"]
    if not set(metadata_columns).issubset(dataset.columns):
        raise ValueError(f"Dataset is missing required columns: {metadata_columns}")
    frame = predictions.merge(
        dataset[metadata_columns], on="example_id", how="left", validate="one_to_one"
    )
    if frame["criterion_text"].isna().any():
        raise ValueError("Some prediction rows could not be matched to the frozen test dataset.")
    if frame["example_id"].duplicated().any():
        raise ValueError("Duplicate example identifiers found.")

    expected_prediction_columns = {
        f"prediction_{condition}" for condition in CONDITIONS
    }
    missing = expected_prediction_columns - set(frame.columns)
    if missing:
        raise ValueError(f"Predictions file is missing columns: {sorted(missing)}")

    rows: list[dict[str, object]] = []
    for rule_id, group in frame.groupby("rule_id", sort=True):
        group = group.sort_values("candidate_age_years").reset_index(drop=True)
        if group["trial_id"].nunique() != 1:
            raise ValueError(f"Rule {rule_id} maps to multiple trials.")
        if group["candidate_age_years"].nunique() != len(group):
            raise ValueError(f"Rule {rule_id} contains duplicate candidate ages.")
        if len(group) != 19:
            raise ValueError(f"Rule {rule_id} has {len(group)} ages rather than the expected 19.")

        for index_a, index_b in itertools.combinations(range(len(group)), 2):
            first = group.iloc[index_a]
            second = group.iloc[index_b]
            label_a = int(first["label"])
            label_b = int(second["label"])
            row: dict[str, object] = {
                "pair_id": f"{rule_id}__A{int(first['candidate_age_years'])}_A{int(second['candidate_age_years'])}",
                "trial_id": str(first["trial_id"]),
                "rule_id": str(rule_id),
                "criterion_type": first["criterion_type"],
                "criterion_text": first["criterion_text"],
                "example_id_a": first["example_id"],
                "example_id_b": second["example_id"],
                "age_a": int(first["candidate_age_years"]),
                "age_b": int(second["candidate_age_years"]),
                "age_distance": int(second["candidate_age_years"] - first["candidate_age_years"]),
                "label_a": label_a,
                "label_b": label_b,
                "gold_changed": int(label_a != label_b),
                "gold_relation": "label_changing" if label_a != label_b else "label_preserving",
            }
            for condition in CONDITIONS:
                pred_a = int(first[f"prediction_{condition}"])
                pred_b = int(second[f"prediction_{condition}"])
                changed = int(pred_a != pred_b)
                both_correct = int(pred_a == label_a and pred_b == label_b)
                row[f"prediction_a_{condition}"] = pred_a
                row[f"prediction_b_{condition}"] = pred_b
                row[f"prediction_changed_{condition}"] = changed
                row[f"both_endpoints_correct_{condition}"] = both_correct
                row[f"predicted_relation_matches_gold_{condition}"] = int(changed == (label_a != label_b))
            rows.append(row)

    pairs = pd.DataFrame(rows)
    expected_pairs = frame["rule_id"].nunique() * 171
    if len(pairs) != expected_pairs:
        raise AssertionError(f"Expected {expected_pairs} pairs; constructed {len(pairs)}.")
    return pairs


def indicator_columns(pairs: pd.DataFrame, condition: str) -> dict[str, np.ndarray]:
    gold_changed = pairs["gold_changed"].to_numpy(dtype=bool)
    predicted_changed = pairs[f"prediction_changed_{condition}"].to_numpy(dtype=bool)
    both_correct = pairs[f"both_endpoints_correct_{condition}"].to_numpy(dtype=bool)
    relation_matches = pairs[f"predicted_relation_matches_gold_{condition}"].to_numpy(dtype=bool)
    all_pairs = np.ones(len(pairs), dtype=bool)
    return {
        "all_pairs": all_pairs,
        "gold_preserving": ~gold_changed,
        "gold_changing": gold_changed,
        "prediction_changed": predicted_changed,
        "prediction_same": ~predicted_changed,
        "predicted_relation_matches_gold": relation_matches,
        "both_endpoints_correct": both_correct,
        "correctly_invariant": (~gold_changed) & (~predicted_changed),
        "incorrectly_changed": (~gold_changed) & predicted_changed,
        "correctly_changed": gold_changed & predicted_changed & both_correct,
        "incorrectly_invariant": gold_changed & (~predicted_changed),
        "changed_wrong_direction": gold_changed & predicted_changed & (~both_correct),
    }


def cluster_counts(
    pairs: pd.DataFrame, numerator: np.ndarray, denominator: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    trials = pairs["trial_id"].astype(str).unique()
    trial_values = pairs["trial_id"].astype(str).to_numpy()
    numerators = np.array([numerator[trial_values == trial].sum() for trial in trials], dtype=float)
    denominators = np.array([denominator[trial_values == trial].sum() for trial in trials], dtype=float)
    return trials, numerators, denominators


def ratio(numerator: np.ndarray, denominator: np.ndarray) -> float:
    total_denominator = float(denominator.sum())
    if total_denominator == 0:
        return float("nan")
    return float(numerator.sum() / total_denominator)


def bootstrap_interval(
    numerator: np.ndarray,
    denominator: np.ndarray,
    replicates: int,
    seed: int,
) -> tuple[float, float]:
    if float(denominator.sum()) == 0:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    trial_count = len(numerator)
    estimates = np.empty(replicates, dtype=float)
    for replicate in range(replicates):
        sampled = rng.integers(0, trial_count, size=trial_count)
        estimates[replicate] = ratio(numerator[sampled], denominator[sampled])
    estimates = estimates[np.isfinite(estimates)]
    if len(estimates) == 0:
        return float("nan"), float("nan")
    return tuple(float(value) for value in np.quantile(estimates, [0.025, 0.975]))


def summarise_conditions(
    pairs: pd.DataFrame, replicates: int, seed: int
) -> tuple[pd.DataFrame, dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]]:
    rows = []
    cached_counts: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}
    for condition_index, condition in enumerate(CONDITIONS):
        indicators = indicator_columns(pairs, condition)
        for metric_index, (metric, (numerator_name, denominator_name, description)) in enumerate(METRICS.items()):
            _, numerator, denominator = cluster_counts(
                pairs, indicators[numerator_name], indicators[denominator_name]
            )
            cached_counts[(condition, metric)] = (numerator, denominator)
            estimate = ratio(numerator, denominator)
            low, high = bootstrap_interval(
                numerator,
                denominator,
                replicates,
                seed + condition_index * 100 + metric_index,
            )
            rows.append(
                {
                    "condition": condition,
                    "condition_label": CONDITION_LABELS[condition],
                    "metric": metric,
                    "estimate": estimate,
                    "ci_low": low,
                    "ci_high": high,
                    "numerator": int(numerator.sum()),
                    "denominator": int(denominator.sum()),
                    "description": description,
                }
            )
    return pd.DataFrame(rows), cached_counts


def paired_cluster_bootstrap(
    counts_a: tuple[np.ndarray, np.ndarray],
    counts_b: tuple[np.ndarray, np.ndarray],
    replicates: int,
    seed: int,
) -> tuple[float, float]:
    numerator_a, denominator_a = counts_a
    numerator_b, denominator_b = counts_b
    if len(numerator_a) != len(numerator_b):
        raise ValueError("Cluster counts have different numbers of trials.")
    if float(denominator_a.sum()) == 0 or float(denominator_b.sum()) == 0:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    trial_count = len(numerator_a)
    deltas = np.empty(replicates, dtype=float)
    for replicate in range(replicates):
        sampled = rng.integers(0, trial_count, size=trial_count)
        deltas[replicate] = ratio(numerator_a[sampled], denominator_a[sampled]) - ratio(
            numerator_b[sampled], denominator_b[sampled]
        )
    deltas = deltas[np.isfinite(deltas)]
    if len(deltas) == 0:
        return float("nan"), float("nan")
    return tuple(float(value) for value in np.quantile(deltas, [0.025, 0.975]))


def trial_sign_flip_p(
    counts_a: tuple[np.ndarray, np.ndarray],
    counts_b: tuple[np.ndarray, np.ndarray],
    replicates: int,
    seed: int,
) -> float:
    numerator_a, denominator_a = counts_a
    numerator_b, denominator_b = counts_b
    valid = (denominator_a > 0) & (denominator_b > 0)
    if not valid.any():
        return float("nan")
    trial_delta = numerator_a[valid] / denominator_a[valid] - numerator_b[valid] / denominator_b[valid]
    observed = abs(float(trial_delta.mean()))
    rng = np.random.default_rng(seed)
    exceed = 0
    for _ in range(replicates):
        signs = rng.choice([-1.0, 1.0], size=len(trial_delta))
        exceed += abs(float(np.mean(trial_delta * signs))) >= observed - 1e-15
    return float((exceed + 1) / (replicates + 1))


def compare_conditions(
    counts: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]],
    replicates: int,
    permutations: int,
    seed: int,
) -> pd.DataFrame:
    comparison_metrics = (
        "rule_aware_relation_fidelity",
        "strict_pair_accuracy",
        "appropriate_invariance",
        "directionally_correct_change",
    )
    rows = []
    for metric_index, metric in enumerate(comparison_metrics):
        raw_p = []
        metric_rows = []
        for comparison_index, (condition_a, condition_b) in enumerate(COMPARISONS):
            counts_a = counts[(condition_a, metric)]
            counts_b = counts[(condition_b, metric)]
            estimate_a = ratio(*counts_a)
            estimate_b = ratio(*counts_b)
            low, high = paired_cluster_bootstrap(
                counts_a,
                counts_b,
                replicates,
                seed + metric_index * 100 + comparison_index,
            )
            p_value = trial_sign_flip_p(
                counts_a,
                counts_b,
                permutations,
                seed + 1000 + metric_index * 100 + comparison_index,
            )
            raw_p.append(p_value)
            metric_rows.append(
                {
                    "metric": metric,
                    "condition_a": condition_a,
                    "condition_b": condition_b,
                    "estimate_a": estimate_a,
                    "estimate_b": estimate_b,
                    "delta_a_minus_b": estimate_a - estimate_b,
                    "delta_ci_low": low,
                    "delta_ci_high": high,
                    "trial_sign_flip_p": p_value,
                }
            )
        for row, adjusted in zip(metric_rows, holm_adjust(raw_p)):
            row["trial_sign_flip_holm_p"] = adjusted
            rows.append(row)
    return pd.DataFrame(rows)


def lookup(summary: pd.DataFrame, condition: str, metric: str) -> pd.Series:
    selected = summary[(summary["condition"] == condition) & (summary["metric"] == metric)]
    if len(selected) != 1:
        raise ValueError(f"Expected one row for {condition}/{metric}; found {len(selected)}.")
    return selected.iloc[0]


def pct(value: float) -> str:
    return f"{100 * value:.2f}"


def write_latex_table(summary: pd.DataFrame, output_path: Path) -> None:
    lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\scriptsize",
        r"\caption{Counterfactual age-swap behaviour on the held-out CHIA rules. Naive invariance is the percentage of all age swaps producing an unchanged prediction, without considering whether the correct eligibility label changes. Appropriate invariance is calculated only over label-preserving swaps; correct change is calculated only over label-changing swaps and requires the prediction to change in the correct direction. Pairwise correctness requires both counterfactual endpoints to receive the correct eligibility label.}",
        r"\label{tab:chia_counterfactual_results}",
        r"\begin{tabular}{lrrrr}",
        r"\hline",
        r"\textbf{Condition} & \textbf{Naive invariance (\%)} & \textbf{Appropriate invariance (\%)} & \textbf{Correct change (\%)} & \textbf{Pairwise correct (\%)} \\",
        r"\hline",
    ]
    for condition in CONDITIONS:
        naive = lookup(summary, condition, "naive_invariance")["estimate"]
        appropriate = lookup(summary, condition, "appropriate_invariance")["estimate"]
        correct_change = lookup(summary, condition, "directionally_correct_change")["estimate"]
        pairwise_correct = lookup(summary, condition, "strict_pair_accuracy")["estimate"]
        lines.append(
            f"{CONDITION_LABELS[condition]} & {pct(naive)} & {pct(appropriate)} & "
            f"{pct(correct_change)} & {pct(pairwise_correct)} \\\\"
        )
    lines.extend([r"\hline", r"\end{tabular}", r"\end{table*}"])
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_figure(summary: pd.DataFrame, output_dir: Path) -> None:
    labels = [CONDITION_LABELS[condition] for condition in CONDITIONS]
    x = np.arange(len(CONDITIONS))

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), constrained_layout=True)
    colors = ["#17324D", "#C64E35", "#5A7D9A", "#8E6C8A", "#D5A021", "#4F8A62"]

    naive = np.array([lookup(summary, condition, "naive_invariance")["estimate"] for condition in CONDITIONS])
    naive_low = np.array([lookup(summary, condition, "naive_invariance")["ci_low"] for condition in CONDITIONS])
    naive_high = np.array([lookup(summary, condition, "naive_invariance")["ci_high"] for condition in CONDITIONS])
    axes[0].bar(x, naive * 100, color=colors)
    axes[0].errorbar(
        x,
        naive * 100,
        yerr=np.vstack([(naive - naive_low) * 100, (naive_high - naive) * 100]),
        fmt="none",
        ecolor="black",
        capsize=3,
        linewidth=1,
    )
    axes[0].set_title("A. Naive counterfactual invariance")
    axes[0].set_ylabel("Age swaps with unchanged prediction (%)")
    axes[0].set_xticks(x, labels, rotation=28, ha="right")
    axes[0].set_ylim(0, 105)
    axes[0].grid(axis="y", alpha=0.25)

    appropriate = np.array([lookup(summary, condition, "appropriate_invariance")["estimate"] for condition in CONDITIONS])
    appropriate_low = np.array([lookup(summary, condition, "appropriate_invariance")["ci_low"] for condition in CONDITIONS])
    appropriate_high = np.array([lookup(summary, condition, "appropriate_invariance")["ci_high"] for condition in CONDITIONS])
    correct_change = np.array([lookup(summary, condition, "directionally_correct_change")["estimate"] for condition in CONDITIONS])
    correct_change_low = np.array([lookup(summary, condition, "directionally_correct_change")["ci_low"] for condition in CONDITIONS])
    correct_change_high = np.array([lookup(summary, condition, "directionally_correct_change")["ci_high"] for condition in CONDITIONS])
    width = 0.38
    axes[1].bar(x - width / 2, appropriate * 100, width, label="Appropriate invariance", color="#2F7D78")
    axes[1].bar(x + width / 2, correct_change * 100, width, label="Correct age sensitivity", color="#D17942")
    axes[1].errorbar(
        x - width / 2,
        appropriate * 100,
        yerr=np.vstack([(appropriate - appropriate_low) * 100, (appropriate_high - appropriate) * 100]),
        fmt="none",
        ecolor="black",
        capsize=3,
        linewidth=1,
    )
    axes[1].errorbar(
        x + width / 2,
        correct_change * 100,
        yerr=np.vstack([(correct_change - correct_change_low) * 100, (correct_change_high - correct_change) * 100]),
        fmt="none",
        ecolor="black",
        capsize=3,
        linewidth=1,
    )
    axes[1].set_title("B. Rule-aware counterfactual behaviour", pad=42)
    axes[1].set_ylabel("Pairs handled correctly (%)")
    axes[1].set_xticks(x, labels, rotation=28, ha="right")
    axes[1].set_ylim(0, 105)
    axes[1].grid(axis="y", alpha=0.25)
    axes[1].legend(
        frameon=False,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=2,
        borderaxespad=0,
    )

    fig.savefig(output_dir / "chia_counterfactual_results.png", dpi=300)
    fig.savefig(output_dir / "chia_counterfactual_results.pdf")
    plt.close(fig)


def comparison_lookup(comparisons: pd.DataFrame, condition_b: str, metric: str) -> pd.Series:
    selected = comparisons[
        (comparisons["condition_a"] == "original")
        & (comparisons["condition_b"] == condition_b)
        & (comparisons["metric"] == metric)
    ]
    if len(selected) != 1:
        raise ValueError(f"Expected one original/{condition_b}/{metric} comparison; found {len(selected)}.")
    return selected.iloc[0]


def write_manuscript_text(
    summary: pd.DataFrame,
    comparisons: pd.DataFrame,
    pairs: pd.DataFrame,
    output_dir: Path,
    bootstrap_replicates: int,
    permutation_replicates: int,
) -> None:
    original_naive = lookup(summary, "original", "naive_invariance")
    original_appropriate = lookup(summary, "original", "appropriate_invariance")
    original_change = lookup(summary, "original", "directionally_correct_change")
    original_pairwise = lookup(summary, "original", "strict_pair_accuracy")
    no_age_naive = lookup(summary, "no_age", "naive_invariance")
    no_age_change = lookup(summary, "no_age", "directionally_correct_change")
    inlp_pairwise = lookup(summary, "inlp", "strict_pair_accuracy")
    pairwise_comparison = comparison_lookup(comparisons, "inlp", "strict_pair_accuracy")

    methods = (
        "We conducted a rule-aware counterfactual age-swap analysis using the frozen held-out CHIA "
        f"test set. For each of the {pairs['rule_id'].nunique()} age rules, all pairwise combinations "
        "of the 19 candidate ages were constructed while holding the criterion text and criterion type "
        f"constant, producing {len(pairs):,} within-rule pairs: "
        f"{int((pairs['gold_changed'] == 0).sum()):,} label-preserving and "
        f"{int((pairs['gold_changed'] == 1).sum()):,} label-changing. Pairs were classified as label-preserving "
        "when both ages had the same gold eligibility label and label-changing when the ages fell on "
        "opposite sides of the rule boundary. We measured unconditional (naive) counterfactual invariance, "
        "appropriate invariance on label-preserving pairs, directionally correct sensitivity on label-changing "
        "pairs, change/no-change relation fidelity, and strict pairwise correctness, which required both "
        "endpoints to receive the correct eligibility label. Confidence intervals were obtained using "
        f"{bootstrap_replicates:,} source-trial-cluster bootstrap replicates. Original-versus-control "
        f"comparisons used {permutation_replicates:,} trial-level paired sign-flip replicates, with Holm "
        "adjustment across the five prespecified comparisons within each metric.\n"
    )
    results = (
        f"The original representation was invariant on {pct(original_naive['estimate'])}% of all age swaps. "
        f"When evaluated against the rule-defined counterfactual label, it remained appropriately invariant "
        f"on {pct(original_appropriate['estimate'])}% of label-preserving swaps and changed in the correct "
        f"direction on {pct(original_change['estimate'])}% of label-changing swaps. Both endpoints were "
        f"correct for {pct(original_pairwise['estimate'])}% of pairs (trial-cluster 95% CI: "
        f"{pct(original_pairwise['ci_low'])}--{pct(original_pairwise['ci_high'])}%). By contrast, the no-age condition achieved "
        f"{pct(no_age_naive['estimate'])}% naive invariance but only {pct(no_age_change['estimate'])}% "
        "directionally correct change on label-changing swaps. Thus, unconditional invariance can reward a "
        "model for ignoring age even when the stated eligibility rule requires the output to change. "
        f"Following INLP, pairwise correctness was {pct(inlp_pairwise['estimate'])}%, a reduction of "
        f"{pct(pairwise_comparison['delta_a_minus_b'])} percentage points relative to the original "
        f"representation (trial-cluster bootstrap 95% CI: {pct(pairwise_comparison['delta_ci_low'])}--"
        f"{pct(pairwise_comparison['delta_ci_high'])}; Holm-adjusted trial-level sign-flip "
        f"p={pairwise_comparison['trial_sign_flip_holm_p']:.4f}). This is consistent with the loss of "
        "age-boundary information observed in the primary experiment.\n"
    )
    (output_dir / "manuscript_methods_paragraph.txt").write_text(methods, encoding="utf-8")
    (output_dir / "manuscript_results_paragraph.txt").write_text(results, encoding="utf-8")


def main() -> None:
    args = arguments()
    predictions = pd.read_csv(args.predictions)
    dataset = pd.read_csv(args.dataset)
    pairs = make_pairs(predictions, dataset)

    if predictions["rule_id"].nunique() != 60 or predictions["trial_id"].nunique() != 56:
        raise ValueError(
            "Expected the frozen test set to contain 60 rules from 56 trials; "
            f"found {predictions['rule_id'].nunique()} rules and {predictions['trial_id'].nunique()} trials."
        )

    summary, counts = summarise_conditions(pairs, args.bootstrap_replicates, args.seed)
    comparisons = compare_conditions(
        counts,
        args.bootstrap_replicates,
        args.permutation_replicates,
        args.seed + 5000,
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pairs.to_csv(args.output_dir / "counterfactual_pairs.csv.gz", index=False, compression="gzip")
    summary.to_csv(args.output_dir / "counterfactual_metrics.csv", index=False)
    comparisons.to_csv(args.output_dir / "counterfactual_comparisons.csv", index=False)
    write_latex_table(summary, args.output_dir / "counterfactual_results_table.tex")
    write_figure(summary, args.output_dir)
    write_manuscript_text(
        summary,
        comparisons,
        pairs,
        args.output_dir,
        args.bootstrap_replicates,
        args.permutation_replicates,
    )

    manifest = {
        "predictions": str(args.predictions.resolve()),
        "dataset": str(args.dataset.resolve()),
        "test_examples": int(len(predictions)),
        "test_rules": int(predictions["rule_id"].nunique()),
        "test_trials": int(predictions["trial_id"].nunique()),
        "candidate_ages_per_rule": 19,
        "counterfactual_pairs": int(len(pairs)),
        "label_preserving_pairs": int((pairs["gold_changed"] == 0).sum()),
        "label_changing_pairs": int((pairs["gold_changed"] == 1).sum()),
        "bootstrap_replicates": args.bootstrap_replicates,
        "permutation_replicates": args.permutation_replicates,
        "random_seed": args.seed,
        "conditions": list(CONDITIONS),
        "metric_definitions": {metric: definition[2] for metric, definition in METRICS.items()},
    }
    (args.output_dir / "counterfactual_analysis_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    display_metrics = summary[
        summary["metric"].isin(
            [
                "naive_invariance",
                "appropriate_invariance",
                "directionally_correct_change",
                "strict_pair_accuracy",
            ]
        )
    ].copy()
    display_metrics["estimate_percent"] = 100 * display_metrics["estimate"]
    print(
        display_metrics.pivot(
            index="condition_label", columns="metric", values="estimate_percent"
        ).round(2).to_string()
    )
    print(f"\nOutputs: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
