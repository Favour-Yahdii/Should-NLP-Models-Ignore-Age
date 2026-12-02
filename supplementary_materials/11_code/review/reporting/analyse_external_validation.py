#!/usr/bin/env python3
"""Combine the six blinded external-validation workbooks.

The script is deliberately read-only with respect to the returned workbooks.
It creates an auditable JSON summary, a Markdown report, a manuscript draft,
and a list of records requiring adjudication.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[2]
WORKBOOK_DIR = ROOT / "outputs/annotator_validation_workbooks_2026-11-23"
OUTPUT_DIR = WORKBOOK_DIR / "synthesis"
BASE_MANIFEST = WORKBOOK_DIR / "internal/assignment_manifest.json"
SUPPLEMENT_MANIFEST = WORKBOOK_DIR / "internal/annotator_6_assignment_manifest.json"

FULL_TEXT_FIELDS = {
    "wider_eligible": "Human: wider eligible?",
    "age_mentioned": "Human: age mentioned?",
    "age_tested": "Human: age tested?",
    "race_ethnicity_mentioned": "Human: race/ethnicity mentioned?",
    "race_ethnicity_tested": "Human: race/ethnicity tested?",
    "gender_sex_mentioned": "Human: gender/sex mentioned?",
    "gender_sex_tested": "Human: gender/sex tested?",
}
MODEL_FIELDS = [field for field in FULL_TEXT_FIELDS if field != "wider_eligible"]
VALID_DECISIONS = {"yes", "no", "unclear"}
VALID_EXCLUSION_DECISIONS = {"include", "exclude", "unclear"}


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def read_sheet(path: Path, sheet_name: str) -> list[dict]:
    workbook = load_workbook(path, read_only=True, data_only=False)
    sheet = workbook[sheet_name]
    rows = sheet.iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(rows)]
    output = []
    for row in rows:
        record = {header: value for header, value in zip(headers, row)}
        if clean(record.get("Item ID")):
            output.append(record)
    workbook.close()
    return output


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    if not pairs:
        return None
    categories = sorted({value for pair in pairs for value in pair})
    observed = sum(left == right for left, right in pairs) / len(pairs)
    left_counts = Counter(left for left, _ in pairs)
    right_counts = Counter(right for _, right in pairs)
    expected = sum(
        (left_counts[category] / len(pairs))
        * (right_counts[category] / len(pairs))
        for category in categories
    )
    if math.isclose(expected, 1.0):
        return None
    return (observed - expected) / (1 - expected)


def agreement_summary(pairs: list[tuple[str, str]]) -> dict:
    valid = [(left, right) for left, right in pairs if left and right]
    agreed = sum(left == right for left, right in valid)
    return {
        "n": len(valid),
        "agreed": agreed,
        "raw_agreement": agreed / len(valid) if valid else None,
        "cohen_kappa": cohen_kappa(valid),
        "discordant": [
            {"left": left, "right": right}
            for left, right in valid
            if left != right
        ],
    }


def wilson(successes: int, total: int, z: float = 1.959963984540054) -> list[float] | None:
    if total == 0:
        return None
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = (proportion + z * z / (2 * total)) / denominator
    half_width = (
        z
        * math.sqrt(
            proportion * (1 - proportion) / total
            + z * z / (4 * total * total)
        )
        / denominator
    )
    return [centre - half_width, centre + half_width]


def unanimous(values: list[str]) -> str:
    nonblank = [value for value in values if value]
    if not nonblank:
        return "missing"
    return nonblank[0] if len(set(nonblank)) == 1 else "disagreement"


def load_manifests() -> tuple[dict, dict]:
    base = json.loads(BASE_MANIFEST.read_text(encoding="utf-8"))
    supplement = json.loads(SUPPLEMENT_MANIFEST.read_text(encoding="utf-8"))
    return base, supplement


def main() -> None:
    workbook_paths = sorted(WORKBOOK_DIR.glob("Annotator_*_validation_workbook_completed.*"))
    if len(workbook_paths) != 6:
        raise ValueError(f"Expected six returned workbooks; found {len(workbook_paths)}")

    full_text_annotations: list[dict] = []
    exclusion_annotations: list[dict] = []
    completion_issues: list[dict] = []

    for workbook_path in workbook_paths:
        annotator_match = re.search(r"Annotator_(\d+)", workbook_path.name)
        annotator = f"Annotator_{annotator_match.group(1)}"
        full_text_rows = read_sheet(workbook_path, "Full-text validation")
        exclusion_rows = read_sheet(workbook_path, "Exclusion audit")

        for row in full_text_rows:
            record = {
                "annotator": annotator,
                "item_id": str(row["Item ID"]).strip(),
                "title": str(row.get("Title") or "").strip(),
                "evidence_spans": str(row.get("Evidence span(s)") or "").strip(),
                "evidence_locations": str(row.get("Evidence location(s)") or "").strip(),
                "confidence": clean(row.get("Confidence")),
                "notes": str(row.get("Notes") or "").strip(),
            }
            for field, header in FULL_TEXT_FIELDS.items():
                record[field] = clean(row.get(header))
                if record[field] not in VALID_DECISIONS:
                    completion_issues.append(
                        {
                            "annotator": annotator,
                            "sheet": "Full-text validation",
                            "item_id": record["item_id"],
                            "field": field,
                            "value": record[field],
                        }
                    )
            if record["confidence"] not in {"high", "medium", "low"}:
                completion_issues.append(
                    {
                        "annotator": annotator,
                        "sheet": "Full-text validation",
                        "item_id": record["item_id"],
                        "field": "confidence",
                        "value": record["confidence"],
                    }
                )
            full_text_annotations.append(record)

        for row in exclusion_rows:
            record = {
                "annotator": annotator,
                "item_id": str(row["Item ID"]).strip(),
                "title": str(row.get("Title") or "").strip(),
                "decision": clean(row.get("Human decision")),
                "principal_reason": clean(row.get("Principal reason")),
                "confidence": clean(row.get("Confidence")),
                "full_text_needed": clean(row.get("Full text needed?")),
                "notes": str(row.get("Notes") or "").strip(),
            }
            if record["decision"] not in VALID_EXCLUSION_DECISIONS:
                completion_issues.append(
                    {
                        "annotator": annotator,
                        "sheet": "Exclusion audit",
                        "item_id": record["item_id"],
                        "field": "decision",
                        "value": record["decision"],
                    }
                )
            if record["confidence"] not in {"high", "medium", "low"}:
                completion_issues.append(
                    {
                        "annotator": annotator,
                        "sheet": "Exclusion audit",
                        "item_id": record["item_id"],
                        "field": "confidence",
                        "value": record["confidence"],
                    }
                )
            if record["full_text_needed"] not in {"yes", "no"}:
                completion_issues.append(
                    {
                        "annotator": annotator,
                        "sheet": "Exclusion audit",
                        "item_id": record["item_id"],
                        "field": "full_text_needed",
                        "value": record["full_text_needed"],
                    }
                )
            exclusion_annotations.append(record)

    base_manifest, supplement_manifest = load_manifests()
    full_text_manifest = {row["item_id"]: row for row in base_manifest["full_text"]}
    exclusion_manifest = {row["item_id"]: row for row in base_manifest["exclusions"]}

    full_by_item: dict[str, list[dict]] = defaultdict(list)
    exclusion_by_item: dict[str, list[dict]] = defaultdict(list)
    for record in full_text_annotations:
        full_by_item[record["item_id"]].append(record)
    for record in exclusion_annotations:
        exclusion_by_item[record["item_id"]].append(record)

    expected_full_assignments = 36 + supplement_manifest["design"]["full_text_assignments"]
    expected_exclusion_assignments = 220 + supplement_manifest["design"]["exclusion_assignments"]
    if len(full_text_annotations) != expected_full_assignments:
        completion_issues.append(
            {"field": "full_text_assignment_count", "expected": expected_full_assignments, "found": len(full_text_annotations)}
        )
    if len(exclusion_annotations) != expected_exclusion_assignments:
        completion_issues.append(
            {"field": "exclusion_assignment_count", "expected": expected_exclusion_assignments, "found": len(exclusion_annotations)}
        )

    full_overlap = {item_id: rows for item_id, rows in full_by_item.items() if len(rows) == 2}
    exclusion_overlap = {item_id: rows for item_id, rows in exclusion_by_item.items() if len(rows) == 2}

    full_agreement = {}
    for field in FULL_TEXT_FIELDS:
        pairs = [(rows[0][field], rows[1][field]) for rows in full_overlap.values()]
        full_agreement[field] = agreement_summary(pairs)
    exact_record_pairs = [
        (
            "|".join(rows[0][field] for field in FULL_TEXT_FIELDS),
            "|".join(rows[1][field] for field in FULL_TEXT_FIELDS),
        )
        for rows in full_overlap.values()
    ]
    full_agreement["all_seven_judgements_exact"] = agreement_summary(exact_record_pairs)

    exclusion_decision_pairs = [
        (rows[0]["decision"], rows[1]["decision"])
        for rows in exclusion_overlap.values()
    ]
    exclusion_fulltext_pairs = [
        (rows[0]["full_text_needed"], rows[1]["full_text_needed"])
        for rows in exclusion_overlap.values()
    ]
    exclusion_agreement = {
        "decision": agreement_summary(exclusion_decision_pairs),
        "full_text_needed": agreement_summary(exclusion_fulltext_pairs),
    }

    full_item_summaries = []
    full_adjudication = []
    for item_id in sorted(full_by_item):
        rows = full_by_item[item_id]
        manifest = full_text_manifest[item_id]
        consensus = {
            field: unanimous([row[field] for row in rows])
            for field in FULL_TEXT_FIELDS
        }
        model_codes = {
            field: ("yes" if value else "no")
            for field, value in manifest["model_codes"].items()
        }
        model_agreement = {
            field: (
                consensus[field] == model_codes[field]
                if consensus[field] not in {"disagreement", "missing"}
                else None
            )
            for field in MODEL_FIELDS
        }
        summary = {
            "item_id": item_id,
            "title": manifest["title"],
            "stratum": manifest["stratum"],
            "annotators": [row["annotator"] for row in rows],
            "consensus": consensus,
            "model_codes": model_codes,
            "model_agreement": model_agreement,
            "annotations": rows,
        }
        full_item_summaries.append(summary)
        reasons = []
        if any(value == "disagreement" for value in consensus.values()):
            reasons.append("human-human disagreement")
        if consensus["wider_eligible"] in {"no", "unclear"}:
            reasons.append(f"eligibility={consensus['wider_eligible']}")
        if any(value is False for value in model_agreement.values()):
            reasons.append("human-model code disagreement")
        if reasons:
            full_adjudication.append({**summary, "adjudication_reasons": reasons})

    exclusion_item_summaries = []
    exclusion_followup = []
    for item_id in sorted(exclusion_by_item):
        rows = exclusion_by_item[item_id]
        manifest = exclusion_manifest[item_id]
        decision = unanimous([row["decision"] for row in rows])
        full_text_needed = unanimous([row["full_text_needed"] for row in rows])
        summary = {
            "item_id": item_id,
            "title": manifest["title"],
            "source": manifest["source"],
            "abstract": manifest.get("abstract", ""),
            "annotators": [row["annotator"] for row in rows],
            "decision": decision,
            "full_text_needed": full_text_needed,
            "annotations": rows,
        }
        exclusion_item_summaries.append(summary)
        reasons = []
        if decision == "disagreement":
            reasons.append("human-human decision disagreement")
        elif decision in {"include", "unclear"}:
            reasons.append(f"screening decision={decision}")
        if full_text_needed in {"yes", "disagreement"}:
            reasons.append(f"full_text_needed={full_text_needed}")
        if reasons:
            exclusion_followup.append({**summary, "adjudication_reasons": reasons})

    model_comparison = {}
    for field in MODEL_FIELDS:
        comparable = [
            row for row in full_item_summaries
            if row["model_agreement"][field] is not None
        ]
        agreed = sum(row["model_agreement"][field] for row in comparable)
        model_comparison[field] = {
            "n": len(comparable),
            "agreed": agreed,
            "agreement": agreed / len(comparable) if comparable else None,
        }

    exclusion_counts = Counter(row["decision"] for row in exclusion_item_summaries)
    confirmed_exclusions = exclusion_counts["exclude"]
    confirmed_exclusion_ci = wilson(confirmed_exclusions, len(exclusion_item_summaries))

    summary = {
        "workbooks": [path.name for path in workbook_paths],
        "completion_issues": completion_issues,
        "design": {
            "annotators": 6,
            "full_text_unique": len(full_by_item),
            "full_text_assignments": len(full_text_annotations),
            "full_text_double_coded": len(full_overlap),
            "exclusions_unique": len(exclusion_by_item),
            "exclusion_assignments": len(exclusion_annotations),
            "exclusions_double_coded": len(exclusion_overlap),
        },
        "full_text_human_agreement": full_agreement,
        "full_text_model_comparison_before_adjudication": model_comparison,
        "full_text_items_requiring_adjudication": len(full_adjudication),
        "exclusion_human_agreement": exclusion_agreement,
        "exclusion_unique_decision_counts_before_adjudication": dict(exclusion_counts),
        "confirmed_exclusion_rate_before_adjudication": (
            confirmed_exclusions / len(exclusion_item_summaries)
        ),
        "confirmed_exclusion_rate_wilson_95_ci": confirmed_exclusion_ci,
        "exclusion_items_requiring_followup": len(exclusion_followup),
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "external_validation_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "full_text_annotations_long.json").write_text(
        json.dumps(full_text_annotations, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "exclusion_annotations_long.json").write_text(
        json.dumps(exclusion_annotations, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "full_text_item_summary.json").write_text(
        json.dumps(full_item_summaries, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "exclusion_item_summary.json").write_text(
        json.dumps(exclusion_item_summaries, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "adjudication_required.json").write_text(
        json.dumps(
            {
                "full_text": full_adjudication,
                "exclusion_audit": exclusion_followup,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    percent = lambda value: "n/a" if value is None else f"{100 * value:.1f}%"
    kappa = lambda value: "not estimable" if value is None else f"{value:.3f}"
    report = [
        "# External validation synthesis (before adjudication)",
        "",
        f"Six annotators returned {len(full_text_annotations)} full-text assignments covering "
        f"{len(full_by_item)} unique papers and {len(exclusion_annotations)} title/abstract "
        f"assignments covering {len(exclusion_by_item)} unique model-excluded records.",
        "",
        f"Completion issues: {len(completion_issues)}.",
        "",
        "## Human-human agreement",
        "",
        "### Full-text validation (19 double-coded papers)",
        "",
        "| Judgement | n | Raw agreement | Cohen's kappa |",
        "|---|---:|---:|---:|",
    ]
    labels = {
        "wider_eligible": "Wider-corpus eligibility",
        "age_mentioned": "Age mentioned",
        "age_tested": "Age tested",
        "race_ethnicity_mentioned": "Race/ethnicity mentioned",
        "race_ethnicity_tested": "Race/ethnicity tested",
        "gender_sex_mentioned": "Gender/sex mentioned",
        "gender_sex_tested": "Gender/sex tested",
        "all_seven_judgements_exact": "All seven judgements exact",
    }
    for field, stats in full_agreement.items():
        report.append(
            f"| {labels[field]} | {stats['n']} | {percent(stats['raw_agreement'])} | "
            f"{kappa(stats['cohen_kappa'])} |"
        )
    report.extend(
        [
            "",
            "### Title/abstract exclusion audit (64 double-coded records)",
            "",
            "| Judgement | n | Raw agreement | Cohen's kappa |",
            "|---|---:|---:|---:|",
        ]
    )
    for field, stats in exclusion_agreement.items():
        report.append(
            f"| {field.replace('_', ' ').title()} | {stats['n']} | "
            f"{percent(stats['raw_agreement'])} | {kappa(stats['cohen_kappa'])} |"
        )
    report.extend(
        [
            "",
            "## Items requiring adjudication",
            "",
            f"- Full-text papers: {len(full_adjudication)}",
            f"- Title/abstract exclusions: {len(exclusion_followup)}",
            "",
            "Final validation statistics and manuscript wording must be produced after these "
            "records are resolved. The pre-adjudication figures must not be reported as final.",
            "",
        ]
    )
    (OUTPUT_DIR / "external_validation_report.md").write_text(
        "\n".join(report), encoding="utf-8"
    )

    print(json.dumps(summary, indent=2))
    print(f"\nOutputs: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
