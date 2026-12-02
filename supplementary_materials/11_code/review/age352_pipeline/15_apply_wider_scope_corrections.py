#!/usr/bin/env python3
"""Apply the frozen age-352 scope decisions to the wider corpus."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import unicodedata
from copy import deepcopy
from datetime import date
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WIDER = (
    PROJECT_ROOT
    / "code_data_wider/final_extraction/"
    "bias_claims_results_final_eligible_validated.json"
)
DEFAULT_SCOPE_EXCLUSIONS = (
    PIPELINE_DIR / "final_frozen/age352_wider_corpus_scope_exclusions.json"
)
DEFAULT_NO_SUBSTANTIVE_AGE = (
    PIPELINE_DIR / "final_frozen/age352_no_substantive_age_operationalisation.json"
)
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "final_frozen/wider_recalculated"


def normalize_title(value: object) -> str:
    text = html.unescape(str(value or ""))
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def age_axis(record: dict) -> dict:
    matches = [
        item
        for item in record.get("axes_mentioned", [])
        if isinstance(item, dict) and item.get("axis") == "age"
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected one age-axis record for {record.get('doc_id')!r}; found {len(matches)}."
        )
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wider", type=Path, default=DEFAULT_WIDER)
    parser.add_argument(
        "--scope-exclusions", type=Path, default=DEFAULT_SCOPE_EXCLUSIONS
    )
    parser.add_argument(
        "--no-substantive-age", type=Path, default=DEFAULT_NO_SUBSTANTIVE_AGE
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    wider = json.loads(args.wider.read_text(encoding="utf-8"))
    scope_exclusions = json.loads(args.scope_exclusions.read_text(encoding="utf-8"))
    no_substantive_age = json.loads(
        args.no_substantive_age.read_text(encoding="utf-8")
    )
    if len(wider) != 1753:
        raise SystemExit(f"Expected 1,753 wider-corpus records; found {len(wider)}.")
    if len(scope_exclusions) != 37 or len(no_substantive_age) != 4:
        raise SystemExit(
            "Expected 37 wider-scope exclusions and 4 no-substantive-age corrections."
        )

    wider_by_title: dict[str, list[dict]] = {}
    for record in wider:
        wider_by_title.setdefault(normalize_title(record.get("doc_id")), []).append(record)

    def resolve(records: list[dict], label: str) -> dict[str, dict]:
        resolved = {}
        for record in records:
            key = normalize_title(record.get("title") or record.get("doc_id"))
            matches = wider_by_title.get(key, [])
            if len(matches) != 1:
                raise SystemExit(
                    f"{label} record {record.get('candidate_id')} matched {len(matches)} "
                    "wider-corpus records."
                )
            resolved[key] = record
        if len(resolved) != len(records):
            raise SystemExit(f"{label} contains duplicate normalized titles.")
        return resolved

    exclusions_by_title = resolve(scope_exclusions, "Scope exclusion")
    corrections_by_title = resolve(no_substantive_age, "No-substantive-age")
    overlap = set(exclusions_by_title) & set(corrections_by_title)
    if overlap:
        raise SystemExit(f"Scope exclusions and age corrections overlap: {sorted(overlap)}")

    corrected = []
    removed = []
    age_tested_corrections = []
    for source_record in wider:
        key = normalize_title(source_record.get("doc_id"))
        record = deepcopy(source_record)
        if key in exclusions_by_title:
            decision = exclusions_by_title[key]
            removed.append(
                {
                    **record,
                    "age352_candidate_id": decision.get("candidate_id"),
                    "age352_final_scope_status": decision.get("final_scope_status"),
                    "age352_exclusion_reason": (
                        decision.get("model_v2_wider_corpus_exclusion_reason")
                        or decision.get("final_decision_rationale")
                    ),
                    "age352_decision_source": decision.get("final_decision_source"),
                }
            )
            continue

        if key in corrections_by_title:
            decision = corrections_by_title[key]
            axis = age_axis(record)
            if axis.get("mentioned") is not True or axis.get("tested") is not True:
                raise SystemExit(
                    f"Expected mentioned=true and tested=true before correction for "
                    f"{record.get('doc_id')!r}."
                )
            axis["tested"] = False
            record.setdefault("age352_validation_corrections", []).append(
                {
                    "candidate_id": decision.get("candidate_id"),
                    "field": "axes_mentioned.age.tested",
                    "old_value": True,
                    "new_value": False,
                    "reason": decision.get("final_decision_rationale"),
                    "decision_source": decision.get("final_decision_source"),
                    "adjudication_date": "2026-11-23",
                }
            )
            note = (
                "Human age-352 validation found that age was mentioned but not "
                "substantively operationalised or tested as a bias dimension."
            )
            existing_note = str(record.get("notes_for_manual_review") or "").strip()
            record["notes_for_manual_review"] = (
                f"{existing_note} {note}".strip() if existing_note else note
            )
            age_tested_corrections.append(
                {
                    "candidate_id": decision.get("candidate_id"),
                    "doc_id": record.get("doc_id"),
                    "old_tested": True,
                    "new_tested": False,
                    "reason": decision.get("final_decision_rationale"),
                }
            )
        corrected.append(record)

    if len(removed) != 37 or len(age_tested_corrections) != 4:
        raise SystemExit(
            f"Applied {len(removed)} removals and {len(age_tested_corrections)} age "
            "corrections; expected 37 and 4."
        )
    if len(corrected) != 1716:
        raise SystemExit(f"Expected corrected wider N=1,716; found {len(corrected)}.")

    age_tested_count = sum(age_axis(record).get("tested") is True for record in corrected)
    if age_tested_count != 311:
        raise SystemExit(
            f"Expected 311 age-tested records after correction; found {age_tested_count}."
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    corrected_path = args.output_dir / "bias_claims_results_wider_corrected.json"
    removed_path = args.output_dir / "wider_scope_exclusions_applied.json"
    corrections_path = args.output_dir / "age_tested_corrections_applied.json"
    report_path = args.output_dir / "wider_correction_report.json"
    corrected_path.write_text(
        json.dumps(corrected, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    removed_path.write_text(
        json.dumps(removed, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    corrections_path.write_text(
        json.dumps(age_tested_corrections, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    report = {
        "version": "wider-age352-corrected-final",
        "correction_date": date(2026, 11, 23).isoformat(),
        "source_wider_records": len(wider),
        "removed_out_of_scope_records": len(removed),
        "retained_no_substantive_age_records": len(age_tested_corrections),
        "final_wider_records": len(corrected),
        "final_age_tested_records": age_tested_count,
        "source_files": {
            str(args.wider): sha256(args.wider),
            str(args.scope_exclusions): sha256(args.scope_exclusions),
            str(args.no_substantive_age): sha256(args.no_substantive_age),
        },
        "outputs": {
            str(corrected_path): sha256(corrected_path),
            str(removed_path): sha256(removed_path),
            str(corrections_path): sha256(corrections_path),
        },
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Source wider corpus:       {len(wider)}")
    print(f"Removed out of scope:      {len(removed)}")
    print(f"Corrected age tested=True: {len(age_tested_corrections)}")
    print(f"Final wider corpus:        {len(corrected)}")
    print(f"Final age-tested papers:   {age_tested_count}")
    print(f"Output: {corrected_path}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
