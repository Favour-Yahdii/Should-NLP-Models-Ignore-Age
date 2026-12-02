#!/usr/bin/env python3
"""Audit Chia for explicit, machine-interpretable participant-age rules."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from chia_age_utils import (
    entity_overlaps,
    iter_text_lines_with_offsets,
    linked_age_value_texts,
    parse_brat_annotations,
    parse_explicit_year_rule,
    save_json,
)


DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data/chia_hf_repo/extracted/with_scope"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "outputs/01_age_rule_audit_v2"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--validation-sample-size", type=int, default=50)
    parser.add_argument("--seed", type=int, default=20261117)
    return parser.parse_args()


def main() -> None:
    args = arguments()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    txt_files = sorted(args.data_dir.glob("NCT*_*.txt"))
    if not txt_files:
        raise SystemExit(f"No Chia .txt files were found in {args.data_dir}")

    rows: list[dict] = []
    for txt_path in txt_files:
        ann_path = txt_path.with_suffix(".ann")
        if not ann_path.exists():
            raise FileNotFoundError(f"Missing paired annotation file: {ann_path}")
        text = txt_path.read_text(encoding="utf-8", errors="replace")
        entities, relations = parse_brat_annotations(ann_path)
        stem = txt_path.stem
        trial_id = stem.split("_", 1)[0]
        criterion_type = "inclusion" if stem.endswith("_inc") else "exclusion"

        for line_number, start, end, line_text in iter_text_lines_with_offsets(text):
            if not line_text.strip():
                continue
            line_entities = [entity for entity in entities.values() if entity_overlaps(entity, start, end)]
            linked_values = linked_age_value_texts(entities, relations, start, end)
            parsed = parse_explicit_year_rule(line_text, linked_values)
            if parsed.status == "not_age_rule":
                continue
            rows.append(
                {
                    "rule_id": f"{stem}_L{line_number}",
                    "trial_id": trial_id,
                    "source_file": txt_path.name,
                    "criterion_type": criterion_type,
                    "line_number": line_number,
                    "criterion_text": line_text.strip(),
                    "linked_age_value_text": " | ".join(linked_values),
                    "annotation_supported": bool(linked_values),
                    "line_entity_types": " | ".join(sorted({entity.entity_type for entity in line_entities})),
                    **parsed.as_dict(),
                    "manual_include": "",
                    "manual_minimum_age_years": "",
                    "manual_maximum_age_years": "",
                    "manual_minimum_inclusive": "",
                    "manual_maximum_inclusive": "",
                    "manual_notes": "",
                }
            )

    frame = pd.DataFrame(rows).sort_values(["trial_id", "criterion_type", "line_number"])
    csv_path = args.output_dir / "chia_age_rule_audit.csv"
    frame.to_csv(csv_path, index=False)

    parsed = frame.loc[frame["status"] == "parsed"].copy()
    if len(parsed) > args.validation_sample_size:
        # Sample across parser methods so rare rule forms are not missed.
        sampled_parts = []
        methods = parsed["parse_method"].dropna().unique().tolist()
        per_method = max(1, args.validation_sample_size // max(1, len(methods)))
        for index, method in enumerate(sorted(methods)):
            group = parsed.loc[parsed["parse_method"] == method]
            sampled_parts.append(group.sample(min(per_method, len(group)), random_state=args.seed + index))
        validation = pd.concat(sampled_parts).drop_duplicates("rule_id")
        remaining = parsed.loc[~parsed["rule_id"].isin(validation["rule_id"])]
        if len(validation) < args.validation_sample_size and not remaining.empty:
            extra = remaining.sample(
                min(args.validation_sample_size - len(validation), len(remaining)), random_state=args.seed
            )
            validation = pd.concat([validation, extra])
        validation = validation.sample(frac=1, random_state=args.seed).head(args.validation_sample_size)
    else:
        validation = parsed.copy()

    validation = validation.copy()
    validation.insert(len(validation.columns), "human_parser_correct", "")
    validation.insert(len(validation.columns), "human_error_type", "")

    workbook_path = args.output_dir / "chia_age_rule_validation.xlsx"
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        validation.to_excel(writer, sheet_name="validation_sample", index=False)
        frame.to_excel(writer, sheet_name="all_candidates", index=False)
        pd.DataFrame(
            [
                ("human_parser_correct", "Enter yes if the extracted bounds and inclusivity are completely correct; otherwise no."),
                ("human_error_type", "If incorrect: false_age, wrong_bound, wrong_operator, multiple_rules, or other."),
                ("manual_include", "Optional override in all_candidates: yes to include a corrected rule; no to exclude it."),
                ("manual_minimum_age_years", "Corrected lower bound in years; leave blank if none."),
                ("manual_maximum_age_years", "Corrected upper bound in years; leave blank if none."),
                ("manual_minimum_inclusive", "yes for >=, no for >; blank if there is no lower bound."),
                ("manual_maximum_inclusive", "yes for <=, no for <; blank if there is no upper bound."),
            ],
            columns=["column", "instruction"],
        ).to_excel(writer, sheet_name="codebook", index=False)

        for sheet_name in ("validation_sample", "all_candidates", "codebook"):
            worksheet = writer.book[sheet_name]
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column in worksheet.columns:
                letter = column[0].column_letter
                width = min(80, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
                worksheet.column_dimensions[letter].width = width

    summary = {
        "source_text_files": len(txt_files),
        "candidate_age_lines": int(len(frame)),
        "status_counts": {str(k): int(v) for k, v in frame["status"].value_counts().items()},
        "parse_method_counts": {str(k): int(v) for k, v in frame["parse_method"].value_counts().items()},
        "parsed_unique_trials": int(parsed["trial_id"].nunique()),
        "validation_sample_size": int(len(validation)),
        "audit_csv": str(csv_path.resolve()),
        "validation_workbook": str(workbook_path.resolve()),
    }
    save_json(args.output_dir / "audit_summary.json", summary)
    print(pd.Series(summary).to_string())


if __name__ == "__main__":
    main()
