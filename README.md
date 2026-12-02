# Supplementary materials

This archive accompanies **Should NLP Models Ignore Age? Evidence from a
Systematic Review and Clinical Eligibility Experiment**.

It contains the review protocol, model prompts, compact screening decisions,
final analytical corpora, human-validation evidence, age-operationalisation
and conceptual-taxonomy outputs, the ACL-only sensitivity analysis, and the
processed data, predictions, validation records, and code for the CHIA
eligibility and counterfactual experiments.

## Start here

- `DATA_DICTIONARY.md` explains the main analytical files and fields.
- `REPRODUCIBILITY.md` maps each reported analysis to its input and script.
- `FILE_MANIFEST.csv` gives a SHA-256 checksum for every distributed file.
- `LICENSES_AND_REUSE.md` records reuse boundaries and third-party licences.

## Directory map

| Directory | Contents |
|---|---|
| `01_review_protocol` | Eligibility protocol, screening prompts, PRISMA-ScR audit and flow diagram. |
| `02_search_and_screening` | Search scripts, screening counts, deduplication audits and the compact 58,604-record decision ledger. |
| `03_final_corpora` | Final 1,710-paper wider-corpus coding, 311-paper age-operationalisation corpus and correction records. |
| `04_human_validation` | Pseudonymised annotator judgements, completed adjudication workbook, corrections and final validation report. |
| `05_age_operationalisation` | Operationalisation summaries, exclusions and manuscript table source. |
| `06_conceptual_taxonomy` | Final conceptual coding, category summary and completed validation sample. |
| `07_acl_sensitivity` | ACL Anthology-only sensitivity results and comparison with the full corpus. |
| `08_chia_experiment` | Parser validation, frozen eligibility dataset, predictions, statistical results and manual checks. |
| `09_counterfactual_analysis` | Rule-aware age-swap pairs, metrics, comparisons and figure. |
| `10_figures_and_tables` | Final clinical figures used by the manuscript. |
| `11_code` | Analysis code snapshots and environment requirements. |

## Deliberate exclusions

The archive does **not** redistribute article PDFs or extracted article
full text, individual consent/administrative records, API credentials, raw API
batch payloads, large model weights, cached representations, or temporary
files. Short evidence excerpts retained in coding and validation files are
included only to make the reported decisions auditable.

The compact screening ledger omits abstracts and model rationales to avoid
redistributing unnecessary source text. It retains the record identifier,
title, model decisions, arbitration status and final screening decision.

## Frozen analysis populations

- Initial title/abstract pool: **58,604 records**.
- Final wider analytical corpus: **1,710 papers**.
- Axis-specified denominator: **1,582 papers**.
- Initially age-tested candidate set: **352 papers**.
- Final substantive age-operationalisation corpus: **311 papers**.
- CHIA eligibility dataset: **7,372 examples from 388 rules in 369 trials**.

These are analysis-ready supplementary files, not a substitute for the
definitions, limitations and interpretation in the paper.
