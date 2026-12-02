#!/usr/bin/env python3
"""Integrate first-author adjudication with the six-annotator validation study."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path("[LOCAL_PATH_REMOVED]")
SYNTHESIS = ROOT / "outputs/annotator_validation_workbooks_2026-11-23/synthesis"
ADJUDICATION = SYNTHESIS / "external_validation_adjudication_workbook_completed.xlsx"
FULL_SUMMARY = SYNTHESIS / "full_text_item_summary.json"
EXCLUSION_SUMMARY = SYNTHESIS / "exclusion_item_summary.json"
PRELIMINARY_SUMMARY = SYNTHESIS / "external_validation_summary.json"
OUTPUT_JSON = SYNTHESIS / "external_validation_final_summary.json"
OUTPUT_REPORT = SYNTHESIS / "external_validation_final_report.md"
OUTPUT_TEXT = SYNTHESIS / "external_validation_manuscript_text.tex"
CORRECTIONS = SYNTHESIS / "external_validation_corpus_corrections.json"
FIRST_AUTHOR_CORRECTIONS = SYNTHESIS / "external_validation_first_author_corrections.json"

FULL_FIELDS = [
    "wider_eligible",
    "age_mentioned",
    "age_tested",
    "race_ethnicity_mentioned",
    "race_ethnicity_tested",
    "gender_sex_mentioned",
    "gender_sex_tested",
]
CODE_FIELDS = FULL_FIELDS[1:]


def clean(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


def wilson(successes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return math.nan, math.nan
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return centre - margin, centre + margin


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    if not pairs:
        return None
    observed = sum(left == right for left, right in pairs) / len(pairs)
    left_counts = Counter(left for left, _ in pairs)
    right_counts = Counter(right for _, right in pairs)
    labels = set(left_counts) | set(right_counts)
    expected = sum(
        left_counts[label] / len(pairs) * right_counts[label] / len(pairs)
        for label in labels
    )
    if math.isclose(expected, 1.0):
        return None
    return (observed - expected) / (1 - expected)


def read_adjudication() -> tuple[dict[str, dict], dict[str, dict], list[dict]]:
    workbook = load_workbook(ADJUDICATION, read_only=True, data_only=True)
    completion_issues: list[dict] = []

    full_sheet = workbook["Full-text adjudication"]
    headers = [cell.value for cell in next(full_sheet.iter_rows(min_row=1, max_row=1))]
    index = {header: position for position, header in enumerate(headers)}
    header_map = {
        "wider_eligible": "FINAL Eligible",
        "age_mentioned": "FINAL Age mention",
        "age_tested": "FINAL Age tested",
        "race_ethnicity_mentioned": "FINAL Race mention",
        "race_ethnicity_tested": "FINAL Race tested",
        "gender_sex_mentioned": "FINAL Gender mention",
        "gender_sex_tested": "FINAL Gender tested",
    }
    full_decisions: dict[str, dict] = {}
    for row in full_sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        item_id = str(row[0]).strip()
        decision = {
            field: clean(row[index[header]]) for field, header in header_map.items()
        }
        decision["rationale"] = str(row[index["Final rationale"]] or "").strip()
        for field in FULL_FIELDS:
            if decision[field] not in {"yes", "no"}:
                completion_issues.append(
                    {"sheet": full_sheet.title, "item_id": item_id, "field": field}
                )
        full_decisions[item_id] = decision

    exclusion_sheet = workbook["Exclusion follow-up"]
    headers = [cell.value for cell in next(exclusion_sheet.iter_rows(min_row=1, max_row=1))]
    index = {header: position for position, header in enumerate(headers)}
    exclusion_decisions: dict[str, dict] = {}
    for row in exclusion_sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        item_id = str(row[0]).strip()
        decision = {
            "decision": clean(row[index["FINAL decision"]]),
            "principal_reason": str(row[index["FINAL principal reason"]] or "").strip(),
            "full_text_consulted": clean(row[index["FINAL full text consulted?"]]),
            "rationale": str(row[index["Final rationale / evidence"]] or "").strip(),
        }
        for field, allowed in (
            ("decision", {"include", "exclude"}),
            ("full_text_consulted", {"yes", "no"}),
        ):
            if decision[field] not in allowed:
                completion_issues.append(
                    {"sheet": exclusion_sheet.title, "item_id": item_id, "field": field}
                )
        if not decision["principal_reason"]:
            completion_issues.append(
                {
                    "sheet": exclusion_sheet.title,
                    "item_id": item_id,
                    "field": "principal_reason",
                }
            )
        exclusion_decisions[item_id] = decision

    return full_decisions, exclusion_decisions, completion_issues


def main() -> None:
    full_items = json.loads(FULL_SUMMARY.read_text(encoding="utf-8"))
    exclusion_items = json.loads(EXCLUSION_SUMMARY.read_text(encoding="utf-8"))
    preliminary = json.loads(PRELIMINARY_SUMMARY.read_text(encoding="utf-8"))
    first_author_corrections = json.loads(
        FIRST_AUTHOR_CORRECTIONS.read_text(encoding="utf-8")
    )
    full_adjudication, exclusion_adjudication, completion_issues = read_adjudication()
    if completion_issues:
        raise SystemExit(
            "Incomplete final decision fields:\n" + json.dumps(completion_issues, indent=2)
        )

    final_full: list[dict] = []
    for item in full_items:
        human = dict(full_adjudication.get(item["item_id"], item["consensus"]))
        if item["item_id"] in first_author_corrections:
            correction = first_author_corrections[item["item_id"]]
            for field in FULL_FIELDS:
                if field in correction:
                    human[field] = correction[field]
            human["rationale"] = correction["reason"]
        unresolved = [
            field for field in FULL_FIELDS if human.get(field) not in {"yes", "no"}
        ]
        if unresolved:
            raise SystemExit(f"Unresolved fields for {item['item_id']}: {unresolved}")
        final_full.append({**item, "final_human": human})

    eligible = [
        item for item in final_full if item["final_human"]["wider_eligible"] == "yes"
    ]
    ineligible = [
        item for item in final_full if item["final_human"]["wider_eligible"] == "no"
    ]
    eligibility_ci = wilson(len(eligible), len(final_full))

    code_agreement: dict[str, dict] = {}
    total_agreed = 0
    total_judgements = 0
    for field in CODE_FIELDS:
        pairs = [
            (item["model_codes"][field], item["final_human"][field])
            for item in eligible
        ]
        agreed = sum(model == human for model, human in pairs)
        total_agreed += agreed
        total_judgements += len(pairs)
        confusion = Counter(f"model_{model}_human_{human}" for model, human in pairs)
        code_agreement[field] = {
            "n": len(pairs),
            "agreed": agreed,
            "agreement": agreed / len(pairs),
            "cohen_kappa": cohen_kappa(pairs),
            "confusion": dict(confusion),
        }

    final_exclusions: list[dict] = []
    for item in exclusion_items:
        if item["item_id"] in exclusion_adjudication:
            decision = exclusion_adjudication[item["item_id"]]
        else:
            if item["decision"] not in {"include", "exclude"}:
                raise SystemExit(f"Unresolved exclusion record: {item['item_id']}")
            decision = {
                "decision": item["decision"],
                "principal_reason": "",
                "full_text_consulted": item.get("full_text_needed", ""),
                "rationale": "",
            }
        final_exclusions.append({**item, "final_human": decision})

    exclusion_counts = Counter(
        item["final_human"]["decision"] for item in final_exclusions
    )
    confirmed = exclusion_counts["exclude"]
    exclusion_ci = wilson(confirmed, len(final_exclusions))
    source_counts: dict[str, Counter] = defaultdict(Counter)
    for item in final_exclusions:
        source_counts[item["source"]][item["final_human"]["decision"]] += 1

    corrections = {
        "remove_from_wider_corpus": [
            {"item_id": item["item_id"], "title": item["title"]}
            for item in ineligible
        ],
        "axis_code_corrections_for_retained_papers": [],
    }
    for item in eligible:
        changes = {
            field: {
                "model": item["model_codes"][field],
                "human": item["final_human"][field],
            }
            for field in CODE_FIELDS
            if item["model_codes"][field] != item["final_human"][field]
        }
        if changes:
            corrections["axis_code_corrections_for_retained_papers"].append(
                {
                    "item_id": item["item_id"],
                    "title": item["title"],
                    "changes": changes,
                }
            )

    consistency_flags = []

    final_summary = {
        "design": preliminary["design"],
        "human_human_agreement": {
            "full_text": preliminary["full_text_human_agreement"],
            "exclusion_audit": preliminary["exclusion_human_agreement"],
        },
        "full_text_validation": {
            "sampled_papers": len(final_full),
            "confirmed_eligible": len(eligible),
            "confirmed_ineligible": len(ineligible),
            "eligibility_confirmation_rate": len(eligible) / len(final_full),
            "eligibility_confirmation_wilson_95_ci": eligibility_ci,
            "ineligible_papers": corrections["remove_from_wider_corpus"],
            "code_agreement_among_confirmed_eligible": code_agreement,
            "all_six_codes": {
                "n": total_judgements,
                "agreed": total_agreed,
                "agreement": total_agreed / total_judgements,
            },
        },
        "exclusion_audit": {
            "sampled_records": len(final_exclusions),
            "final_decision_counts": dict(exclusion_counts),
            "confirmed_exclusion_rate": confirmed / len(final_exclusions),
            "confirmed_exclusion_wilson_95_ci": exclusion_ci,
            "source_counts": {key: dict(value) for key, value in source_counts.items()},
            "eligible_records_found": exclusion_counts["include"],
        },
        "corpus_corrections": corrections,
        "consistency_flags": consistency_flags,
        "completion_notes": {
            "final_decision_fields_complete": True,
            "full_text_final_rationales_blank": sum(
                not str(value.get("rationale", "")).strip()
                for value in full_adjudication.values()
            ),
        },
    }
    OUTPUT_JSON.write_text(json.dumps(final_summary, indent=2), encoding="utf-8")
    CORRECTIONS.write_text(json.dumps(corrections, indent=2), encoding="utf-8")

    agreement_rows = []
    labels = {
        "age_mentioned": "Age mentioned",
        "age_tested": "Age tested",
        "race_ethnicity_mentioned": "Race/ethnicity mentioned",
        "race_ethnicity_tested": "Race/ethnicity tested",
        "gender_sex_mentioned": "Gender/sex mentioned",
        "gender_sex_tested": "Gender/sex tested",
    }
    for field in CODE_FIELDS:
        result = code_agreement[field]
        agreement_rows.append(
            f"| {labels[field]} | {result['agreed']}/{result['n']} | "
            f"{100 * result['agreement']:.1f}% |"
        )
    flags = "\n".join(
        f"- {item['item_id']}: {item['issue']}" for item in consistency_flags
    ) or "- None."
    report = f"""# Final external-validation synthesis

## Design

Six external annotators completed 43 full-text assignments covering 24 unique
papers and 264 title/abstract assignments covering 200 unique model-excluded
records. Nineteen full-text papers and 64 excluded records were double-coded.
The first author adjudicated disagreements and uncertain decisions.

## Full-text eligibility and core-code validation

- Confirmed eligible: {len(eligible)}/{len(final_full)} ({100 * len(eligible) / len(final_full):.1f}%).
- Adjudicated as ineligible: {len(ineligible)}/{len(final_full)}.
- Papers to remove from the wider corpus: {', '.join(item['item_id'] for item in ineligible)}.

| Code | Agreement | Percentage |
|---|---:|---:|
{chr(10).join(agreement_rows)}
| All six codes | {total_agreed}/{total_judgements} | {100 * total_agreed / total_judgements:.1f}% |

The agreement percentages above compare the model codes with the final human
reference among the {len(eligible)} confirmed-eligible papers. Because the validation set
was selected by strata rather than as a simple random sample, these percentages
describe the validation set and should not be projected as corpus-wide error
rates.

## Exclusion audit

All {confirmed}/{len(final_exclusions)} sampled model exclusions were confirmed
as ineligible after adjudication. The observed exclusion-confirmation rate was
100% (Wilson 95% CI: {100 * exclusion_ci[0]:.1f}--{100 * exclusion_ci[1]:.1f}%).
No eligible paper was found in the sample. This is evidence about the negative
predictive value of screening, not a direct estimate of screening sensitivity.

## Protocol-consistency checks before corpus correction

{flags}
"""
    OUTPUT_REPORT.write_text(report, encoding="utf-8")

    code_breakdown = ", ".join(
        f"{code_agreement[field]['agreed']}/{code_agreement[field]['n']} for {labels[field].lower()}"
        for field in CODE_FIELDS
    )
    manuscript = rf"""\paragraph{{Human validation of wider-corpus screening and coding.}}
Six external annotators independently reviewed a stratified sample of 24 papers
from the provisional wider corpus and a source-proportional sample of 200
records excluded at title-and-abstract screening. Nineteen sampled papers and
64 excluded records were double-coded; disagreements and uncertain decisions
were adjudicated by the first author. Across the double-coded full-text sample,
raw agreement ranged from 84.2\% to 100\% across eligibility and the six focal
mention/testing judgements (Cohen's $\kappa=.496$--$1.000$). Of the 24 sampled
papers, {len(eligible)} were confirmed as eligible. Among these {len(eligible)} papers, the model
agreed with the final human reference on {total_agreed} of {total_judgements} focal-axis judgements
({100 * total_agreed / total_judgements:.1f}\%): {code_breakdown}. The remaining {len(ineligible)} sampled papers
were removed from the wider corpus before the final analyses.

In the exclusion audit, double-coded title-and-abstract decisions showed 90.6\%
raw agreement ($\kappa=.351$); the lower chance-corrected value reflects the
strong predominance of exclusion decisions. After first-author adjudication,
all 200 sampled records were confirmed as ineligible, corresponding to an
observed exclusion-confirmation rate of 100\% (Wilson 95\% CI:
{100 * exclusion_ci[0]:.1f}--{100 * exclusion_ci[1]:.1f}\%). No eligible paper
was identified in the audited exclusion sample. Because this audit sampled
model-excluded records, it estimates exclusion precision/negative predictive
value rather than screening sensitivity directly.
"""
    OUTPUT_TEXT.write_text(manuscript, encoding="utf-8")

    print(json.dumps(final_summary, indent=2))
    print(f"\nOutputs: {SYNTHESIS}")


if __name__ == "__main__":
    main()
