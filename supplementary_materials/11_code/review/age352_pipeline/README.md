# Age-tested candidate operationalisation pipeline

This pipeline treats the 352 wider-corpus papers coded as testing age as a
full-text **candidate pool**. It mirrors the model-based full-text coding used
for the earlier 85-paper analysis, while isolating every new input, batch-state,
raw-result, normalised-result, and table file from the original pipeline.

The earlier 85 papers were not manually screened at full text. Accordingly,
the main workflow runs the operationalisation extraction across all 352 papers
first. Human validation should be performed afterwards against the extracted
decisions, roles, evidence spans, and locations.

## Main workflow

### 1. Freeze the 352 candidates

```bash
python code_data_wider/age352_pipeline/01_prepare_candidates.py
```

This writes the isolated candidate manifests under
`code_data_wider/age352_pipeline/data/`.

### 2. Stage the 352 full texts

```bash
python code_data_wider/age352_pipeline/02_stage_all_candidates.py
```

This creates 352 read-only symlinks under:

```text
code_data_wider/age352_pipeline/work/all_352_full_texts/
```

It does not copy, move, or modify the source Markdown files.

### 3. Submit the operationalisation batch

Activate the Python environment used for the earlier extraction, then set the
API key without printing it:

```bash
export OPENAI_API_KEY="YOUR_KEY_HERE"
```

Submit:

```bash
python code_data_wider/age352_pipeline/04_operationalisation_batch.py submit
```

Check the status:

```bash
python code_data_wider/age352_pipeline/04_operationalisation_batch.py status
```

When the status is `completed`, collect the output:

```bash
python code_data_wider/age352_pipeline/04_operationalisation_batch.py collect
```

The new files are isolated at:

```text
code_data_wider/age352_pipeline/batch/age352_operationalisation_state.json
code_data_wider/age352_pipeline/batch/age352_operationalisation_input.jsonl
code_data_wider/age352_pipeline/results/age352_operationalisation_raw.json
```

If a batch expires after completing most requests, preserve the partial output
and generate a missing-only retry rather than resubmitting all 352 papers.

### 4. Normalise and analyse the 352 outputs

```bash
python code_data_wider/age352_pipeline/05_analyse_operationalisations.py
```

This writes:

- `results/age352_operationalisation_normalized.json`
- `results/age352_operationalisation_summary.json`
- `results/age352_operationalisation_summary.txt`
- `results/age352_operationalisation_roles_table.tex`

The substantive age-focused denominator is the number assigned
`include_age_operationalisation`, not automatically 352. Primary-role counts
are mutually exclusive; secondary roles are multi-label.

## Human validation after extraction

The existing `02_build_screening_workbook.mjs` and
`03_apply_screening.py` implement an optional full human screen of every
candidate. They are not part of the model-first workflow above. Once the new
extraction is collected, a separate validation workbook should instead be
generated from the model outputs so reviewers can assess:

- the coding decision;
- the primary and secondary operationalisations;
- the evidence span and location; and
- any corrected decision, role, evidence, or notes.

## Isolation from the earlier 85-paper analysis

The new pipeline does not use or overwrite the original 85-paper input folder,
Batch API state, raw results, normalised results, or LaTeX table. The 85-paper
analysis should be retained as a historical/development result until the new
352-candidate extraction and its human validation are complete.
