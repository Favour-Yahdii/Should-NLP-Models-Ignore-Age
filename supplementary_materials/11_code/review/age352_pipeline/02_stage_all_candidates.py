#!/usr/bin/env python3
"""Create an isolated symlink staging tree for all 352 candidate full texts.

The source Markdown files are never copied, moved, or modified. Each candidate
gets its own directory named by the stable A352 identifier so this staging tree
cannot be confused with the original 85-paper input directory.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
DEFAULT_CANDIDATES = PIPELINE_DIR / "data/age_tested_candidates.json"
DEFAULT_STAGING = PIPELINE_DIR / "work/all_352_full_texts"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--staging-dir", type=Path, default=DEFAULT_STAGING)
    args = parser.parse_args()

    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    if len(candidates) != 352:
        raise SystemExit(
            f"Expected 352 candidates in {args.candidates}; found {len(candidates)}."
        )

    candidate_ids = [row.get("candidate_id") for row in candidates]
    if len(set(candidate_ids)) != 352 or any(not value for value in candidate_ids):
        raise SystemExit("Candidate IDs are missing or duplicated; staging aborted.")

    missing = [
        {"candidate_id": row["candidate_id"], "markdown_path": row.get("markdown_path")}
        for row in candidates
        if not Path(row.get("markdown_path") or "").is_file()
    ]
    if missing:
        raise SystemExit(
            "Candidate Markdown files are missing; staging aborted:\n"
            + json.dumps(missing[:20], indent=2)
        )

    if args.staging_dir.exists():
        entries = list(args.staging_dir.iterdir())
        if entries:
            expected = {row["candidate_id"] for row in candidates}
            existing = {entry.name for entry in entries if entry.is_dir()}
            valid_links = all(
                (args.staging_dir / candidate_id / "paper.md").is_symlink()
                for candidate_id in expected
            )
            if existing == expected and valid_links:
                print(f"Staging already complete: {args.staging_dir}")
                print("Candidates: 352")
                return
            raise SystemExit(
                f"Staging directory is non-empty but does not contain the expected "
                f"352-link layout: {args.staging_dir}. Use a new --staging-dir."
            )

    args.staging_dir.mkdir(parents=True, exist_ok=True)
    for row in candidates:
        paper_dir = args.staging_dir / row["candidate_id"]
        paper_dir.mkdir()
        os.symlink(Path(row["markdown_path"]).resolve(), paper_dir / "paper.md")

    staged = list(args.staging_dir.glob("A352-*/paper.md"))
    if len(staged) != 352 or not all(path.is_symlink() for path in staged):
        raise SystemExit(
            f"Staging verification failed: expected 352 symlinks, found {len(staged)}."
        )

    print(f"Staged:     {len(staged)} candidates")
    print(f"Input tree: {args.staging_dir}")
    print("Source files modified: no")
    print("Original 85-paper pipeline modified: no")


if __name__ == "__main__":
    main()

