# Model-assisted conceptual taxonomy pipeline

This pipeline pre-codes the frozen 311-paper age corpus using the revised
conceptual taxonomy. It is isolated from the age352 operationalisation
pipeline and does not modify the external-annotator workbooks.

The model output is a proposal. Human verification remains the final coding
decision. The pipeline preserves human entries whenever the verification
workbook is regenerated.

## Why this can run before external feedback

The inputs are the frozen 311-paper corpus, its existing operationalisation
labels and the revised conceptual codebook. External screening feedback tests
other parts of the review and can be incorporated later without changing this
batch. If later feedback excludes a paper from the frozen corpus, remove it
only in a documented final reconciliation step rather than silently changing
this run.

## 1. Stage the corpus

From the project root:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/01_stage_corpus.py
```

This creates 311 read-only symlinks and a manifest under
`code_data_wider/conceptual_taxonomy_pipeline/work/`.

## 2. Prepare and inspect the Batch API input

This does not upload anything:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/02_conceptual_taxonomy_batch.py prepare
```

Optional one-paper preparation check:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/02_conceptual_taxonomy_batch.py prepare \
  --limit 1 \
  --batch-input-file code_data_wider/conceptual_taxonomy_pipeline/batch/smoke_test_input.jsonl
```

## 3. Submit the full batch

Set the API key without printing it:

```bash
export OPENAI_API_KEY="YOUR_KEY_HERE"
```

Submit all 311 papers:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/02_conceptual_taxonomy_batch.py submit
```

Check status:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/02_conceptual_taxonomy_batch.py status
```

When the status is `completed`, collect:

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/02_conceptual_taxonomy_batch.py collect
```

The default model is `gpt-5.5-2026-04-23`, matching the later age352
operationalisation extraction.

## 4. Verify quotations and flag inconsistent coding

```bash
/opt/miniconda3/envs/reason/bin/python \
  code_data_wider/conceptual_taxonomy_pipeline/03_normalise_and_flag.py
```

The script checks that quotations occur verbatim in the stored Markdown,
checks required evidential coverage, and flags logically inconsistent code
combinations. It assigns one of three review priorities:

- `full_text_priority`: low confidence, warning, or a conceptually central
  sensitivity/invariance judgement;
- `standard_review`: medium-confidence records without another priority flag;
- `rapid_verification`: high-confidence, internally consistent records with
  traceable evidence.

## 5. Build or refresh the verification workbook

```bash
[LOCAL_PATH_REMOVED]
  code_data_wider/conceptual_taxonomy_pipeline/04_build_verification_workbook.mjs
```

The workbook is written to:

```text
outputs/conceptual_taxonomy_automation_2026-11-24/conceptual_taxonomy_verification.xlsx
```

Blue columns contain model proposals. Yellow columns are for human review and
correction. Grey columns calculate the final coding by using a correction when
one is supplied and otherwise retaining the model value.

Re-running the builder after model collection preserves human entries already
present in the workbook.

## 6. Human verification

Review in this order:

1. `full_text_priority`;
2. `standard_review`;
3. `rapid_verification`.

For each row:

1. Confirm the quotation in the paper.
2. Select `overall_agreement` and `evidence_verified`.
3. Enter only genuinely changed codes in the `corrected_*` columns.
4. Add corrected evidence only where the supplied quotation is inadequate.
5. Record confidence and any decision-relevant note.
6. Set `review_status` to `complete` or `needs_discussion`.

## 7. Freeze verified results

After all 311 rows are marked `complete`:

```bash
[LOCAL_PATH_REMOVED]
  code_data_wider/conceptual_taxonomy_pipeline/05_export_verified_results.mjs
```

The exporter refuses to freeze incomplete rows. It writes the final JSON and
CSV under `code_data_wider/conceptual_taxonomy_pipeline/results/`.

## Reporting boundary

Describe the procedure as LLM-assisted full-text pre-coding followed by human
verification and correction. Do not describe the model proposals as human
annotations or final ground truth. Report the model, prompt/codebook version,
number of records automatically coded, number manually verified, correction
rate, and disagreement/adjudication procedure.
