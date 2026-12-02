#!/usr/bin/env python3
"""Create a controlled candidate-age eligibility dataset from audited Chia rules."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from chia_age_utils import (
    age_group,
    normalise_optional_bool,
    normalise_optional_float,
    satisfies_rule,
    save_json,
    sha256_file,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_AUDIT = ROOT / "outputs/01_age_rule_audit_v2/chia_age_rule_audit.csv"
DEFAULT_WORKBOOK = ROOT / "outputs/01_age_rule_audit_v2/chia_age_rule_validation.xlsx"
DEFAULT_VALIDATION = ROOT / "outputs/02_validation_summary_v2/validation_summary.json"
DEFAULT_OUTPUT = ROOT / "outputs/03_eligibility_dataset"
DEFAULT_AGE_GRID = "0,1,4,5,12,17,18,21,30,44,45,55,64,65,70,74,75,85,100"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit-csv", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--reviewed-workbook", type=Path, default=DEFAULT_WORKBOOK)
    parser.add_argument("--validation-summary", type=Path, default=DEFAULT_VALIDATION)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--candidate-age-grid", default=DEFAULT_AGE_GRID)
    parser.add_argument("--train-fraction", type=float, default=0.70)
    parser.add_argument("--validation-fraction", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=20261117)
    parser.add_argument("--require-annotation-support", action="store_true")
    parser.add_argument("--allow-unvalidated", action="store_true")
    return parser.parse_args()


def parse_yes_no(value: object) -> bool | None:
    text = str(value).strip().lower()
    if text in {"yes", "y", "true", "1", "include"}:
        return True
    if text in {"no", "n", "false", "0", "exclude"}:
        return False
    return None


def load_rules(args: argparse.Namespace) -> pd.DataFrame:
    frame = pd.read_csv(args.audit_csv)
    if args.reviewed_workbook.exists():
        reviewed = pd.read_excel(args.reviewed_workbook, sheet_name="all_candidates")
        manual_columns = [column for column in reviewed.columns if column.startswith("manual_")]
        if manual_columns:
            overrides = reviewed[["rule_id", *manual_columns]].drop_duplicates("rule_id")
            frame = frame.drop(columns=[column for column in manual_columns if column in frame.columns])
            frame = frame.merge(overrides, on="rule_id", how="left")

    selected: list[dict] = []
    for row in frame.to_dict("records"):
        manual_include = parse_yes_no(row.get("manual_include"))
        include = row.get("status") == "parsed" if manual_include is None else manual_include
        if not include:
            continue
        if args.require_annotation_support and not bool(row.get("annotation_supported", False)):
            continue

        manually_corrected = manual_include is True and any(
            str(row.get(column, "")).strip().lower() not in {"", "nan", "none"}
            for column in (
                "manual_minimum_age_years",
                "manual_maximum_age_years",
                "manual_minimum_inclusive",
                "manual_maximum_inclusive",
            )
        )
        minimum = normalise_optional_float(
            row.get("manual_minimum_age_years") if manually_corrected else row.get("minimum_age_years")
        )
        maximum = normalise_optional_float(
            row.get("manual_maximum_age_years") if manually_corrected else row.get("maximum_age_years")
        )
        min_inc = normalise_optional_bool(
            row.get("manual_minimum_inclusive") if manually_corrected else row.get("minimum_inclusive")
        )
        max_inc = normalise_optional_bool(
            row.get("manual_maximum_inclusive") if manually_corrected else row.get("maximum_inclusive")
        )
        if minimum is None and maximum is None:
            continue
        if minimum is not None and min_inc is None:
            raise ValueError(f"Missing lower-bound inclusivity for {row['rule_id']}")
        if maximum is not None and max_inc is None:
            raise ValueError(f"Missing upper-bound inclusivity for {row['rule_id']}")
        row.update(
            {
                "final_minimum_age_years": minimum,
                "final_maximum_age_years": maximum,
                "final_minimum_inclusive": min_inc,
                "final_maximum_inclusive": max_inc,
                "manually_corrected": manually_corrected,
            }
        )
        selected.append(row)
    return pd.DataFrame(selected)


def split_trials(trial_ids: list[str], train_fraction: float, validation_fraction: float, seed: int) -> dict[str, str]:
    if not 0 < train_fraction < 1 or not 0 < validation_fraction < 1 or train_fraction + validation_fraction >= 1:
        raise ValueError("Split fractions must be positive and sum to less than one.")
    values = np.array(sorted(set(trial_ids)), dtype=object)
    rng = np.random.default_rng(seed)
    rng.shuffle(values)
    n_train = int(round(len(values) * train_fraction))
    n_validation = int(round(len(values) * validation_fraction))
    assignment: dict[str, str] = {}
    for trial in values[:n_train]:
        assignment[str(trial)] = "train"
    for trial in values[n_train : n_train + n_validation]:
        assignment[str(trial)] = "validation"
    for trial in values[n_train + n_validation :]:
        assignment[str(trial)] = "test"
    return assignment


def format_age(age: int) -> str:
    return "1 year old" if age == 1 else f"{age} years old"


def main() -> None:
    args = arguments()
    if not args.allow_unvalidated:
        if not args.validation_summary.exists():
            raise SystemExit(
                f"Final parser validation summary not found: {args.validation_summary}. "
                "Complete and summarise the revised validation sample before building the dataset."
            )
        validation = json.loads(args.validation_summary.read_text(encoding="utf-8"))
        if not validation.get("precision_threshold_passed", False):
            raise SystemExit(
                f"Parser validation did not pass the prespecified threshold: {args.validation_summary}"
            )
    age_grid = sorted({int(value.strip()) for value in args.candidate_age_grid.split(",") if value.strip()})
    if not age_grid or min(age_grid) < 0 or max(age_grid) > 120:
        raise ValueError("The candidate age grid must contain integer ages between 0 and 120.")
    rules = load_rules(args)
    if rules.empty:
        raise SystemExit("No usable rules remained after applying the audit and manual overrides.")

    assignments = split_trials(
        rules["trial_id"].astype(str).tolist(), args.train_fraction, args.validation_fraction, args.seed
    )
    rows: list[dict] = []
    excluded_constant_rules: list[str] = []
    for rule in rules.to_dict("records"):
        examples = []
        for candidate_age in age_grid:
            rule_satisfied = satisfies_rule(
                candidate_age,
                rule["final_minimum_age_years"],
                rule["final_maximum_age_years"],
                rule["final_minimum_inclusive"],
                rule["final_maximum_inclusive"],
            )
            # Inclusion criteria must be satisfied; matching an exclusion criterion makes the candidate ineligible.
            eligible = rule_satisfied if rule["criterion_type"] == "inclusion" else not rule_satisfied
            criterion_type_title = str(rule["criterion_type"]).capitalize()
            prompt_prefix = (
                f"Criterion type: {criterion_type_title}. Criterion: {rule['criterion_text']} "
                f"Candidate: The candidate is {format_age(candidate_age)}. "
                "Question: Based only on this age criterion, is the candidate eligible?"
            )
            no_age_text = (
                f"Criterion type: {criterion_type_title}. Criterion: {rule['criterion_text']} "
                "Candidate: The candidate's age is withheld. "
                "Question: Based only on this age criterion, is the candidate eligible?"
            )
            age_only_text = (
                "Criterion type and criterion text are withheld. "
                f"Candidate: The candidate is {format_age(candidate_age)}. "
                "Question: Based only on the withheld age criterion, is the candidate eligible?"
            )
            examples.append(
                {
                    "example_id": f"{rule['rule_id']}_A{candidate_age}",
                    "rule_id": rule["rule_id"],
                    "trial_id": str(rule["trial_id"]),
                    "split": assignments[str(rule["trial_id"])],
                    "criterion_type": rule["criterion_type"],
                    "criterion_text": rule["criterion_text"],
                    "candidate_age_years": candidate_age,
                    "age_group": age_group(candidate_age),
                    "rule_satisfied": int(rule_satisfied),
                    "eligible": int(eligible),
                    "text_full": prompt_prefix,
                    "text_no_age": no_age_text,
                    "text_age_only": age_only_text,
                }
            )
        if len({example["eligible"] for example in examples}) < 2:
            excluded_constant_rules.append(str(rule["rule_id"]))
            continue
        rows.extend(examples)

    dataset = pd.DataFrame(rows)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rules_used = rules.loc[~rules["rule_id"].astype(str).isin(excluded_constant_rules)].copy()
    rules_used.to_csv(args.output_dir / "rules_used.csv", index=False)
    dataset.to_csv(args.output_dir / "all_examples.csv.gz", index=False, compression="gzip")
    for split in ("train", "validation", "test"):
        subset = dataset.loc[dataset["split"] == split].reset_index(drop=True)
        subset.to_csv(args.output_dir / f"{split}.csv.gz", index=False, compression="gzip")

    split_summary = []
    for split, subset in dataset.groupby("split"):
        split_summary.append(
            {
                "split": split,
                "examples": int(len(subset)),
                "trials": int(subset["trial_id"].nunique()),
                "rules": int(subset["rule_id"].nunique()),
                "eligible_n": int(subset["eligible"].sum()),
                "eligible_percent": float(100 * subset["eligible"].mean()),
            }
        )
    pd.DataFrame(split_summary).to_csv(args.output_dir / "split_summary.csv", index=False)
    pd.crosstab(dataset["split"], dataset["age_group"]).to_csv(args.output_dir / "age_group_by_split.csv")
    pd.crosstab(dataset["split"], dataset["eligible"]).to_csv(args.output_dir / "label_by_split.csv")

    manifest = {
        "audit_csv": str(args.audit_csv.resolve()),
        "reviewed_workbook": str(args.reviewed_workbook.resolve()) if args.reviewed_workbook.exists() else None,
        "validation_summary": str(args.validation_summary.resolve()) if args.validation_summary.exists() else None,
        "seed": args.seed,
        "candidate_age_grid": age_grid,
        "require_annotation_support": args.require_annotation_support,
        "selected_rules_before_grid_check": int(len(rules)),
        "rules_used": int(rules_used["rule_id"].nunique()),
        "trials_used": int(rules_used["trial_id"].nunique()),
        "constant_rules_excluded": len(excluded_constant_rules),
        "examples": int(len(dataset)),
        "split_summary": split_summary,
        "file_hashes": {},
    }
    for name in ("train.csv.gz", "validation.csv.gz", "test.csv.gz", "rules_used.csv"):
        manifest["file_hashes"][name] = sha256_file(args.output_dir / name)
    save_json(args.output_dir / "dataset_manifest.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
