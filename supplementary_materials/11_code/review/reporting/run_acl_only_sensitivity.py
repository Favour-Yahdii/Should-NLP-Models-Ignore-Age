#!/usr/bin/env python3
"""Build the ACL Anthology-only subset of the corrected wider corpus."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS = (
    ROOT
    / "code_data_wider/age352_pipeline/final_frozen/wider_recalculated/"
    "bias_claims_results_wider_corrected.json"
)
DEFAULT_METADATA = (
    ROOT
    / "code_data_wider/auto_screen_results/"
    "wider_included_final_deduplicated.json"
)
DEFAULT_OUTPUT_DIR = ROOT / "code_data_wider/reporting/acl_only_sensitivity"


def normalise_title(value: object) -> str:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    if not corpus:
        raise SystemExit("The corrected wider corpus is empty.")

    metadata_by_title: dict[str, list[dict]] = defaultdict(list)
    for record in metadata:
        metadata_by_title[normalise_title(record.get("title"))].append(record)

    joined = []
    missing = []
    ambiguous = []
    for record in corpus:
        matches = metadata_by_title.get(normalise_title(record.get("doc_id")), [])
        if not matches:
            missing.append(record.get("doc_id"))
            continue
        if len(matches) != 1:
            ambiguous.append({"title": record.get("doc_id"), "matches": len(matches)})
            continue
        source = str(matches[0].get("source") or "")
        joined.append({**record, "retrieval_source": source})

    if missing or ambiguous or len(joined) != len(corpus):
        raise SystemExit(
            "Metadata join was not one-to-one:\n"
            + json.dumps({"missing": missing, "ambiguous": ambiguous}, indent=2)
        )

    source_counts = Counter(record["retrieval_source"] for record in joined)
    acl = [
        record
        for record in joined
        if record["retrieval_source"].startswith("anthology_")
    ]
    non_acl = [
        record
        for record in joined
        if not record["retrieval_source"].startswith("anthology_")
    ]
    if len(acl) + len(non_acl) != len(corpus):
        raise SystemExit("ACL/non-ACL partition does not reconcile")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    acl_path = args.output_dir / "acl_anthology_only_corpus.json"
    non_acl_path = args.output_dir / "non_acl_corpus.json"
    report_path = args.output_dir / "acl_subset_manifest.json"
    acl_path.write_text(json.dumps(acl, indent=2, ensure_ascii=False), encoding="utf-8")
    non_acl_path.write_text(
        json.dumps(non_acl, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report = {
        "definition": "retrieval_source starts with anthology_",
        "interpretation": "ACL Anthology source, not only the ACL annual conference",
        "corrected_wider_corpus": len(corpus),
        "acl_anthology_subset": len(acl),
        "non_acl_subset": len(non_acl),
        "source_counts": dict(sorted(source_counts.items())),
        "metadata_join": {
            "matched": len(joined),
            "missing": len(missing),
            "ambiguous": len(ambiguous),
        },
        "input_hashes": {
            str(args.corpus): sha256(args.corpus),
            str(args.metadata): sha256(args.metadata),
        },
        "output_hashes": {
            str(acl_path): sha256(acl_path),
            str(non_acl_path): sha256(non_acl_path),
        },
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Corrected wider corpus: {len(corpus)}")
    print(f"ACL Anthology subset:   {len(acl)}")
    print(f"Non-ACL subset:         {len(non_acl)}")
    print(f"Sources: {dict(sorted(source_counts.items()))}")
    print(f"ACL corpus: {acl_path}")
    print(f"Manifest:   {report_path}")


if __name__ == "__main__":
    main()
