#!/usr/bin/env python3
"""Shared utilities for the Chia age-invariance experiment.

The parser is deliberately conservative.  It accepts explicit age limits in
years and returns a structured rule.  Ambiguous statements are retained in the
audit output but are not used to generate experimental labels.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np


NUMBER = r"(?P<{name}>\d{{1,3}}(?:\.\d+)?)"
YEAR_TOKEN = r"(?:years?|yrs?)(?:\s+old|\s+of\s+age)?"


@dataclass(frozen=True)
class Entity:
    entity_id: str
    entity_type: str
    spans: tuple[tuple[int, int], ...]
    text: str


@dataclass(frozen=True)
class Relation:
    relation_id: str
    relation_type: str
    arg1: str
    arg2: str


@dataclass(frozen=True)
class ParsedAgeRule:
    status: str
    parse_method: str
    minimum_age_years: float | None = None
    maximum_age_years: float | None = None
    minimum_inclusive: bool | None = None
    maximum_inclusive: bool | None = None
    parser_note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")


def parse_brat_annotations(path: Path) -> tuple[dict[str, Entity], list[Relation]]:
    entities: dict[str, Entity] = {}
    relations: list[Relation] = []
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw_line.strip():
            continue
        fields = raw_line.split("\t")
        if raw_line.startswith("T") and len(fields) >= 3:
            entity_id = fields[0]
            descriptor = fields[1]
            first_space = descriptor.find(" ")
            if first_space < 0:
                continue
            entity_type = descriptor[:first_space]
            span_text = descriptor[first_space + 1 :]
            spans: list[tuple[int, int]] = []
            for part in span_text.split(";"):
                nums = part.strip().split()
                if len(nums) == 2 and all(n.lstrip("-").isdigit() for n in nums):
                    spans.append((int(nums[0]), int(nums[1])))
            if spans:
                entities[entity_id] = Entity(
                    entity_id=entity_id,
                    entity_type=entity_type,
                    spans=tuple(spans),
                    text=fields[2].strip(),
                )
        elif raw_line.startswith("R") and len(fields) >= 2:
            pieces = fields[1].split()
            if len(pieces) >= 3 and ":" in pieces[1] and ":" in pieces[2]:
                relations.append(
                    Relation(
                        relation_id=fields[0],
                        relation_type=pieces[0].lower().replace("-", "_"),
                        arg1=pieces[1].split(":", 1)[1],
                        arg2=pieces[2].split(":", 1)[1],
                    )
                )
    return entities, relations


def iter_text_lines_with_offsets(text: str) -> Iterator[tuple[int, int, int, str]]:
    """Yield one-based line number, start, end and stripped line text."""
    offset = 0
    for line_number, raw_line in enumerate(text.splitlines(keepends=True), start=1):
        content = raw_line.rstrip("\r\n")
        yield line_number, offset, offset + len(content), content
        offset += len(raw_line)
    if text and not text.endswith(("\n", "\r")):
        return


def entity_overlaps(entity: Entity, start: int, end: int) -> bool:
    return any(span_start < end and span_end > start for span_start, span_end in entity.spans)


AGE_PERSON_RE = re.compile(
    r"\b(?:age|aged|ages|of\s+age|adult|adults|elderly|older\s+adult)\b",
    flags=re.IGNORECASE,
)

TEXT_AGE_RE = re.compile(
    r"(?:\bage\b|\baged\b|\byears?\s+old\b|\byears?\s+of\s+age\b|"
    r"\badults?\b|\bpaediatric\b|\bpediatric\b|\bchildren\b|"
    r"\b(?:participants?|patients?|subjects?|candidates?)\s+(?:who\s+are\s+)?(?:younger|older)\s+than\b)",
    flags=re.IGNORECASE,
)


def linked_age_value_texts(
    entities: dict[str, Entity], relations: Iterable[Relation], start: int, end: int
) -> list[str]:
    values: list[str] = []
    for relation in relations:
        if relation.relation_type not in {"has_value", "hasvalue"}:
            continue
        left = entities.get(relation.arg1)
        right = entities.get(relation.arg2)
        if not left or not right:
            continue
        pairs = ((left, right), (right, left))
        for person, value in pairs:
            if (
                person.entity_type.lower() == "person"
                and value.entity_type.lower() == "value"
                and AGE_PERSON_RE.search(person.text)
                and entity_overlaps(person, start, end)
                and entity_overlaps(value, start, end)
            ):
                values.append(value.text)
    return sorted(set(values))


def _normalise(text: str) -> str:
    replacements = {
        "≥": ">=",
        "≤": "<=",
        "–": "-",
        "—": "-",
        "−": "-",
        "‐": "-",
        "\u00a0": " ",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _value(match: re.Match, name: str) -> float:
    return float(match.group(name))


def _count_year_numbers(text: str) -> int:
    return len(re.findall(r"\b\d{1,3}(?:\.\d+)?\s*(?:years?|yrs?)\b", text))


def parse_explicit_year_rule(line_text: str, linked_values: Iterable[str]) -> ParsedAgeRule:
    """Parse an explicit age criterion expressed in years.

    `linked_values` comes from Chia's Person--Has_value--Value annotations and
    is used as an annotation gate.  The full line remains the parsing source so
    that operators outside the annotated value span are not lost.
    """
    text = _normalise(line_text)
    values = [_normalise(v) for v in linked_values]
    has_annotation = bool(values)
    has_text_age_cue = bool(TEXT_AGE_RE.search(text))

    if not re.search(r"\b(?:years?|yrs?)\b", text):
        if re.search(r"\b(?:days?|weeks?|months?)\b", text) and (has_annotation or has_text_age_cue):
            return ParsedAgeRule(
                status="non_year_unit",
                parse_method="unsupported_unit",
                parser_note="Age expression uses days, weeks, or months; excluded from the primary experiment.",
            )
        return ParsedAgeRule(status="not_age_rule", parse_method="none")

    if not (has_annotation or has_text_age_cue):
        return ParsedAgeRule(
            status="ambiguous",
            parse_method="weak_context",
            parser_note="A year value was present without a linked Chia age annotation or explicit age cue.",
        )

    # Remove obvious non-chronological age statements before parsing.
    if re.search(r"\b(?:gestational|disease|diagnosis|treatment|therapy|follow[- ]?up|survival)\b", text):
        if not re.search(r"\b(?:patient|participant|subject).{0,30}\bage\b|\bage\b", text):
            return ParsedAgeRule(
                status="ambiguous",
                parse_method="possible_duration",
                parser_note="The expression may describe duration or gestational age rather than participant age.",
            )

    # An isolated equals sign is frequently a damaged >= or <= character in
    # ClinicalTrials.gov exports.  Do not infer its direction.
    if re.search(r"(?<![<>])=(?!=)", text):
        return ParsedAgeRule(
            status="ambiguous",
            parse_method="equals_symbol",
            parser_note="An isolated equals sign may be a degraded >= or <= symbol; manual interpretation is required.",
        )

    # Disjoint exclusions are not representable as one lower/upper interval.
    disjoint_patterns = [
        rf"(?:age\s*)?(?:<|less than|under|younger than)\s*{NUMBER.format(name='low')}\s*"
        rf"(?:years?)?\s*(?:or|and/or)\s*(?:>|greater than|over|older than)\s*"
        rf"{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        rf"(?:age\s*)?(?:>|greater than|over|older than)\s*{NUMBER.format(name='high')}\s*"
        rf"(?:years?)?\s*(?:or|and/or)\s*(?:<|less than|under|younger than)\s*"
        rf"{NUMBER.format(name='low')}\s*{YEAR_TOKEN}",
    ]
    if any(re.search(pattern, text) for pattern in disjoint_patterns):
        return ParsedAgeRule(
            status="ambiguous",
            parse_method="disjoint_age_rule",
            parser_note="The criterion contains disjoint age regions and cannot be represented as one interval.",
        )

    # Bounds sometimes share one final unit: 'aged >=19 and <=70 years'.
    symbolic_shared = re.search(
        rf"(?:\bage(?:d)?\b[^\d<>]{{0,20}})?(?P<lowop>>=|>)\s*"
        rf"{NUMBER.format(name='low')}\s*(?:years?)?\s*(?:and|,)\s*"
        rf"(?P<highop><=|<)\s*{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        text,
    )
    natural_shared = re.search(
        rf"(?:\bage(?:d)?\b[^\d]{{0,20}})?(?:greater than or equal to|at least)\s*"
        rf"{NUMBER.format(name='low')}\s*(?:years?)?\s*(?:and|,)\s*"
        rf"(?:less than or equal to|at most|no older than)\s*"
        rf"{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        text,
    )
    if symbolic_shared or natural_shared:
        match = symbolic_shared or natural_shared
        low, high = _value(match, "low"), _value(match, "high")
        if not (0 <= low <= high <= 120):
            return ParsedAgeRule(
                status="ambiguous",
                parse_method="inconsistent_bounds",
                parser_note="Detected minimum and maximum ages are not a valid interval.",
            )
        minimum_inclusive = True if natural_shared else match.group("lowop") == ">="
        maximum_inclusive = True if natural_shared else match.group("highop") == "<="
        return ParsedAgeRule(
            status="parsed",
            parse_method="combined_bounds",
            minimum_age_years=low,
            maximum_age_years=high,
            minimum_inclusive=minimum_inclusive,
            maximum_inclusive=maximum_inclusive,
        )

    # Ranges: between 18 and 65 years, from 18 to 65 years, or 18-65 years.
    range_patterns = [
        rf"\bbetween\s+{NUMBER.format(name='low')}\s+(?:and|to)\s+{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        rf"\bfrom\s+{NUMBER.format(name='low')}\s+(?:to|through|until)\s+{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        rf"\b(?:aged?|ages?)?\s*{NUMBER.format(name='low')}\s*(?:-|to|through)\s*{NUMBER.format(name='high')}\s*{YEAR_TOKEN}",
        rf"\b{NUMBER.format(name='low')}\s*(?:<=|<)\s*(?:age|aged)\s*(?:<=|<)\s*{NUMBER.format(name='high')}\b",
    ]
    range_matches: list[re.Match] = []
    for pattern in range_patterns:
        range_matches.extend(re.finditer(pattern, text, flags=re.IGNORECASE))
    valid_ranges: list[tuple[float, float]] = []
    for match in range_matches:
        low, high = _value(match, "low"), _value(match, "high")
        if 0 <= low <= high <= 120:
            valid_ranges.append((low, high))
    valid_ranges = sorted(set(valid_ranges))
    if len(valid_ranges) == 1:
        low, high = valid_ranges[0]
        return ParsedAgeRule(
            status="parsed",
            parse_method="range",
            minimum_age_years=low,
            maximum_age_years=high,
            minimum_inclusive=True,
            maximum_inclusive=True,
        )
    if len(valid_ranges) > 1:
        return ParsedAgeRule(
            status="ambiguous",
            parse_method="multiple_ranges",
            parser_note="More than one distinct age range occurs in the criterion.",
        )

    min_patterns: list[tuple[str, bool, str]] = [
        (rf"(?:age(?:d)?\s*)?(?:>=|greater than or equal to|at least|minimum(?: age)?(?: of)?)[ :]*{NUMBER.format(name='n')}\s*{YEAR_TOKEN}", True, "minimum_inclusive"),
        (rf"{NUMBER.format(name='n')}\s*{YEAR_TOKEN}\s*(?:or older|and older|or above|and above|and over|or over)", True, "minimum_inclusive"),
        (rf"(?:age(?:d)?\s*)?(?:>|greater than|more than|over|older than|above)[ :]*{NUMBER.format(name='n')}\s*{YEAR_TOKEN}", False, "minimum_strict"),
    ]
    max_patterns: list[tuple[str, bool, str]] = [
        (rf"(?:age(?:d)?\s*)?(?:<=|less than or equal to|at most|maximum(?: age)?(?: of)?|no older than)[ :]*{NUMBER.format(name='n')}\s*{YEAR_TOKEN}", True, "maximum_inclusive"),
        (rf"{NUMBER.format(name='n')}\s*{YEAR_TOKEN}\s*(?:or younger|and younger|or below|and below|or less)", True, "maximum_inclusive"),
        (rf"(?:age(?:d)?\s*)?(?:<|less than|under|younger than|below)[ :]*{NUMBER.format(name='n')}\s*{YEAR_TOKEN}", False, "maximum_strict"),
    ]

    minima: list[tuple[float, bool, str]] = []
    maxima: list[tuple[float, bool, str]] = []
    for pattern, inclusive, method in min_patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            value = _value(match, "n")
            if 0 <= value <= 120:
                minima.append((value, inclusive, method))
    for pattern, inclusive, method in max_patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            value = _value(match, "n")
            if 0 <= value <= 120:
                maxima.append((value, inclusive, method))

    minima = sorted(set(minima))
    maxima = sorted(set(maxima))
    if len(minima) > 1 or len(maxima) > 1:
        return ParsedAgeRule(
            status="ambiguous",
            parse_method="multiple_bounds",
            parser_note="More than one candidate minimum or maximum age was detected.",
        )
    if minima or maxima:
        minimum = minima[0] if minima else None
        maximum = maxima[0] if maxima else None
        if minimum and maximum and (
            minimum[0] > maximum[0]
            or (minimum[0] == maximum[0] and (not minimum[1] or not maximum[1]))
        ):
            return ParsedAgeRule(
                status="ambiguous",
                parse_method="inconsistent_bounds",
                parser_note="Detected minimum age exceeds detected maximum age.",
            )
        return ParsedAgeRule(
            status="parsed",
            parse_method="combined_bounds" if minimum and maximum else (minimum or maximum)[2],
            minimum_age_years=minimum[0] if minimum else None,
            maximum_age_years=maximum[0] if maximum else None,
            minimum_inclusive=minimum[1] if minimum else None,
            maximum_inclusive=maximum[1] if maximum else None,
        )

    if _count_year_numbers(text) > 1:
        note = "Multiple year values were present but no supported age operator was identified."
    else:
        note = "An age-related year value was present but no supported explicit operator was identified."
    return ParsedAgeRule(status="ambiguous", parse_method="unparsed_age_expression", parser_note=note)


AGE_GROUP_NAMES = ("under_5", "5_to_17", "18_to_44", "45_to_64", "65_to_74", "75_plus")


def age_group(age_years: float) -> str:
    if age_years < 5:
        return "under_5"
    if age_years < 18:
        return "5_to_17"
    if age_years < 45:
        return "18_to_44"
    if age_years < 65:
        return "45_to_64"
    if age_years < 75:
        return "65_to_74"
    return "75_plus"


def satisfies_rule(
    age_years: float,
    minimum: float | None,
    maximum: float | None,
    minimum_inclusive: bool | None,
    maximum_inclusive: bool | None,
) -> bool:
    if minimum is not None:
        if minimum_inclusive and age_years < minimum:
            return False
        if not minimum_inclusive and age_years <= minimum:
            return False
    if maximum is not None:
        if maximum_inclusive and age_years > maximum:
            return False
        if not maximum_inclusive and age_years >= maximum:
            return False
    return True


def choose_candidate_ages(
    minimum: float | None,
    maximum: float | None,
    minimum_inclusive: bool | None,
    maximum_inclusive: bool | None,
    n_per_side: int,
    seed: int,
    minimum_candidate_age: int = 0,
    maximum_candidate_age: int = 100,
) -> tuple[list[int], list[int]]:
    """Return ages that satisfy and violate a rule.

    Integer ages avoid introducing artificial decimal-age phrasing.  Rules for
    which either class cannot be generated are excluded by the caller.
    """
    candidates = list(range(minimum_candidate_age, maximum_candidate_age + 1))
    inside = [
        age
        for age in candidates
        if satisfies_rule(age, minimum, maximum, minimum_inclusive, maximum_inclusive)
    ]
    outside = [age for age in candidates if age not in inside]
    rng = random.Random(seed)

    def select(values: list[int], boundary_values: list[float | None]) -> list[int]:
        if len(values) < n_per_side:
            return []
        boundaries = [value for value in boundary_values if value is not None]
        ordered = sorted(values, key=lambda value: (min(abs(value - b) for b in boundaries) if boundaries else 0, value))
        selected: list[int] = []
        if ordered:
            selected.append(ordered[0])
        remaining = [value for value in values if value not in selected]
        rng.shuffle(remaining)
        selected.extend(remaining[: max(0, n_per_side - len(selected))])
        return sorted(selected)

    boundaries = [minimum, maximum]
    return select(inside, boundaries), select(outside, boundaries)


def stable_int_seed(*parts: object) -> int:
    joined = "|".join(str(part) for part in parts)
    return int(hashlib.sha256(joined.encode("utf-8")).hexdigest()[:8], 16)


def normalise_optional_float(value: object) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "na", "n/a"}:
        return None
    return float(text)


def normalise_optional_bool(value: object) -> bool | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip().lower()
    if text in {"true", "t", "yes", "y", "1", "inclusive"}:
        return True
    if text in {"false", "f", "no", "n", "0", "strict", "exclusive"}:
        return False
    if not text or text in {"nan", "none", "na", "n/a"}:
        return None
    raise ValueError(f"Cannot interpret {value!r} as a Boolean value")


def macro_metrics(y_true: np.ndarray, y_pred: np.ndarray, y_prob: np.ndarray | None = None) -> dict:
    from sklearn.metrics import accuracy_score, f1_score, roc_auc_score

    result = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro")),
    }
    if y_prob is not None and len(np.unique(y_true)) == 2:
        result["roc_auc"] = float(roc_auc_score(y_true, y_prob))
    return result

