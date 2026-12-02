#!/usr/bin/env python3
"""Join conceptual-taxonomy model outputs to the frozen corpus and flag review needs."""

from __future__ import annotations

import csv
import collections
import difflib
import json
import re
import unicodedata
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = PIPELINE_DIR / "work/conceptual_taxonomy_manifest.json"
RAW_PATH = PIPELINE_DIR / "results/conceptual_taxonomy_raw.json"
OUTPUT_JSON = PIPELINE_DIR / "results/conceptual_taxonomy_normalized.json"
OUTPUT_CSV = PIPELINE_DIR / "results/conceptual_taxonomy_normalized.csv"
REPORT_PATH = PIPELINE_DIR / "results/conceptual_taxonomy_normalization_report.json"
EXPECTED_COUNT = 311

MODEL_FIELDS = [
    "context_type",
    "age_representation_form",
    "conceptual_case_type",
    "paper_position_on_age",
    "correct_output_relationship",
    "justification_basis",
    "age_relevance",
    "primary_risk_if_preserved",
    "primary_risk_if_removed",
    "provisional_conceptual_category",
    "practical_recommendation",
]

MEASUREMENT_CASES = {
    "bias_or_disparity_audit",
    "stereotype_or_representation_analysis",
    "attribute_inference_or_probing",
    "discrimination_detection",
}
HEADLINE_CATEGORIES = {
    "justified_sensitivity",
    "conditionally_justified_sensitivity",
    "insufficiently_justified_sensitivity",
    "justified_invariance",
    "potentially_overbroad_invariance",
    "privacy_motivated_removal",
    "contestable_tradeoff",
}
EVIDENCE_REQUIRED_FIELDS = {
    "conceptual_case_type",
    "paper_position_on_age",
    "correct_output_relationship",
    "provisional_conceptual_category",
    "practical_recommendation",
}


def normalise_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("‐", "-").replace("‑", "-").replace("–", "-").replace("—", "-")
    value = value.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    value = value.replace("\ufffe", "").replace("\uffff", "")
    return re.sub(r"\s+", " ", value).strip().casefold()


def tokenise(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalise_text(value), flags=re.UNICODE)


def best_token_match_ratio(quote_tokens: list[str], document_tokens: list[str]) -> float:
    """Return a bounded near-verbatim token match without external packages."""
    if not quote_tokens:
        return 0.0
    quote_string = " ".join(quote_tokens)
    if quote_string in " ".join(document_tokens):
        return 1.0

    positions: dict[str, list[int]] = collections.defaultdict(list)
    for index, token in enumerate(document_tokens):
        positions[token].append(index)
    anchors = [
        (len(positions[token]), quote_index, token)
        for quote_index, token in enumerate(quote_tokens)
        if token in positions
    ]
    if not anchors:
        return 0.0
    _, anchor_quote_index, anchor = min(anchors)
    best = 0.0
    for anchor_document_index in positions[anchor][:200]:
        base = anchor_document_index - anchor_quote_index
        for shift in range(-5, 6):
            start = max(0, base + shift)
            for length_delta in range(-5, 6):
                length = max(1, len(quote_tokens) + length_delta)
                window = document_tokens[start : start + length]
                ratio = difflib.SequenceMatcher(
                    None, quote_tokens, window, autojunk=False
                ).ratio()
                best = max(best, ratio)
        if best >= 0.98:
            break
    return best


def evidence_text(evidence: list[dict]) -> str:
    blocks = []
    for item in evidence:
        supports = ", ".join(item.get("supports") or [])
        blocks.append(
            f"[{supports}] \"{item.get('quote', '')}\" "
            f"({item.get('location', '')}) — {item.get('interpretation', '')}"
        )
    return "\n".join(blocks)


def add_consistency_flags(result: dict, flags: list[str]) -> None:
    case = result.get("conceptual_case_type")
    position = result.get("paper_position_on_age")
    relationship = result.get("correct_output_relationship")
    category = result.get("provisional_conceptual_category")

    if case in MEASUREMENT_CASES and category != "measurement_audit_or_detection_use":
        flags.append("measurement_case_with_nonmeasurement_category")
    if category == "measurement_audit_or_detection_use" and relationship not in {
        "not_applicable_measurement_or_audit", "age_is_target_or_evaluation_reference"
    }:
        flags.append("measurement_category_with_substantive_output_relationship")
    if case == "removal_or_invariance_intervention" and position not in {
        "remove_or_suppress", "conditionally_use_when_relevant"
    }:
        flags.append("removal_intervention_without_removal_position")
    if category == "justified_sensitivity" and relationship not in {
        "may_legitimately_vary", "must_vary_explicit_rule",
        "subjective_or_population_conditioned",
    }:
        flags.append("justified_sensitivity_without_age_dependent_output")
    if category == "justified_invariance" and relationship != "should_be_age_invariant":
        flags.append("justified_invariance_without_invariant_output")
    if category == "potentially_overbroad_invariance" and position not in {
        "remove_or_suppress", "conditionally_use_when_relevant"
    }:
        flags.append("overbroad_invariance_without_removal_position")


def main() -> None:
    if not MANIFEST_PATH.is_file():
        raise SystemExit("Run 01_stage_corpus.py first.")
    if not RAW_PATH.is_file():
        raise SystemExit("Collect the completed batch before normalising results.")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    if len(manifest) != EXPECTED_COUNT:
        raise SystemExit(f"Manifest has {len(manifest)} records; expected {EXPECTED_COUNT}.")

    raw_by_id = {item.get("doc_id"): item for item in raw}
    duplicates = len(raw_by_id) != len(raw)
    normalized: list[dict] = []
    missing_results: list[str] = []
    flag_counts: dict[str, int] = {}

    for metadata in manifest:
        candidate_id = metadata["candidate_id"]
        result = raw_by_id.get(candidate_id)
        if result is None:
            missing_results.append(candidate_id)
            continue

        flags = list(result.get("_validation_warnings") or [])
        markdown = Path(metadata["markdown_path"]).read_text(
            encoding="utf-8", errors="replace"
        )
        normalized_markdown = normalise_text(markdown)
        document_tokens = tokenise(markdown)
        evidence = result.get("evidence") if isinstance(result.get("evidence"), list) else []
        enriched_evidence: list[dict] = []
        supported_fields: set[str] = set()
        exact_quotes = 0
        located_quotes = 0
        for index, item in enumerate(evidence, start=1):
            supported_fields.update(item.get("supports") or [])
            quote_raw = str(item.get("quote", ""))
            quote = normalise_text(quote_raw)
            if quote and quote in normalized_markdown:
                status = "found_verbatim_normalized"
                score = 1.0
                exact_quotes += 1
                located_quotes += 1
            else:
                quote_tokens = tokenise(quote_raw)
                score = best_token_match_ratio(quote_tokens, document_tokens)
                if score == 1.0:
                    status = "found_token_normalized"
                    exact_quotes += 1
                    located_quotes += 1
                elif score >= 0.90:
                    status = "near_verbatim_match"
                    located_quotes += 1
                else:
                    status = "not_found"
                    flags.append(f"evidence_quote_{index}_not_found")
            enriched_evidence.append(
                {
                    **item,
                    "_automated_quote_status": status,
                    "_automated_match_score": round(score, 3),
                }
            )

        missing_evidence = sorted(EVIDENCE_REQUIRED_FIELDS - supported_fields)
        if missing_evidence:
            flags.append("missing_evidence_for:" + ",".join(missing_evidence))

        add_consistency_flags(result, flags)
        flags = list(dict.fromkeys(str(flag) for flag in flags if str(flag).strip()))
        for flag in flags:
            flag_counts[flag] = flag_counts.get(flag, 0) + 1

        confidence = result.get("confidence")
        category = result.get("provisional_conceptual_category")
        critical_flags = [
            flag for flag in flags if not flag.startswith("evidence_quote_")
        ]
        if critical_flags or confidence == "low" or category in HEADLINE_CATEGORIES:
            priority = "full_text_priority"
        elif located_quotes != len(evidence) or confidence == "medium":
            priority = "standard_review"
        else:
            priority = "rapid_verification"

        normalized.append(
            {
                **metadata,
                **{field: result.get(field, "") for field in MODEL_FIELDS},
                "model_evidence": enriched_evidence,
                "model_evidence_text": evidence_text(enriched_evidence),
                "model_evidence_locations": "; ".join(
                    dict.fromkeys(
                        str(item.get("location", "")).strip()
                        for item in evidence
                        if str(item.get("location", "")).strip()
                    )
                ),
                "model_confidence": confidence,
                "model_confidence_rationale": result.get("confidence_rationale", ""),
                "model_uncertainty_notes": result.get("uncertainty_notes", ""),
                "automated_evidence_status": (
                    "all_quotes_found"
                    if evidence and exact_quotes == len(evidence)
                    else "all_quotes_located_with_near_matches"
                    if evidence and located_quotes == len(evidence)
                    else "some_quotes_not_found"
                    if evidence
                    else "no_evidence"
                ),
                "automated_flags": flags,
                "automated_flags_text": "; ".join(flags) if flags else "none",
                "review_priority": priority,
            }
        )

    if missing_results:
        raise SystemExit(
            f"Missing {len(missing_results)} model results: {missing_results[:20]}"
        )
    if duplicates:
        raise SystemExit("Duplicate doc_id values were found in the raw results.")
    if len(normalized) != EXPECTED_COUNT:
        raise SystemExit(f"Normalised {len(normalized)} records; expected {EXPECTED_COUNT}.")

    OUTPUT_JSON.write_text(
        json.dumps(normalized, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    csv_fields = [
        "candidate_id", "title", "year", "source", "existing_primary_role",
        "existing_secondary_roles", *MODEL_FIELDS, "model_evidence_text",
        "model_evidence_locations", "model_confidence",
        "model_confidence_rationale", "model_uncertainty_notes",
        "automated_evidence_status", "automated_flags_text", "review_priority",
        "markdown_path", "pdf_path",
    ]
    with OUTPUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(normalized)

    priority_counts: dict[str, int] = {}
    for row in normalized:
        priority = row["review_priority"]
        priority_counts[priority] = priority_counts.get(priority, 0) + 1
    report = {
        "corpus_size": len(normalized),
        "raw_result_count": len(raw),
        "priority_counts": priority_counts,
        "records_with_flags": sum(bool(row["automated_flags"]) for row in normalized),
        "flag_counts": dict(sorted(flag_counts.items())),
        "all_evidence_quotes_found": sum(
            row["automated_evidence_status"] == "all_quotes_found" for row in normalized
        ),
        "all_evidence_located_including_near_matches": sum(
            row["automated_evidence_status"]
            in {"all_quotes_found", "all_quotes_located_with_near_matches"}
            for row in normalized
        ),
    }
    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    print(f"Normalised results: {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
