# Data dictionary

## Review files

### `02_search_and_screening/screening_decisions_58604.csv.gz`

One row per retrieved record.

| Field | Meaning |
|---|---|
| `record_id` | Stable composite identifier, `source:source_index`. |
| `source` | Source partition used in the screening pipeline. |
| `source_index` | Row number within the source partition. |
| `title` | Record title. |
| `gpt_decision` | Initial GPT screening decision. |
| `gemma_decision` | Independent Gemma screening decision. |
| `needs_arbitration` | Whether the initial decisions required arbitration. |
| `model_c_decision` | Arbitrator decision, when applicable. |
| `final_decision` | Final automated screening decision before later full-text and human stages. |
| `final_decision_basis` | Route by which the final screening decision was assigned. |

Decision labels are `include`, `exclude`, `maybe`, and
`include_for_background_literature_only` where applicable.

### `03_final_corpora/wider_corpus_axis_coding_1710.csv.gz`

One row per final wider-corpus paper. `mentioned` means that the demographic
axis was explicitly named, or an unambiguous group term was used in substantive
paper content. `tested` means that the axis was used in data, methods,
evaluation or results to analyse bias/fairness, compare subgroups, assess
stereotypes or mitigation, evaluate model behaviour, or determine a
task-relevant demographic effect.

Boolean fields record mention and testing for age, race/ethnicity and
gender/sex. `other_axes_mentioned` is a pipe-separated list.
`latent_age_candidate` records the model flag that usable age information was
available but age was not tested as a bias dimension; this flag is not a
human-corrected census.

### `03_final_corpora/age_operationalisation_corpus_311.csv`

One row per paper retained after full-text operationalisation assessment.
Important fields include:

- `final_primary_operationalisation`: the single category that best describes
  the paper's main substantive treatment of age.
- `final_secondary_operationalisations`: additional substantively supported
  roles; multi-label.
- `final_decision_source`: model or human-review stage supplying the frozen
  decision.
- `age_used_in_model_or_task`, `age_used_as_evaluation_subgroup`, and
  `age_used_as_dataset_or_sample_descriptor`: non-exclusive descriptive flags.
- `evidence`: category-linked quotations and locations used for audit.

### `04_human_validation`

`full_text_annotations_long.json` and `exclusion_annotations_long.json` contain
pseudonymised reviewer-level judgements. The completed workbook shows the
cases requiring adjudication and the final decisions. The final report and
summary contain denominators, agreement results and resolved corrections.

### `06_conceptual_taxonomy/conceptual_taxonomy_final_311.csv`

One row per final age-operationalisation paper. Core fields describe the
context, representation of age, conceptual case, relationship between age and
the correct output, justification basis, risks of retaining/removing age,
provisional conceptual category and practical recommendation. The model-coded
corpus is paired with a completed 60-paper human validation sample and its
validation summary; do not interpret every row as independently human-coded.

## CHIA experiment files

### `08_chia_experiment/data/all_examples.csv.gz`

The frozen controlled eligibility dataset. Each rule was paired with the same
19 candidate ages. Key fields identify the trial and rule, criterion type,
criterion text, candidate age, age group, deterministic eligibility label and
rendered text conditions.

For inclusion criteria, a satisfied age rule produces an eligible label. For
exclusion criteria, a satisfied rule produces an ineligible label. Trials are
kept entirely within one train/validation/test split.

### `08_chia_experiment/results/ensemble_test_predictions.csv`

Three-seed ensemble predictions for the original, INLP, rank-matched random,
rank-matched shuffled-label, no-age and age-only conditions. Metric summaries
are in `ensemble_metrics.csv`; paired estimates and adjusted significance
tests are in `paired_comparisons.csv`.

### `09_counterfactual_analysis/counterfactual_pairs.csv.gz`

Within-rule pairs created by changing candidate age while holding the
criterion fixed. Pairs are separated into label-preserving and label-changing
swaps. This supports rule-aware analysis: invariance is desirable only when
the deterministic eligibility label is unchanged, while a prediction change
is required when crossing an age boundary changes the label.
