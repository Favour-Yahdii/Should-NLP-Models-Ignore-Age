#!/usr/bin/env python3
"""Create the bounded human-validation sample for the conceptual taxonomy."""

from __future__ import annotations

import json
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
NORMALIZED_PATH = SCRIPT_DIR / "results" / "conceptual_taxonomy_normalized.json"
OUTPUT_PATH = SCRIPT_DIR / "work" / "conceptual_taxonomy_validation_sample.json"

ORIGINAL_PURPOSIVE_IDS = [
    "A352-0018", "A352-0282", "A352-0088", "A352-0054", "A352-0254",
    "A352-0070", "A352-0246", "A352-0351", "A352-0319", "A352-0135",
    "A352-0164", "A352-0024", "A352-0336", "A352-0125", "A352-0350",
    "A352-0347", "A352-0241", "A352-0006", "A352-0314", "A352-0074",
    "A352-0223", "A352-0315", "A352-0165", "A352-0352", "A352-0342",
    "A352-0197", "A352-0104", "A352-0156", "A352-0344", "A352-0228",
    "A352-0130", "A352-0275", "A352-0193", "A352-0081", "A352-0257",
    "A352-0306", "A352-0026", "A352-0110", "A352-0339", "A352-0287",
]

# The full union of the original 40 plus every targeted priority case contains
# 61 papers. This common-category paper is the only original-sample record
# removed to keep the requested validation workload at 60. Its source/year and
# measurement-audit category remain well represented elsewhere in the sample.
SUPERSEDED_ORIGINAL_ID = "A352-0246"

RARE_CATEGORIES = {
    "justified_sensitivity",
    "insufficiently_justified_sensitivity",
    "privacy_motivated_removal",
    "contestable_tradeoff",
}


def main() -> None:
    records = json.loads(NORMALIZED_PATH.read_text(encoding="utf-8"))
    by_id = {record["candidate_id"]: record for record in records}

    missing_original = sorted(set(ORIGINAL_PURPOSIVE_IDS) - set(by_id))
    if missing_original:
        raise SystemExit(f"Original sample IDs missing from normalized results: {missing_original}")

    original_foundation = set(ORIGINAL_PURPOSIVE_IDS) - {SUPERSEDED_ORIGINAL_ID}
    logical_consistency_ids = {
        record["candidate_id"]
        for record in records
        if any(
            not str(flag).startswith("evidence_quote_")
            for flag in record.get("automated_flags", [])
        )
    }
    low_confidence_ids = {
        record["candidate_id"]
        for record in records
        if record.get("model_confidence") == "low"
    }
    rare_category_ids = {
        record["candidate_id"]
        for record in records
        if record.get("provisional_conceptual_category") in RARE_CATEGORIES
    }

    selected_ids = (
        original_foundation
        | logical_consistency_ids
        | low_confidence_ids
        | rare_category_ids
    )

    if len(logical_consistency_ids) != 12:
        raise SystemExit(
            f"Expected 12 logical consistency cases; found {len(logical_consistency_ids)}."
        )
    if len(low_confidence_ids) != 2:
        raise SystemExit(f"Expected 2 low-confidence cases; found {len(low_confidence_ids)}.")
    if not 50 <= len(selected_ids) <= 60:
        raise SystemExit(f"Expected a 50-60 paper sample; found {len(selected_ids)}.")

    selection = []
    for record in records:
        candidate_id = record["candidate_id"]
        if candidate_id not in selected_ids:
            continue
        reasons = []
        if candidate_id in original_foundation:
            reasons.append("original purposive sample")
        logical_flags = [
            str(flag)
            for flag in record.get("automated_flags", [])
            if not str(flag).startswith("evidence_quote_")
        ]
        if logical_flags:
            reasons.append("conceptual consistency flag: " + "; ".join(logical_flags))
        if candidate_id in low_confidence_ids:
            reasons.append("low model confidence")
        if candidate_id in rare_category_ids:
            reasons.append(
                "rare conceptual category: "
                + str(record.get("provisional_conceptual_category"))
            )

        selection.append(
            {
                "candidate_id": candidate_id,
                "title": record.get("title", ""),
                "selection_reasons": reasons,
                "selection_reason_text": " | ".join(reasons),
                "model_category": record.get("provisional_conceptual_category", ""),
                "model_confidence": record.get("model_confidence", ""),
                "logical_consistency_flags": logical_flags,
            }
        )

    selection.sort(key=lambda item: item["candidate_id"])
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(selection, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "output": str(OUTPUT_PATH),
                "selected": len(selection),
                "original_purposive_retained": len(original_foundation),
                "logical_consistency_cases": len(logical_consistency_ids),
                "low_confidence_cases": len(low_confidence_ids),
                "rare_category_cases": len(rare_category_ids),
                "superseded_original_id": SUPERSEDED_ORIGINAL_ID,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
