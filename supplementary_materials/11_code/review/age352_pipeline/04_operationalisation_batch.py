#!/usr/bin/env python3
"""Run the age-operationalisation Batch API in the isolated age352 workspace.

This wrapper reuses the tested request/collection implementation from the
original 85-paper script while overriding only the coding prompt and all file
paths. The existing batch state and result files are never read or overwritten.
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
DEFAULT_INPUT_DIR = PIPELINE_DIR / "work/all_352_full_texts"
DEFAULT_BATCH_DIR = PIPELINE_DIR / "batch"
DEFAULT_RESULTS_DIR = PIPELINE_DIR / "results"
DEFAULT_STATE = DEFAULT_BATCH_DIR / "age352_operationalisation_state.json"
DEFAULT_BATCH_INPUT = DEFAULT_BATCH_DIR / "age352_operationalisation_input.jsonl"
DEFAULT_OUTPUT = DEFAULT_RESULTS_DIR / "age352_operationalisation_raw.json"
DEFAULT_MODEL = "gpt-5.5-2026-04-23"


PROMPT_ADDITION = """
PRIMARY AND SECONDARY ROLES
- The primary operationalisation is the single category that best captures
  the paper's main substantive treatment of age within its design, analysis,
  evaluation, model/task, or contribution. It need not be the paper's overall
  topic, but it must be the principal way age functions in the study.
- Secondary operationalisations are additional categories materially and
  explicitly supported by the paper but not selected as the primary role.
- Never repeat the primary category in the secondary list.

CODING DECISION
Use exactly one of:
- include_age_operationalisation: age has a substantive analytical, task,
  modelling, evaluation, mitigation, theoretical, or interpretive role.
- include_age_mention_only: age is present but has no substantive operational
  role in the study.
- exclude_no_age_operationalisation: an alleged age test is unsupported, or
  age is only descriptive, incidental, or an unrelated statistical control.
- exclude_no_age: the supplied paper contains no relevant age material.
"""


def load_original_module():
    spec = importlib.util.spec_from_file_location(
        "age352_original_operationalisation", ORIGINAL_SCRIPT
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {ORIGINAL_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    marker = "\nINSTRUCTIONS\n"
    if marker not in module.EXTRACTION_PROMPT:
        raise RuntimeError("Could not locate the prompt insertion point.")
    module.EXTRACTION_PROMPT = module.EXTRACTION_PROMPT.replace(
        marker, f"\n{PROMPT_ADDITION}\nINSTRUCTIONS\n", 1
    )

    # The original permissive parser searches for any triple-backtick block
    # before attempting to parse the complete response. A valid JSON string can
    # itself contain backticks (for example, an evidence quote containing a
    # prompt template), causing that inner text to be mistaken for an outer
    # JSON fence. Always try the complete response as JSON first, and use the
    # original fence/junk recovery only when direct parsing genuinely fails.
    original_extract_json_object = module.extract_json_object

    def extract_json_object_safely(raw_text: str):
        try:
            return json.loads(raw_text.strip())
        except json.JSONDecodeError:
            return original_extract_json_object(raw_text)

    module.extract_json_object = extract_json_object_safely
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

    forwarded = [str(ORIGINAL_SCRIPT), args.command]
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

    module = load_original_module()
    sys.argv = forwarded
    module.main()

    # A successful recollection can follow an earlier local parsing failure.
    # Preserve, but clearly archive, the now-resolved error file so it cannot be
    # mistaken for an outstanding Batch API failure.
    if args.command in {"collect", "run"} and args.output.is_file():
        results = json.loads(args.output.read_text(encoding="utf-8"))
        error_path = args.output.with_suffix(args.output.suffix + ".errors.json")
        if len(results) == 352 and error_path.is_file():
            resolved_path = args.output.with_suffix(
                args.output.suffix + ".errors.resolved.json"
            )
            if resolved_path.exists():
                raise SystemExit(
                    f"Recollection succeeded, but resolved-error archive already "
                    f"exists: {resolved_path}"
                )
            error_path.rename(resolved_path)
            print(f"Archived resolved local parse error to {resolved_path}")


if __name__ == "__main__":
    main()
