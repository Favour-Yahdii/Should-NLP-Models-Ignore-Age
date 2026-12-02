#!/usr/bin/env python3
"""Apply external-validation removals and focal-axis corrections to the frozen corpus."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import date
from pathlib import Path


ROOT = Path("[LOCAL_PATH_REMOVED]")
INPUT = (
    ROOT
    / "code_data_wider/age352_pipeline/final_frozen/wider_recalculated/"
    / "bias_claims_results_wider_corrected.json"
)
VALIDATION_DIR = (
    ROOT / "outputs/annotator_validation_workbooks_2026-11-23/synthesis"
)
CORRECTIONS = VALIDATION_DIR / "external_validation_corpus_corrections.json"
ITEMS = VALIDATION_DIR / "full_text_item_summary.json"
OUTPUT_DIR = (
    ROOT
    / "code_data_wider/age352_pipeline/final_frozen/"
    / "external_validation_corrected"
)
OUTPUT = OUTPUT_DIR / "bias_claims_results_external_validation_corrected.json"
REPORT = OUTPUT_DIR / "external_validation_correction_report.json"
REMOVED = OUTPUT_DIR / "external_validation_removed_papers.json"
CHANGED = OUTPUT_DIR / "external_validation_axis_corrections_applied.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def axis_record(paper: dict, axis: str) -> dict:
    return next(item for item in paper["axes_mentioned"] if item["axis"] == axis)


def main() -> None:
    papers = load(INPUT)
    corrections = load(CORRECTIONS)
    items = {item["item_id"]: item for item in load(ITEMS)}
    by_title = {paper["doc_id"]: paper for paper in papers}
    if len(by_title) != len(papers):
        raise ValueError("The frozen wider corpus contains duplicate document titles.")

    remove_ids = [item["item_id"] for item in corrections["remove_from_wider_corpus"]]
    remove_titles = {items[item_id]["title"] for item_id in remove_ids}
    missing_removals = sorted(remove_titles - set(by_title))
    if missing_removals:
        raise ValueError(f"Removal titles not found: {missing_removals}")

    retained = [deepcopy(paper) for paper in papers if paper["doc_id"] not in remove_titles]
    retained_by_title = {paper["doc_id"]: paper for paper in retained}
    applied = []
    for correction in corrections["axis_code_corrections_for_retained_papers"]:
        item_id = correction["item_id"]
        title = items[item_id]["title"]
        if title not in retained_by_title:
            raise ValueError(f"Retained-paper correction is absent after removal: {title}")
        paper = retained_by_title[title]
        record_changes = []
        for field, values in correction["changes"].items():
            axis, metric = field.rsplit("_", 1)
            if axis == "race_ethnicity":
                pass
            elif axis == "gender_sex":
                pass
            elif axis == "age":
                pass
            else:
                raise ValueError(f"Unrecognised correction field: {field}")
            target = axis_record(paper, axis)
            old = bool(target.get(metric))
            expected = values["model"] == "yes"
            new = values["human"] == "yes"
            if old != expected:
                raise ValueError(
                    f"Source mismatch for {item_id} {field}: expected {expected}, found {old}"
                )
            target[metric] = new
            record_changes.append({"field": field, "old": old, "new": new})
        note = str(paper.get("notes_for_manual_review") or "").strip()
        validation_note = "External human validation correction applied."
        paper["notes_for_manual_review"] = (
            f"{note} {validation_note}".strip() if note else validation_note
        )
        applied.append(
            {"item_id": item_id, "title": title, "changes": record_changes}
        )

    removed_records = [
        {
            "item_id": item_id,
            "title": items[item_id]["title"],
            "reason": "Excluded by first-author adjudication following external human validation.",
        }
        for item_id in remove_ids
    ]
    save(OUTPUT, retained)
    save(REMOVED, removed_records)
    save(CHANGED, applied)
    report = {
        "version": "external-validation-corrected-final",
        "correction_date": date.today().isoformat(),
        "input_records": len(papers),
        "removed_records": len(removed_records),
        "final_records": len(retained),
        "axis_corrected_records": len(applied),
        "source_files": {
            str(INPUT): sha256(INPUT),
            str(CORRECTIONS): sha256(CORRECTIONS),
            str(ITEMS): sha256(ITEMS),
        },
        "outputs": {
            str(OUTPUT): sha256(OUTPUT),
            str(REMOVED): sha256(REMOVED),
            str(CHANGED): sha256(CHANGED),
        },
    }
    save(REPORT, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
