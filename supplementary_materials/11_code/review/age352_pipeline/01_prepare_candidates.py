#!/usr/bin/env python3
"""Build the isolated candidate manifest for the age-focused re-screen.

The source population is the validated wider corpus. A record enters this
candidate set when the wider full-text extraction coded the age axis as tested.
The existing 85-paper corpus is used only to add audit fields; it is never
modified and does not determine inclusion in the new pipeline.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_WIDER_RESULTS = (
    PROJECT_ROOT
    / "code_data_wider/final_extraction/"
    "bias_claims_results_final_eligible_validated.json"
)
DEFAULT_WIDER_MANIFEST = (
    PROJECT_ROOT
    / "code_data_wider/final_corpus_retrieval/full_text_extraction_manifest.json"
)
DEFAULT_WIDER_METADATA = (
    PROJECT_ROOT
    / "code_data_wider/auto_screen_results/wider_included_final_deduplicated.json"
)
DEFAULT_TARGETED_GPT = (
    PROJECT_ROOT / "code_and_data/auto_review_outputs/full_gpt.json"
)
DEFAULT_TARGETED_HF = (
    PROJECT_ROOT / "code_and_data/auto_review_outputs/full_hf.json"
)
DEFAULT_AGE85 = (
    PROJECT_ROOT
    / "code_data_wider/papers_and_results/results/"
    "age_operationalisation_results_normalized.json"
)
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "data"


def normalize_title(value: str | None) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def load_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def age_axis(record: dict) -> dict | None:
    for axis in record.get("axes_mentioned", []):
        if axis.get("axis") == "age":
            return axis
    return None


def first_title(record: dict) -> str:
    return str(record.get("title") or record.get("Title") or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wider-results", type=Path, default=DEFAULT_WIDER_RESULTS)
    parser.add_argument("--wider-manifest", type=Path, default=DEFAULT_WIDER_MANIFEST)
    parser.add_argument("--wider-metadata", type=Path, default=DEFAULT_WIDER_METADATA)
    parser.add_argument("--targeted-gpt", type=Path, default=DEFAULT_TARGETED_GPT)
    parser.add_argument("--targeted-hf", type=Path, default=DEFAULT_TARGETED_HF)
    parser.add_argument("--age85", type=Path, default=DEFAULT_AGE85)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    wider = load_json(args.wider_results)
    extraction_manifest = load_json(args.wider_manifest)
    wider_metadata = load_json(args.wider_metadata)
    targeted_gpt = load_json(args.targeted_gpt)
    targeted_hf = load_json(args.targeted_hf)
    age85 = load_json(args.age85)

    manifest_by_title = {
        normalize_title(record.get("title")): record
        for record in extraction_manifest
    }
    metadata_by_title = {
        normalize_title(record.get("title")): record
        for record in wider_metadata
    }
    gpt_by_title = {
        normalize_title(first_title(record)): record
        for record in targeted_gpt
    }
    hf_by_title = {
        normalize_title(first_title(record)): record
        for record in targeted_hf
    }
    age85_by_title = {
        normalize_title(record.get("doc_id")): record
        for record in age85
    }

    tested_records = []
    for record in wider:
        axis = age_axis(record)
        if axis and axis.get("tested") is True:
            tested_records.append((record, axis))

    tested_records.sort(key=lambda item: normalize_title(item[0].get("doc_id")))
    candidates = []
    missing_paths = []

    for index, (record, axis) in enumerate(tested_records, start=1):
        title = str(record.get("doc_id") or "").strip()
        key = normalize_title(title)
        manifest = manifest_by_title.get(key, {})
        metadata_record = metadata_by_title.get(key, {})
        bibliography = metadata_record.get("bibliographic_metadata") or {}
        gpt_record = gpt_by_title.get(key, {})
        hf_record = hf_by_title.get(key, {})
        old_age_record = age85_by_title.get(key)

        markdown_path = str(manifest.get("markdown_path") or "")
        pdf_path = str(manifest.get("pdf_path") or "")
        if not markdown_path or not Path(markdown_path).exists():
            missing_paths.append({"title": title, "markdown_path": markdown_path})

        source = str(metadata_record.get("source") or "")
        source_index = metadata_record.get("source_index")
        screening_key = (
            f"{source}:{source_index}"
            if source and source_index is not None
            else str(manifest.get("screening_key") or "")
        )

        candidates.append(
            {
                "candidate_id": f"A352-{index:04d}",
                "screening_key": screening_key,
                "title": title,
                "year": bibliography.get("year", ""),
                "venue": bibliography.get("venue", ""),
                "source": source,
                "source_index": source_index,
                "doi": bibliography.get("doi", ""),
                "url": bibliography.get("url", ""),
                "pdf_url": bibliography.get("pdf_url", ""),
                "abstract": str(metadata_record.get("abstract") or ""),
                "age_tested_evidence_span": axis.get("evidence_span"),
                "age_tested_location": axis.get("location"),
                "age_granularity": axis.get("granularity"),
                "wider_extraction_notes": record.get("notes_for_manual_review", ""),
                "markdown_path": markdown_path,
                "pdf_path": pdf_path,
                "manifest_validation": manifest.get("validation"),
                "in_original_age85": old_age_record is not None,
                "original_age85_coding_decision": (
                    old_age_record.get("coding_decision") if old_age_record else ""
                ),
                "targeted_gpt_decision": gpt_record.get("Decision", ""),
                "targeted_gpt_reason": gpt_record.get("Reason", ""),
                "targeted_hf_decision": hf_record.get("Decision", ""),
                "targeted_hf_reason": hf_record.get("Reason", ""),
            }
        )

    if len(candidates) != 352:
        raise SystemExit(
            f"Expected 352 wider-corpus papers coded as testing age; found {len(candidates)}."
        )
    if missing_paths:
        raise SystemExit(
            "One or more candidate Markdown files are missing. Details:\n"
            + json.dumps(missing_paths, indent=2)
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "age_tested_candidates.json"
    csv_path = args.output_dir / "age_tested_candidates.csv"
    report_path = args.output_dir / "candidate_preparation_report.json"

    json_path.write_text(
        json.dumps(candidates, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    csv_fields = list(candidates[0].keys())
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        writer.writerows(candidates)

    report = {
        "source_wider_records": len(wider),
        "age_tested_candidates": len(candidates),
        "with_full_text_markdown": sum(bool(row["markdown_path"]) for row in candidates),
        "in_original_age85": sum(row["in_original_age85"] for row in candidates),
        "not_in_original_age85": sum(not row["in_original_age85"] for row in candidates),
        "targeted_model_decision_pairs": {
            f"{gpt}__{hf}": count
            for (gpt, hf), count in sorted(
                Counter(
                    (
                        str(row["targeted_gpt_decision"]).lower(),
                        str(row["targeted_hf_decision"]).lower(),
                    )
                    for row in candidates
                ).items()
            )
        },
        "outputs": {
            "json": str(json_path),
            "csv": str(csv_path),
        },
        "original_age85_modified": False,
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Prepared {len(candidates)} candidates.")
    print(f"JSON:   {json_path}")
    print(f"CSV:    {csv_path}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
