#!/usr/bin/env python3
"""Stage the frozen 311-paper age corpus for conceptual-taxonomy coding.

The script creates read-only symlinks to the existing Markdown full texts and
writes a manifest. It never edits the source corpus or the operationalisation
pipeline.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_CSV = (
    PROJECT_ROOT
    / "code_data_wider/age352_pipeline/final_frozen/age352_final_included.csv"
)
STAGED_DIR = PIPELINE_DIR / "work/full_texts"
MANIFEST_JSON = PIPELINE_DIR / "work/conceptual_taxonomy_manifest.json"
MANIFEST_CSV = PIPELINE_DIR / "work/conceptual_taxonomy_manifest.csv"
EXPECTED_COUNT = 311


def main() -> None:
    if not SOURCE_CSV.is_file():
        raise SystemExit(f"Frozen source corpus not found: {SOURCE_CSV}")

    with SOURCE_CSV.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != EXPECTED_COUNT:
        raise SystemExit(
            f"Expected {EXPECTED_COUNT} frozen included papers; found {len(rows)}."
        )

    STAGED_DIR.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, object]] = []
    missing: list[str] = []
    seen_ids: set[str] = set()

    for row in rows:
        candidate_id = row["candidate_id"].strip()
        if not candidate_id or candidate_id in seen_ids:
            raise SystemExit(f"Missing or duplicate candidate_id: {candidate_id!r}")
        seen_ids.add(candidate_id)

        markdown_path = Path(row["markdown_path"])
        if not markdown_path.is_file():
            missing.append(f"{candidate_id}: {markdown_path}")
            continue

        paper_dir = STAGED_DIR / candidate_id
        paper_dir.mkdir(parents=True, exist_ok=True)
        staged_path = paper_dir / "paper.md"
        if staged_path.exists() or staged_path.is_symlink():
            if not staged_path.is_symlink() or staged_path.resolve() != markdown_path.resolve():
                raise SystemExit(
                    f"Refusing to replace conflicting staged file: {staged_path}"
                )
        else:
            staged_path.symlink_to(markdown_path.resolve())

        manifest.append(
            {
                "candidate_id": candidate_id,
                "title": row["title"],
                "year": row["year"],
                "source": row["source"],
                "existing_primary_role": row["final_primary_operationalisation"],
                "existing_secondary_roles": row["final_secondary_operationalisations"],
                "final_decision_source": row["final_decision_source"],
                "markdown_path": str(markdown_path),
                "pdf_path": row["pdf_path"],
                "staged_markdown_path": str(staged_path),
            }
        )

    if missing:
        raise SystemExit(
            "Missing Markdown full texts:\n" + "\n".join(missing[:20])
        )
    if len(manifest) != EXPECTED_COUNT:
        raise SystemExit(f"Staged {len(manifest)} records; expected {EXPECTED_COUNT}.")

    MANIFEST_JSON.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with MANIFEST_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(manifest[0]))
        writer.writeheader()
        writer.writerows(manifest)

    print(f"Staged {len(manifest)} full texts in {STAGED_DIR}")
    print(f"Manifest: {MANIFEST_JSON}")


if __name__ == "__main__":
    main()
