# Reproducibility map

Run commands from the extracted `supplementary_materials` directory. The code
is a frozen analysis snapshot; scripts that access external corpora or APIs
require users to supply their own lawful source files, credentials and paths.

## Environment

The clinical environment is specified in `11_code/chia/requirements.txt`.
Review-pipeline requirements are in `11_code/review/requirements.txt`.

The clinical experiment used
`microsoft/BiomedNLP-BiomedBERT-base-uncased-abstract-fulltext` with seeds 13,
42 and 97. See `11_code/chia/AGE_INVARIANCE_EXPERIMENT_GUIDE.md` for the model,
training, representation extraction, INLP and statistical-analysis procedure.

## Reproduce reported review statistics

1. Use `03_final_corpora/wider_corpus_axis_coding_1710.csv.gz` as the frozen
   wider corpus.
2. The exact reported cross-axis output is
   `03_final_corpora/final_axis_analysis.json`.
3. The scripts used to apply human corrections and calculate the outputs are
   in `11_code/review/reporting/`.
4. The 311-paper operationalisation output is
   `03_final_corpora/age_operationalisation_corpus_311.csv`; its frozen summary
   and table source are in `05_age_operationalisation/`.
5. The ACL-only sensitivity comparison and its exact table source are in
   `07_acl_sensitivity/`.

The 58,604-row screening ledger is supplied for audit. Re-running the original
LLM screening requires the prompts in `01_review_protocol`, source metadata,
the named model versions and separate API access. Results may vary if model
providers no longer expose the frozen versions.

## Reproduce the CHIA experiment

The full procedure and commands are documented in
`11_code/chia/AGE_INVARIANCE_EXPERIMENT_GUIDE.md`. The distributed processed
dataset is in `08_chia_experiment/data/`, so the downstream experiment does not
require rebuilding the parser output.

Pipeline scripts:

1. `01_audit_chia_age_rules.py`: detect and parse age rules.
2. `02_summarise_age_rule_validation.py`: quantify the independent parser
   validation.
3. `03_build_eligibility_dataset.py`: generate the frozen age-grid dataset.
4. `04_train_eligibility_encoder.py`: train the intact-age BiomedBERT encoder.
5. `05_extract_representations.py`: extract the full, no-age and age-only
   representations.
6. `06_run_inlp_experiment.py`: apply INLP and rank-matched controls and retrain
   the eligibility classifiers.
7. `07_analyse_inlp_results.py`: ensemble seeds, bootstrap by trial and run
   paired tests.
8. `08_generate_reporting_outputs.py`: generate tables and subgroup outputs.
9. `09_analyse_counterfactual_age_pairs.py`: run the rule-aware age-swap
   analysis.

Model weights and cached representation matrices are intentionally excluded.
The distributed seed-level predictions, ensemble predictions, projection
histories, summaries and processed datasets are sufficient to audit the
reported calculations without redistributing large checkpoints.

## Integrity

Verify any file with the SHA-256 value in `FILE_MANIFEST.csv`. The manifest is
regenerated after all files are sanitised and immediately before the ZIP is
created.
