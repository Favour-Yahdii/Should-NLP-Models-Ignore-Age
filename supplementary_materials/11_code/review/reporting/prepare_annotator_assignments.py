#!/usr/bin/env python3
"""Prepare reproducible blinded assignments for five external annotators."""

from __future__ import annotations

import csv
import gzip
import hashlib
import html
import json
import math
import random
import re
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "outputs/annotator_validation_workbooks_2026-11-23"
INTERNAL_DIR = OUTPUT_DIR / "internal"
SEED = 20261123
ANNOTATORS = [f"Annotator_{index}" for index in range(1, 6)]
PAIRS = list(combinations(ANNOTATORS, 2))

CORRECTED_WIDER = (
    ROOT
    / "code_data_wider/age352_pipeline/final_frozen/wider_recalculated/"
    "bias_claims_results_wider_corrected.json"
)
WIDER_METADATA = (
    ROOT / "code_data_wider/auto_screen_results/wider_included_final_deduplicated.json"
)
EXTRACTION_MANIFEST = (
    ROOT / "code_data_wider/final_corpus_retrieval/full_text_extraction_manifest.json"
)
EXCLUDED_RECORDS = (
    ROOT / "code_data_wider/auto_screen_results/wider_excluded_enriched_reassessment.json"
)
CHIA_RULES = ROOT / "clin_eligibility/outputs/03_eligibility_dataset/rules_used.csv"
CHIA_TEST = ROOT / "clin_eligibility/outputs/03_eligibility_dataset/test.csv.gz"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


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


def axis_value(record: dict, axis: str, field: str) -> bool:
    matches = [
        item
        for item in record.get("axes_mentioned", [])
        if isinstance(item, dict) and item.get("axis") == axis
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {axis} record for {record.get('doc_id')}")
    return matches[0].get(field) is True


def full_text_stratum(record: dict) -> str:
    if axis_value(record, "age", "tested"):
        return "age_tested"
    if axis_value(record, "age", "mentioned"):
        return "age_mentioned_not_tested"
    return "age_not_mentioned"


def build_full_text_sample(rng: random.Random) -> list[dict]:
    wider = load_json(CORRECTED_WIDER)
    metadata = load_json(WIDER_METADATA)
    manifest = load_json(EXTRACTION_MANIFEST)

    metadata_by_title = {
        normalise_title(row.get("title")): row for row in metadata
    }
    manifest_by_title = {
        normalise_title(row.get("title")): row for row in manifest
    }
    candidates: dict[str, list[dict]] = defaultdict(list)
    for row in wider:
        key = normalise_title(row.get("doc_id"))
        meta = metadata_by_title.get(key)
        full_text = manifest_by_title.get(key)
        if not meta or not full_text or full_text.get("validation") != "valid":
            continue
        bibliography = meta.get("bibliographic_metadata") or {}
        if not (bibliography.get("url") or bibliography.get("pdf_url")):
            continue
        public = {
            "title": row.get("doc_id", ""),
            "year": bibliography.get("year", ""),
            "venue": bibliography.get("venue", ""),
            "abstract": meta.get("abstract", ""),
            "paper_url": bibliography.get("url", ""),
            "pdf_url": bibliography.get("pdf_url", ""),
            "pdf_filename": Path(str(full_text.get("pdf_path") or "")).name,
        }
        internal = {
            "source": meta.get("source", ""),
            "stratum": full_text_stratum(row),
            "model_codes": {
                f"{axis}_{field}": axis_value(row, axis, field)
                for axis in ("age", "race_ethnicity", "gender_sex")
                for field in ("mentioned", "tested")
            },
        }
        candidates[internal["stratum"]].append({**public, **internal})

    selected: list[dict] | None = None
    strata = ["age_tested", "age_mentioned_not_tested", "age_not_mentioned"]
    for _ in range(10000):
        attempt = []
        for stratum in strata:
            acl = [
                row for row in candidates[stratum]
                if str(row["source"]).startswith("anthology_")
            ]
            non_acl = [
                row for row in candidates[stratum]
                if not str(row["source"]).startswith("anthology_")
            ]
            attempt.extend(rng.sample(acl, 7))
            attempt.extend(rng.sample(non_acl, 1))
        # Ensure the small sample still contains positive and negative examples
        # for every core code that annotators will validate.
        has_coverage = all(
            {row["model_codes"][f"{axis}_{field}"] for row in attempt}
            == {False, True}
            for axis in ("age", "race_ethnicity", "gender_sex")
            for field in ("mentioned", "tested")
        )
        if has_coverage:
            selected = attempt
            break
    if selected is None:
        raise RuntimeError("Could not obtain a full-text sample with code coverage")

    selected.sort(key=lambda row: (strata.index(row["stratum"]), row["title"]))
    for index, row in enumerate(selected, start=1):
        row["item_id"] = f"FTV-{index:03d}"

    # Within each eight-paper stratum, four items are double-coded and four
    # are single-coded. Across all strata, every annotator pair receives at
    # least one shared paper. The 36 assignments are balanced as 7, 7, 7, 7,
    # and 8 papers across the five annotators.
    pair_schedule = PAIRS + [
        ("Annotator_1", "Annotator_2"),
        ("Annotator_3", "Annotator_4"),
    ]
    single_schedule = (
        ["Annotator_1"] * 2
        + ["Annotator_2"] * 2
        + ["Annotator_3"] * 2
        + ["Annotator_4"] * 2
        + ["Annotator_5"] * 4
    )
    rng.shuffle(pair_schedule)
    rng.shuffle(single_schedule)
    assignments: dict[str, list[str]] = {name: [] for name in ANNOTATORS}
    double_rows = []
    single_rows = []
    for stratum in strata:
        rows = [row for row in selected if row["stratum"] == stratum]
        rng.shuffle(rows)
        double_rows.extend(rows[:4])
        single_rows.extend(rows[4:])

    for row, pair in zip(double_rows, pair_schedule):
        row["assigned_annotators"] = list(pair)
        row["overlap"] = True
        for annotator in pair:
            assignments[annotator].append(row["item_id"])
    for row, annotator in zip(single_rows, single_schedule):
        row["assigned_annotators"] = [annotator]
        row["overlap"] = False
        assignments[annotator].append(row["item_id"])

    if Counter(len(items) for items in assignments.values()) != Counter({7: 4, 8: 1}):
        raise RuntimeError(f"Unbalanced full-text assignments: {assignments}")
    return selected


def proportional_quotas(groups: dict[str, list[dict]], total: int) -> dict[str, int]:
    population = sum(len(rows) for rows in groups.values())
    raw = {key: total * len(rows) / population for key, rows in groups.items()}
    quotas = {key: math.floor(value) for key, value in raw.items()}
    remaining = total - sum(quotas.values())
    order = sorted(groups, key=lambda key: (raw[key] - quotas[key], key), reverse=True)
    for key in order[:remaining]:
        quotas[key] += 1
    return quotas


def build_exclusion_sample(rng: random.Random) -> list[dict]:
    excluded = load_json(EXCLUDED_RECORDS)
    if len(excluded) != 56727:
        raise RuntimeError(f"Expected 56,727 exclusions; found {len(excluded)}")
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in excluded:
        groups[str(row.get("source") or "unknown")].append(row)
    quotas = proportional_quotas(groups, 200)
    sample = []
    for source in sorted(groups):
        rows = rng.sample(groups[source], quotas[source])
        for row in rows:
            sample.append(
                {
                    "source": source,
                    "source_index": row.get("source_index", ""),
                    "title": row.get("title", ""),
                    "abstract": row.get("abstract", ""),
                }
            )
    rng.shuffle(sample)
    for index, row in enumerate(sample, start=1):
        row["item_id"] = f"EXC-{index:03d}"

    # Twenty records receive a second review. Every annotator pair receives
    # two shared records, giving each annotator eight shared and 36 single-
    # coded records (44 assignments per annotator).
    overlap_rows = sample[:20]
    pair_schedule = [pair for pair in PAIRS for _ in range(2)]
    rng.shuffle(pair_schedule)
    for row, pair in zip(overlap_rows, pair_schedule):
        row["assigned_annotators"] = list(pair)
        row["overlap"] = True

    single_rows = sample[20:]
    single_schedule = [annotator for annotator in ANNOTATORS for _ in range(36)]
    rng.shuffle(single_schedule)
    for row, annotator in zip(single_rows, single_schedule):
        row["assigned_annotators"] = [annotator]
        row["overlap"] = False

    counts = Counter(
        annotator
        for row in sample
        for annotator in row["assigned_annotators"]
    )
    if counts != Counter({annotator: 44 for annotator in ANNOTATORS}):
        raise RuntimeError(f"Unbalanced exclusion assignments: {counts}")
    return sample


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def build_chia_sample(rng: random.Random) -> list[dict]:
    rules = {row["rule_id"]: row for row in read_csv(CHIA_RULES)}
    examples_by_rule: dict[str, list[dict]] = defaultdict(list)
    with gzip.open(CHIA_TEST, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            examples_by_rule[row["rule_id"]].append(row)
    if len(examples_by_rule) != 60:
        raise RuntimeError(f"Expected 60 test rules; found {len(examples_by_rule)}")

    selected = []
    for rule_id, examples in sorted(examples_by_rule.items()):
        rule = rules[rule_id]
        examples.sort(key=lambda row: float(row["candidate_age_years"]))
        labels = "; ".join(
            f"{row['candidate_age_years']}={'eligible' if row['eligible'] == '1' else 'ineligible'}"
            for row in examples
        )
        selected.append(
            {
                "rule_id": rule_id,
                "trial_id": rule["trial_id"],
                "criterion_type": rule["criterion_type"],
                "criterion_text": rule["criterion_text"],
                "parsed_minimum": rule["final_minimum_age_years"],
                "minimum_inclusive": rule["final_minimum_inclusive"],
                "parsed_maximum": rule["final_maximum_age_years"],
                "maximum_inclusive": rule["final_maximum_inclusive"],
                "generated_labels": labels,
            }
        )
    rng.shuffle(selected)
    for index, row in enumerate(selected, start=1):
        row["item_id"] = f"CHIA-{index:03d}"

    # Twelve double-coded rules: two per pair. Remaining 48 are split 12 each.
    pair_schedule = [pair for pair in PAIRS for _ in range(2)]
    rng.shuffle(pair_schedule)
    for row, pair in zip(selected[:12], pair_schedule):
        row["assigned_annotators"] = list(pair)
        row["overlap"] = True
    single_schedule = [annotator for annotator in ANNOTATORS for _ in range(12)]
    rng.shuffle(single_schedule)
    for row, annotator in zip(selected[12:], single_schedule):
        row["assigned_annotators"] = [annotator]
        row["overlap"] = False

    counts = Counter(
        annotator
        for row in selected
        for annotator in row["assigned_annotators"]
    )
    if counts != Counter({annotator: 18 for annotator in ANNOTATORS}):
        raise RuntimeError(f"Unbalanced CHIA assignments: {counts}")
    return selected


def public_full_text(row: dict) -> dict:
    return {
        key: row.get(key, "")
        for key in (
            "item_id", "title", "year", "venue", "abstract",
            "paper_url", "pdf_url", "pdf_filename",
        )
    }


def public_exclusion(row: dict) -> dict:
    return {
        key: row.get(key, "")
        for key in ("item_id", "source", "source_index", "title", "abstract")
    }


def public_chia(row: dict) -> dict:
    return {
        key: row.get(key, "")
        for key in (
            "item_id", "rule_id", "trial_id", "criterion_type",
            "criterion_text", "parsed_minimum", "minimum_inclusive",
            "parsed_maximum", "maximum_inclusive", "generated_labels",
        )
    }


def main() -> None:
    rng = random.Random(SEED)
    full_text = build_full_text_sample(rng)
    exclusions = build_exclusion_sample(rng)

    payload = {
        "seed": SEED,
        "annotators": {},
    }
    for annotator in ANNOTATORS:
        payload["annotators"][annotator] = {
            "full_text": [
                public_full_text(row)
                for row in full_text
                if annotator in row["assigned_annotators"]
            ],
            "exclusions": [
                public_exclusion(row)
                for row in exclusions
                if annotator in row["assigned_annotators"]
            ],
        }
        for task in ("full_text", "exclusions"):
            rng.shuffle(payload["annotators"][annotator][task])

    for annotator, tasks in payload["annotators"].items():
        observed = {key: len(value) for key, value in tasks.items()}
        expected = {
            "full_text": 8 if annotator == "Annotator_5" else 7,
            "exclusions": 44,
        }
        if observed != expected:
            raise RuntimeError(f"Bad payload for {annotator}: {observed}")

    manifest = {
        "version": "external-validation-assignments-v1",
        "seed": SEED,
        "design": {
            "annotators": 5,
            "full_text_unique": 24,
            "full_text_double_coded": 12,
            "full_text_assignments": 36,
            "exclusions_unique": 200,
            "exclusions_double_coded": 20,
            "exclusion_assignments": 220,
            "assignments_per_annotator": {
                "Annotator_1": {"full_text": 7, "exclusions": 44, "total": 51},
                "Annotator_2": {"full_text": 7, "exclusions": 44, "total": 51},
                "Annotator_3": {"full_text": 7, "exclusions": 44, "total": 51},
                "Annotator_4": {"full_text": 7, "exclusions": 44, "total": 51},
                "Annotator_5": {"full_text": 8, "exclusions": 44, "total": 52},
            },
        },
        "input_hashes": {
            str(path): sha256(path)
            for path in (
                CORRECTED_WIDER, WIDER_METADATA, EXTRACTION_MANIFEST,
                EXCLUDED_RECORDS,
            )
        },
        "full_text": full_text,
        "exclusions": exclusions,
    }

    INTERNAL_DIR.mkdir(parents=True, exist_ok=True)
    payload_path = INTERNAL_DIR / "annotator_workbook_payload.json"
    manifest_path = INTERNAL_DIR / "assignment_manifest.json"
    payload_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Payload:  {payload_path}")
    print(f"Manifest: {manifest_path}")
    print(json.dumps(manifest["design"], indent=2))


if __name__ == "__main__":
    main()
