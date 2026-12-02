# CHIA rule-aware counterfactual age-swap analysis

This analysis reuses the frozen three-seed ensemble predictions. It does not
retrain BiomedBERT or modify the completed INLP experiment.

## Research question

Does an unconditional counterfactual-invariance metric conflate clinically
appropriate age sensitivity with bias when age changes the correct eligibility
decision?

For every held-out age rule, the analysis constructs all 171 pairs among the
19 candidate ages. A pair is:

- **label-preserving** when both ages have the same gold eligibility label;
- **label-changing** when the ages fall on opposite sides of the rule boundary.

The frozen test set contains 60 rules, producing 10,260 within-rule pairs. All
confidence intervals and paired comparisons cluster by the 56 source trials.

## Run

From the project root:

```bash
/opt/miniconda3/envs/reason/bin/python \
  clin_eligibility/scripts/09_analyse_counterfactual_age_pairs.py
```

The defaults use:

```text
clin_eligibility/outputs/07_analysis/ensemble_test_predictions.csv
clin_eligibility/outputs/03_eligibility_dataset/test.csv.gz
```

For a quick development check before the final 10,000-replicate run:

```bash
/opt/miniconda3/envs/reason/bin/python \
  clin_eligibility/scripts/09_analyse_counterfactual_age_pairs.py \
  --bootstrap-replicates 500 \
  --permutation-replicates 500
```

## Outputs

Results are isolated under:

```text
clin_eligibility/outputs/10_counterfactual_analysis/
```

The main files are:

- `counterfactual_metrics.csv`: estimates and trial-cluster bootstrap intervals;
- `counterfactual_comparisons.csv`: paired original-versus-control comparisons;
- `counterfactual_pairs.csv.gz`: complete auditable pair-level data;
- `counterfactual_results_table.tex`: manuscript-ready table;
- `chia_counterfactual_results.png` and `.pdf`: two-panel figure;
- `manuscript_methods_paragraph.txt`: draft methods text;
- `manuscript_results_paragraph.txt`: draft results text;
- `counterfactual_analysis_manifest.json`: inputs, counts, seeds, and metric definitions.

## Interpretation

`naive_invariance` counts every unchanged prediction as desirable without
checking whether the eligibility label should change. It is therefore not a
fairness measure for this task by itself.

The primary rule-aware measures are:

- `appropriate_invariance`: unchanged predictions on label-preserving swaps;
- `directionally_correct_change`: correctly directed prediction changes on
  label-changing swaps;
- `strict_pair_accuracy`: both counterfactual endpoints receive the correct
  eligibility label.

`rule_aware_relation_fidelity` is retained as a secondary diagnostic of whether
the prediction changes exactly when the stated rule requires a change. It does
not by itself establish that a change occurred in the correct direction, so it
is not used as the table's overall fidelity measure.

The final run uses 10,000 source-trial-cluster bootstrap replicates. Paired
original-versus-control comparisons use 10,000 trial-level sign-flip
replicates, with Holm adjustment across the five comparisons within each
metric.

The analysis demonstrates rule fidelity under controlled counterfactual age
changes. It does not establish that the underlying clinical-trial age cutoff is
ethically justified or estimate real-world recruitment harm.
