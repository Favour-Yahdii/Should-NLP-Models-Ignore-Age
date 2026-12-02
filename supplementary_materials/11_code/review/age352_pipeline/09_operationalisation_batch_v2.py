#!/usr/bin/env python3
"""Run the revised age-operationalisation extraction over all 352 candidates.

Version 2 uses the first 50 human-reviewed records as a development set to
clarify the eligibility gate and primary/secondary-role rules. It writes to
new batch and result paths and never overwrites the version-1 extraction.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
BASE_WRAPPER = PIPELINE_DIR / "04_operationalisation_batch.py"
DEFAULT_INPUT_DIR = PIPELINE_DIR / "work/all_352_full_texts"
DEFAULT_BATCH_DIR = PIPELINE_DIR / "batch_v2"
DEFAULT_RESULTS_DIR = PIPELINE_DIR / "results_v2"
DEFAULT_STATE = DEFAULT_BATCH_DIR / "age352_operationalisation_v2_state.json"
DEFAULT_BATCH_INPUT = DEFAULT_BATCH_DIR / "age352_operationalisation_v2_input.jsonl"
DEFAULT_OUTPUT = DEFAULT_RESULTS_DIR / "age352_operationalisation_v2_raw.json"
DEFAULT_MODEL = "gpt-5.5-2026-04-23"


V2_RULES = r"""
MANDATORY ELIGIBILITY GATE
Before coding age, determine whether the paper belongs in the wider NLP
fairness corpus. Add these two fields to the JSON output:
- "wider_corpus_eligibility": "eligible" or "exclude_out_of_scope"
- "wider_corpus_exclusion_reason": one of "not_nlp_fairness",
  "non_text_primary_modality", "structured_or_non_language_task",
  "ineligible_publication", "other", or null when eligible.

Code eligible only when BOTH are true:
1. The paper substantively investigates fairness, demographic bias,
   stereotyping, disparity, or mitigation in an NLP model, text dataset,
   language representation, benchmark, evaluation, or language-technology
   application.
2. Text or natural language is the primary evaluated modality, or an NLP/text
   component is independently substantive to the fairness contribution.

Exclude when the primary object of study is any of the following, even if an
LLM supplies prompts, captions, labels, or auxiliary text:
- images, image generation, computer vision, VQA, CLIP, vision-language models,
  LVLMs, video, or visual encoders;
- speech, voice, audio, or acoustic bias;
- structured/tabular EHR risk prediction without a substantive NLP-fairness
  analysis;
- SQL/code generation or database outputs rather than natural-language model
  behaviour;
- multi-agent social dynamics when language/text behaviour is not itself the
  substantive fairness object; or
- a predictive/clinical study that uses age but does not investigate fairness
  or demographic bias in NLP.

For an out-of-scope paper:
- set age_primary_operationalisation to "unclear";
- set age_secondary_operationalisations to [];
- set fairness_logic to ["not_applicable"];
- set coding_decision to "exclude_no_age_operationalisation";
- provide short evidence supporting the exclusion; and
- do not force an age operationalisation merely because age appears in a
  table, benchmark, dataset, or model input.

PRIMARY ROLE DECISION RULE
For eligible papers, the primary role is the single category that best
describes the paper's MAIN EMPIRICAL OR METHODOLOGICAL OPERATION ON AGE--the
operation driving its methods, central results, or principal contribution.
Do not default to protected_fairness_attribute simply because age is called a
demographic, sensitive, or protected attribute.

Apply these distinctions:
- If the paper compares performance, errors, harms, alignment, or fairness
  metrics across age groups, use group_fairness_evaluation_variable as primary.
  Protected-attribute framing may be secondary.
- If the paper measures age stereotypes, semantic associations, sentiment,
  toxicity, representational associations, or ageist generations, use
  stereotype_or_association_target as primary.
- If the paper explicitly removes, neutralises, suppresses, obfuscates, or
  makes age information unrecoverable, use invariance_or_removal_target as
  primary, even if stereotype or group metrics evaluate the intervention.
- If age legitimately determines, predicts, or changes the correct task output
  or interpretation, use substantive_predictive_variable as primary.
- If age defines personas, prompts, task variants, sampling strata, or
  populations, but the paper does not primarily compare fairness/performance
  across age groups, use task_stratification_variable as primary.
- Use protected_fairness_attribute as primary only when protected status,
  discrimination, unequal treatment, or normative fairness treatment is the
  paper's principal operation on age and no more specific category above
  characterises the main method/results.
- Use descriptive_only or mentioned_without_operational_role only when no
  substantive age analysis exists; in that case coding_decision must not be
  include_age_operationalisation.

SECONDARY ROLE RULE
Assign a secondary role only when it is independently operationalised and
supported by explicit methods or results. Normative language alone does not
create an additional empirical role. Do not list every category that can be
inferred from the paper, do not repeat the primary role, and do not use
descriptive_only merely because a paper also reports sample demographics.

DECISION EXAMPLES
- Age-stratified accuracy or error comparison: primary =
  group_fairness_evaluation_variable; protected framing may be secondary.
- An age-debiasing/neutralisation method evaluated with stereotype scores:
  primary = invariance_or_removal_target; stereotype may be secondary.
- Demographic personas used to generate different synthetic populations,
  without a group-fairness comparison: primary = task_stratification_variable.
- Age used because it legitimately changes eligibility, risk, diagnosis, or
  another correct output: primary = substantive_predictive_variable.
- Ageist word associations or generations: primary =
  stereotype_or_association_target.

Use only these canonical fairness_logic values:
- invariance_or_removal
- equalised_or_comparable_group_performance
- preservation_or_use_of_task_relevant_age_information
- descriptive_only
- not_applicable
- unclear
"""


def load_base_wrapper():
    spec = importlib.util.spec_from_file_location("age352_v1_wrapper", BASE_WRAPPER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {BASE_WRAPPER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_extraction_module():
    wrapper = load_base_wrapper()
    module = wrapper.load_original_module()
    marker = "\nINSTRUCTIONS\n"
    if marker not in module.EXTRACTION_PROMPT:
        raise RuntimeError("Could not locate prompt insertion point for v2 rules.")
    module.EXTRACTION_PROMPT = module.EXTRACTION_PROMPT.replace(
        marker, f"\n{V2_RULES}\nINSTRUCTIONS\n", 1
    )
    return module


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["submit", "status", "collect", "run"])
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

    forwarded = [str(BASE_WRAPPER), args.command]
    if args.command in {"submit", "run"}:
        if not args.input_dir.is_dir():
            raise SystemExit(
                f"Input staging directory not found: {args.input_dir}. "
                "Run 02_stage_all_candidates.py first."
            )
        forwarded += [
            "--input-dir", str(args.input_dir),
            "--model", args.model,
            "--state", str(args.state),
            "--batch-input-file", str(args.batch_input_file),
        ]
        if args.limit is not None:
            forwarded += ["--limit", str(args.limit)]
    elif args.command in {"status", "collect"}:
        forwarded += ["--state", str(args.state)]

    if args.command in {"collect", "run"}:
        forwarded += ["--output", str(args.output)]
    if args.command == "run":
        forwarded += [
            "--poll-interval", str(args.poll_interval),
            "--timeout", str(args.timeout),
        ]

    module = load_extraction_module()
    sys.argv = forwarded
    module.main()

    if args.command in {"collect", "run"} and args.output.is_file():
        results = json.loads(args.output.read_text(encoding="utf-8"))
        error_path = args.output.with_suffix(args.output.suffix + ".errors.json")
        if len(results) == 352 and error_path.is_file():
            resolved_path = args.output.with_suffix(
                args.output.suffix + ".errors.resolved.json"
            )
            if not resolved_path.exists():
                error_path.rename(resolved_path)
                print(f"Archived resolved local parse errors to {resolved_path}")


if __name__ == "__main__":
    main()
