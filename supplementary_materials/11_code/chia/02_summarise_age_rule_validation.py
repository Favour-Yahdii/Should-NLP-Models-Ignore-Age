#!/usr/bin/env python3
"""Summarise the manual validation sample from the Chia age-rule audit."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pandas as pd

from chia_age_utils import save_json


DEFAULT_WORKBOOK = Path(__file__).resolve().parents[1] / "outputs/01_age_rule_audit_v2/chia_age_rule_validation.xlsx"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "outputs/02_validation_summary_v2"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--minimum-acceptable-precision", type=float, default=0.90)
    parser.add_argument("--allow-incomplete", action="store_true")
    return parser.parse_args()


def yes_no(value: object) -> bool | None:
    text = str(value).strip().lower()
    if text in {"yes", "y", "true", "1", "correct"}:
        return True
    if text in {"no", "n", "false", "0", "incorrect"}:
        return False
    return None


def wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if total == 0:
        return math.nan, math.nan
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denominator
    return centre - half, centre + half


def main() -> None:
    args = arguments()
    frame = pd.read_excel(args.workbook, sheet_name="validation_sample")
    decisions = frame["human_parser_correct"].map(yes_no)
    missing = int(decisions.isna().sum())
    if missing and not args.allow_incomplete:
        raise SystemExit(
            f"{missing} validation decisions are blank. Complete human_parser_correct in "
            f"{args.workbook} or use --allow-incomplete for a provisional summary."
        )
    reviewed = decisions.dropna()
    correct = int(reviewed.sum())
    total = int(len(reviewed))
    precision = correct / total if total else math.nan
    lower, upper = wilson_interval(correct, total)
    error_counts = (
        frame.loc[decisions == False, "human_error_type"]  # noqa: E712
        .fillna("unspecified")
        .replace("", "unspecified")
        .value_counts()
        .to_dict()
    )
    passed = bool(total > 0 and precision >= args.minimum_acceptable_precision)
    summary = {
        "workbook": str(args.workbook.resolve()),
        "sample_rows": int(len(frame)),
        "reviewed_rows": total,
        "missing_rows": missing,
        "correct_rows": correct,
        "estimated_parser_precision": precision,
        "wilson_95_ci_lower": lower,
        "wilson_95_ci_upper": upper,
        "minimum_acceptable_precision": args.minimum_acceptable_precision,
        "precision_threshold_passed": passed,
        "error_type_counts": {str(k): int(v) for k, v in error_counts.items()},
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    save_json(args.output_dir / "validation_summary.json", summary)
    pd.DataFrame([summary]).to_csv(args.output_dir / "validation_summary.csv", index=False)
    print(pd.Series(summary).to_string())
    if not passed and not args.allow_incomplete:
        raise SystemExit("The parser did not meet the prespecified precision threshold; revise it before dataset generation.")


if __name__ == "__main__":
    main()
