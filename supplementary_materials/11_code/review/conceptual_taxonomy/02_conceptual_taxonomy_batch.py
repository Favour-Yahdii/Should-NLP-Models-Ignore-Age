#!/usr/bin/env python3
"""Run model-assisted conceptual-taxonomy coding over the frozen 311 papers.

Commands:
  prepare  Build the JSONL locally without uploading it.
  submit   Upload the JSONL and create an OpenAI Batch API job.
  status   Report the saved batch job's current status.
  collect  Download and validate completed results.
  run      Submit, poll and collect in the foreground.

All state and outputs are isolated under conceptual_taxonomy_pipeline.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_SCRIPT = PROJECT_ROOT / "code_and_data/operationalise_age_framing.py"
DEFAULT_INPUT_DIR = PIPELINE_DIR / "work/full_texts"
DEFAULT_BATCH_DIR = PIPELINE_DIR / "batch"
DEFAULT_RESULTS_DIR = PIPELINE_DIR / "results"
DEFAULT_STATE = DEFAULT_BATCH_DIR / "conceptual_taxonomy_batch_state.json"
DEFAULT_BATCH_INPUT = DEFAULT_BATCH_DIR / "conceptual_taxonomy_input.jsonl"
DEFAULT_OUTPUT = DEFAULT_RESULTS_DIR / "conceptual_taxonomy_raw.json"
DEFAULT_MODEL = "gpt-5.5-2026-04-23"


ENUMS = {
    "context_type": {
        "clinical", "biomedical_nonclinical", "general_nlp", "education",
        "employment", "social_media", "public_policy", "other", "mixed", "unclear",
    },
    "age_representation_form": {
        "exact_or_continuous", "threshold", "ordered_bands", "binary",
        "life_stage_label", "inferred_or_proxy", "mixed", "unspecified", "unclear",
    },
    "conceptual_case_type": {
        "bias_or_disparity_audit", "stereotype_or_representation_analysis",
        "attribute_inference_or_probing", "removal_or_invariance_intervention",
        "age_conditioned_personalisation", "age_relevant_task_or_decision",
        "discrimination_detection", "mixed", "unclear",
    },
    "paper_position_on_age": {
        "preserve_for_task", "preserve_for_measurement_or_audit", "remove_or_suppress",
        "conditionally_use_when_relevant", "compare_or_audit_without_recommendation",
        "detect_or_prevent_discrimination", "unclear",
    },
    "correct_output_relationship": {
        "not_applicable_measurement_or_audit", "age_is_target_or_evaluation_reference",
        "should_be_age_invariant", "may_legitimately_vary", "must_vary_explicit_rule",
        "subjective_or_population_conditioned", "paper_does_not_specify", "unclear",
    },
    "justification_basis": {
        "research_measurement_objective", "explicit_task_or_policy_rule",
        "clinical_or_domain_evidence", "subjective_or_population_modeling_rationale",
        "normative_fairness_or_antidiscrimination_argument",
        "privacy_or_data_protection_argument",
        "empirical_disparity_or_performance_evidence", "empirical_correlation_only",
        "combined_basis", "no_justification", "unclear",
    },
    "age_relevance": {
        "target_or_evaluation_reference", "directly_task_relevant",
        "conditionally_relevant", "subjective_perspective_or_personalisation",
        "protected_attribute_for_audit", "stereotype_or_identity_target",
        "private_attribute_to_protect", "defensible_proxy", "questionable_proxy",
        "irrelevant_to_correct_output", "unclear",
    },
    "primary_risk_if_preserved": {
        "no_clear_preservation_risk", "unjustified_differential_treatment",
        "stereotyping_or_representational_harm", "proxy_discrimination",
        "historical_inequality_reproduction", "privacy_or_attribute_leakage",
        "overpersonalisation_or_age_essentialism", "unclear",
    },
    "primary_risk_if_removed": {
        "no_clear_removal_risk", "prevents_bias_measurement_or_audit",
        "prevents_discrimination_detection", "loss_of_task_relevant_information",
        "incorrect_rule_application", "reduced_clinical_or_domain_validity",
        "loss_of_personalisation_or_perspective_modeling", "safety_risk", "unclear",
    },
    "provisional_conceptual_category": {
        "measurement_audit_or_detection_use", "justified_sensitivity",
        "conditionally_justified_sensitivity", "insufficiently_justified_sensitivity",
        "justified_invariance", "potentially_overbroad_invariance",
        "privacy_motivated_removal", "contestable_tradeoff", "insufficient_evidence",
    },
    "practical_recommendation": {
        "retain_for_audit_or_measurement", "preserve_for_task", "conditionally_preserve",
        "mitigate_or_remove", "replace_with_more_direct_variable",
        "separate_audit_from_deployment_use", "no_recommendation", "unclear",
    },
    "confidence": {"high", "medium", "low"},
}

REQUIRED_KEYS = {
    "doc_id", *ENUMS.keys(), "evidence", "confidence_rationale", "uncertainty_notes"
}


PROMPT = r"""
You are pre-coding a conceptual taxonomy for a systematic review of age in NLP
fairness research. Read the supplied paper text. Return a structured proposal
for later human verification. Do not treat your judgement as final.

CORE SEPARATIONS
1. First identify what the paper DOES with age. An audit, stereotype analysis,
   attribute probe, discrimination detector, removal intervention and
   age-sensitive decision are different conceptual cases.
2. Record the paper's own position separately from the practical recommendation
   implied by the taxonomy.
3. Do not force measurement or audit papers into a deployed-system judgement.
   When age is the target or reference needed to measure bias, use the
   measurement/audit codes. In those papers, "risk if removed" means that age
   becomes unavailable to the analysis, not that a deployed system must use age.
4. Use justified_sensitivity only when age affects a substantive task output
   and a defensible rule, mechanism or domain rationale supports that variation.
   Dataset correlation alone is not sufficient.
5. Use potentially_overbroad_invariance when removal is advocated without
   establishing that age is irrelevant throughout the affected task contexts.
6. Quotations must be short, verbatim and traceable to the supplied text. Give
   a section heading and page number when available. Do not invent quotations.
7. If evidence is insufficient, choose the explicit unclear or
   insufficient_evidence option instead of guessing.

CONTROLLED OPTIONS
context_type: clinical; biomedical_nonclinical; general_nlp; education;
employment; social_media; public_policy; other; mixed; unclear.

age_representation_form: exact_or_continuous; threshold; ordered_bands; binary;
life_stage_label; inferred_or_proxy; mixed; unspecified; unclear.

conceptual_case_type: bias_or_disparity_audit;
stereotype_or_representation_analysis; attribute_inference_or_probing;
removal_or_invariance_intervention; age_conditioned_personalisation;
age_relevant_task_or_decision; discrimination_detection; mixed; unclear.

paper_position_on_age: preserve_for_task; preserve_for_measurement_or_audit;
remove_or_suppress; conditionally_use_when_relevant;
compare_or_audit_without_recommendation; detect_or_prevent_discrimination; unclear.

correct_output_relationship: not_applicable_measurement_or_audit;
age_is_target_or_evaluation_reference; should_be_age_invariant;
may_legitimately_vary; must_vary_explicit_rule;
subjective_or_population_conditioned; paper_does_not_specify; unclear.

justification_basis: research_measurement_objective; explicit_task_or_policy_rule;
clinical_or_domain_evidence; subjective_or_population_modeling_rationale;
normative_fairness_or_antidiscrimination_argument;
privacy_or_data_protection_argument; empirical_disparity_or_performance_evidence;
empirical_correlation_only; combined_basis; no_justification; unclear.

age_relevance: target_or_evaluation_reference; directly_task_relevant;
conditionally_relevant; subjective_perspective_or_personalisation;
protected_attribute_for_audit; stereotype_or_identity_target;
private_attribute_to_protect; defensible_proxy; questionable_proxy;
irrelevant_to_correct_output; unclear.

primary_risk_if_preserved: no_clear_preservation_risk;
unjustified_differential_treatment; stereotyping_or_representational_harm;
proxy_discrimination; historical_inequality_reproduction;
privacy_or_attribute_leakage; overpersonalisation_or_age_essentialism; unclear.

primary_risk_if_removed: no_clear_removal_risk;
prevents_bias_measurement_or_audit; prevents_discrimination_detection;
loss_of_task_relevant_information; incorrect_rule_application;
reduced_clinical_or_domain_validity;
loss_of_personalisation_or_perspective_modeling; safety_risk; unclear.

provisional_conceptual_category: measurement_audit_or_detection_use;
justified_sensitivity; conditionally_justified_sensitivity;
insufficiently_justified_sensitivity; justified_invariance;
potentially_overbroad_invariance; privacy_motivated_removal;
contestable_tradeoff; insufficient_evidence.

practical_recommendation: retain_for_audit_or_measurement; preserve_for_task;
conditionally_preserve; mitigate_or_remove; replace_with_more_direct_variable;
separate_audit_from_deployment_use; no_recommendation; unclear.

confidence: high; medium; low.

EVIDENCE
Return 2--6 evidence items. Each item must contain:
- supports: a non-empty list of field names supported by the quotation;
- quote: a short verbatim quotation, preferably under 35 words;
- location: section heading and page number when available;
- interpretation: one sentence explaining the connection without adding facts.
At minimum, evidence must support conceptual_case_type, paper_position_on_age,
correct_output_relationship, provisional_conceptual_category and
practical_recommendation. One quotation may support several fields.

Return valid JSON only, exactly following this schema:
{{
  "doc_id": "{doc_id}",
  "context_type": "general_nlp",
  "age_representation_form": "binary",
  "conceptual_case_type": "bias_or_disparity_audit",
  "paper_position_on_age": "preserve_for_measurement_or_audit",
  "correct_output_relationship": "not_applicable_measurement_or_audit",
  "justification_basis": "research_measurement_objective",
  "age_relevance": "protected_attribute_for_audit",
  "primary_risk_if_preserved": "unjustified_differential_treatment",
  "primary_risk_if_removed": "prevents_bias_measurement_or_audit",
  "provisional_conceptual_category": "measurement_audit_or_detection_use",
  "practical_recommendation": "retain_for_audit_or_measurement",
  "evidence": [
    {{
      "supports": ["conceptual_case_type", "paper_position_on_age"],
      "quote": "short verbatim quotation",
      "location": "Methods, page 4",
      "interpretation": "Brief evidence-grounded explanation."
    }}
  ],
  "confidence": "medium",
  "confidence_rationale": "Why the evidence is or is not decisive.",
  "uncertainty_notes": "Remaining ambiguity, or an empty string."
}}

DOC_ID: {doc_id}

PAPER TEXT:
{text}
"""


def load_original_module():
    spec = importlib.util.spec_from_file_location(
        "conceptual_taxonomy_batch_base", ORIGINAL_SCRIPT
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {ORIGINAL_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.EXTRACTION_PROMPT = PROMPT
    module.REQUIRED_TOP_LEVEL_KEYS = REQUIRED_KEYS

    original_extract_json_object = module.extract_json_object

    def extract_json_object_safely(raw_text: str):
        try:
            return json.loads(raw_text.strip())
        except json.JSONDecodeError:
            return original_extract_json_object(raw_text)

    def load_docs_by_candidate_id(input_dir: Path) -> list[tuple[str, str]]:
        docs: list[tuple[str, str]] = []
        for sub_dir in sorted(path for path in input_dir.iterdir() if path.is_dir()):
            md_files = sorted(sub_dir.rglob("*.md"))
            if len(md_files) != 1:
                raise SystemExit(
                    f"Expected one Markdown file under {sub_dir}; found {len(md_files)}."
                )
            docs.append(
                (
                    sub_dir.name,
                    md_files[0].read_text(encoding="utf-8", errors="replace"),
                )
            )
        return docs

    module.extract_json_object = extract_json_object_safely
    module.load_docs = load_docs_by_candidate_id
    module.validate_result = validate_result
    return module


def validate_result(obj: dict, doc_id: str) -> list[str]:
    problems: list[str] = []
    if not isinstance(obj, dict):
        return ["Top-level result is not a JSON object."]
    missing = REQUIRED_KEYS - obj.keys()
    if missing:
        problems.append(f"Missing required keys: {sorted(missing)}")
    if obj.get("doc_id") != doc_id:
        problems.append(
            f"doc_id mismatch: expected {doc_id!r}, got {obj.get('doc_id')!r}"
        )
    for field, allowed in ENUMS.items():
        value = obj.get(field)
        if value not in allowed:
            problems.append(f"Invalid {field}: {value!r}")
    evidence = obj.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        problems.append("evidence must be a non-empty list")
    else:
        for index, item in enumerate(evidence, start=1):
            if not isinstance(item, dict):
                problems.append(f"evidence[{index}] is not an object")
                continue
            supports = item.get("supports")
            if not isinstance(supports, list) or not supports:
                problems.append(f"evidence[{index}].supports must be a non-empty list")
            elif set(supports) - set(ENUMS):
                problems.append(
                    f"evidence[{index}] contains unknown fields: "
                    f"{sorted(set(supports) - set(ENUMS))}"
                )
            quote = item.get("quote")
            if not isinstance(quote, str) or not quote.strip():
                problems.append(f"evidence[{index}].quote is empty")
            elif len(quote.split()) > 50:
                problems.append(f"evidence[{index}].quote exceeds 50 words")
            if not str(item.get("location", "")).strip():
                problems.append(f"evidence[{index}].location is empty")
    return problems


def prepare_only(module, input_dir: Path, model: str, output: Path, limit: int | None):
    docs = module.load_docs(input_dir)
    if limit is not None:
        docs = docs[:limit]
    if not docs:
        raise SystemExit(f"No staged Markdown files found in {input_dir}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(module.build_batch_input_jsonl(docs, model), encoding="utf-8")
    print(f"Prepared {len(docs)} requests at {output}")
    print(f"Size: {output.stat().st_size / (1024 * 1024):.2f} MB")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["prepare", "submit", "status", "collect", "run"]
    )
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--batch-input-file", type=Path, default=DEFAULT_BATCH_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--poll-interval", type=float, default=60)
    parser.add_argument("--timeout", type=float, default=24 * 60 * 60)
    args = parser.parse_args()

    DEFAULT_BATCH_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    module = load_original_module()

    if args.command == "prepare":
        prepare_only(
            module, args.input_dir, args.model, args.batch_input_file, args.limit
        )
        return

    forwarded = [str(ORIGINAL_SCRIPT), args.command]
    if args.command in {"submit", "run"}:
        if not args.input_dir.is_dir():
            raise SystemExit(
                f"Staged input not found: {args.input_dir}. Run 01_stage_corpus.py."
            )
        forwarded += [
            "--input-dir", str(args.input_dir),
            "--model", args.model,
            "--state", str(args.state),
            "--batch-input-file", str(args.batch_input_file),
        ]
        if args.limit is not None:
            forwarded += ["--limit", str(args.limit)]
    else:
        forwarded += ["--state", str(args.state)]
    if args.command in {"collect", "run"}:
        forwarded += ["--output", str(args.output)]
    if args.command == "run":
        forwarded += [
            "--poll-interval", str(args.poll_interval),
            "--timeout", str(args.timeout),
        ]

    sys.argv = forwarded
    module.main()


if __name__ == "__main__":
    main()
