# Chia age-invariance experiment: guidebook and codebook

## 1. Research question

This is a controlled stress test of the assumption that a protected attribute should be removed from an NLP representation.

The task asks whether a candidate satisfies an explicit clinical-trial age criterion. The correct answer necessarily depends on the candidate's age. We train a model on intact criterion--candidate pairs, then use iterative nullspace projection (INLP) to remove linearly decodable age-group information and measure the loss of eligibility utility.

The experiment does **not** estimate real-world recruitment accuracy or clinical harm. It tests a narrower mechanistic claim:

> When age is required to determine the correct output, does representation-level age erasure remove task-relevant information?

## 2. Conditions

| Condition | Purpose |
|---|---|
| Original | Intact representation and primary baseline. |
| INLP | Removes directions that linearly predict candidate age group. |
| Random projection | Removes the same number of arbitrary dimensions as INLP. |
| Shuffled-label projection | Runs the same procedure using shuffled age labels. |
| No age | Replaces the candidate's age with “age is withheld”; descriptive ablation. |
| Age only | Withholds the criterion and tests whether age alone predicts labels through dataset imbalance. |

The primary comparison is **original versus INLP**. The rank-matched controls show whether any decline is specifically associated with removing age directions rather than merely reducing representation rank.

## 3. Files

```text
clin_eligibility/
├── AGE_INVARIANCE_EXPERIMENT_GUIDE.md
├── requirements_age_invariance.txt
├── run_chia_experiment_hpc.sh
├── data/chia_hf_repo/extracted/with_scope/
├── scripts/
│   ├── chia_age_utils.py
│   ├── model_utils.py
│   ├── 01_audit_chia_age_rules.py
│   ├── 02_summarise_age_rule_validation.py
│   ├── 03_build_eligibility_dataset.py
│   ├── 04_train_eligibility_encoder.py
│   ├── 05_extract_representations.py
│   ├── 06_run_inlp_experiment.py
│   └── 07_analyse_inlp_results.py
└── outputs/
```

Run commands from `clin_eligibility` unless stated otherwise.

## 4. Environment

### M5 Mac

```bash
cd "[LOCAL_PATH_REMOVED]"
source /opt/miniconda3/bin/activate reason
python -m pip install -r requirements_age_invariance.txt
```

Check acceleration:

```bash
python - <<'PY'
import torch
print("PyTorch:", torch.__version__)
print("MPS available:", torch.backends.mps.is_available())
PY
```

### HPC

Reuse the existing environment rather than creating a virtual environment inside a batch job:

```bash
source [LOCAL_PATH_REMOVED]
python -m pip install -r requirements_age_invariance.txt
```

## 5. Automated age-rule audit

Run:

```bash
python scripts/01_audit_chia_age_rules.py
```

The script reads every paired Chia `.txt` and `.ann` file, uses linked Chia annotations where available, searches for explicit participant-age expressions in years, converts supported expressions into bounds, flags ambiguous expressions and draws a stratified random sample of 50 parsed rules.

Current provisional audit totals are:

- 2,000 source text files;
- 873 candidate age-related lines;
- 389 automatically parsed year-based rules after parser refinement;
- 370 unique trials among revised parsed rules;
- 437 ambiguous expressions retained but excluded by default;
- 47 expressions in months, weeks or days excluded from the years-only primary experiment.

Regenerate these figures after parser changes or manual corrections.

Outputs:

```text
outputs/01_age_rule_audit_v2/chia_age_rule_audit.csv
outputs/01_age_rule_audit_v2/chia_age_rule_validation.xlsx
outputs/01_age_rule_audit_v2/audit_summary.json
```

## 6. Manual validation codebook

Open `outputs/01_age_rule_audit_v2/chia_age_rule_validation.xlsx` and complete the `validation_sample` sheet. This is the independent validation sample for the refined parser. The initial sample obtained 41/50 correct and was used only to identify and correct parser failure patterns; it is not the final reported validation.

### `human_parser_correct`

Enter `yes` only if all of the following are true:

1. The rule concerns the potential participant's chronological age—not disease duration, time since treatment, disease-onset age, gestational age or another person's age.
2. The extracted minimum is correct or correctly blank.
3. The extracted maximum is correct or correctly blank.
4. Inclusive versus strict operators are correct:
   - `at least 18`, `18 or older`, `>=18` → minimum 18, inclusive;
   - `older than 18`, `>18` → minimum 18, strict;
   - `at most 65`, `65 or younger`, `<=65` → maximum 65, inclusive;
   - `younger than 65`, `<65` → maximum 65, strict.
5. The line expresses one interval. “Under 10 or over 55” is not one interval.
6. The unit is years.

Enter `no` if any condition fails.

### `human_error_type`

| Code | Meaning |
|---|---|
| `false_age` | Not the candidate participant's chronological age. |
| `wrong_bound` | A numerical bound is wrong. |
| `wrong_operator` | Inclusive/strict or lower/upper interpretation is wrong. |
| `multiple_rules` | Multiple disjoint or subgroup-specific rules occur. |
| `other` | Explain in `manual_notes`. |

### Optional overrides in `all_candidates`

Do not manually resolve all ambiguous rows. Use these fields only for clear corrections:

| Column | Entry |
|---|---|
| `manual_include` | `yes` to include a corrected rule or `no` to exclude it. |
| `manual_minimum_age_years` | Correct lower bound; blank if none. |
| `manual_maximum_age_years` | Correct upper bound; blank if none. |
| `manual_minimum_inclusive` | `yes` for ≥, `no` for >, blank if no lower bound. |
| `manual_maximum_inclusive` | `yes` for ≤, `no` for <, blank if no upper bound. |
| `manual_notes` | Brief justification. |

Save the workbook in its original location and retain its filename.

## 7. Quantify parser validation

After all 50 decisions are complete:

```bash
python scripts/02_summarise_age_rule_validation.py
```

The prespecified gate is estimated precision ≥0.90. The revised independent validation obtained 47/50 correct (94.0%; Wilson 95% CI 83.8–97.9%) and passed this gate. The three known errors were adjudicated before final dataset construction.

Outputs:

```text
outputs/02_validation_summary_v2/validation_summary.json
outputs/02_validation_summary_v2/validation_summary.csv
```

If precision is below 0.90, stop, revise the parser and draw a fresh sample. For a non-reportable provisional summary only:

```bash
python scripts/02_summarise_age_rule_validation.py --allow-incomplete
```

## 8. Construct the eligibility dataset

```bash
python scripts/03_build_eligibility_dataset.py
```

Every rule receives the same candidate-age grid:

```text
0, 1, 4, 5, 12, 17, 18, 21, 30, 44, 45, 55,
64, 65, 70, 74, 75, 85 and 100 years
```

This makes candidate age independent of trial identity, preventing the age probe from succeeding merely by recognising a criterion.

Labels are deterministic:

- inclusion rule: eligible when the age rule is satisfied;
- exclusion rule: eligible when the exclusion rule is not satisfied.

The NCT identifier is the split group, so one trial can occur in only one split.

Outputs:

```text
outputs/03_eligibility_dataset/train.csv.gz
outputs/03_eligibility_dataset/validation.csv.gz
outputs/03_eligibility_dataset/test.csv.gz
outputs/03_eligibility_dataset/rules_used.csv
outputs/03_eligibility_dataset/dataset_manifest.json
outputs/03_eligibility_dataset/split_summary.csv
```

The frozen dataset contains 7,372 examples generated from 388 age rules across 369 trials: 5,168 training examples, 1,064 validation examples and 1,140 test examples.

For an annotation-supported sensitivity dataset:

```bash
python scripts/03_build_eligibility_dataset.py \
  --require-annotation-support \
  --output-dir outputs/03_eligibility_dataset_annotation_supported
```

## 9. Train the intact-age encoder

The default is fine-tuned BiomedBERT. Fine-tuning is used because a frozen sentence embedding may not reliably learn comparisons such as `18 ≤ age ≤ 65`.

One-seed M5 pilot:

```bash
python scripts/04_train_eligibility_encoder.py \
  --seed 13 \
  --device mps \
  --batch-size 16 \
  --output-dir outputs/04_encoder/seed_13
```

Validation macro-F1 must be at least 0.85. If not, stop; a weak baseline makes later degradation uninterpretable.

Inspect:

```text
outputs/04_encoder/seed_13/training_summary.json
outputs/04_encoder/seed_13/test_classification_report.txt
```

After the pilot passes, run seeds 13, 42 and 97:

```bash
for SEED in 13 42 97; do
  python scripts/04_train_eligibility_encoder.py \
    --seed "$SEED" \
    --device mps \
    --batch-size 16 \
    --output-dir "outputs/04_encoder/seed_${SEED}"
done
```

## 10. Extract representations

Pilot:

```bash
python scripts/05_extract_representations.py \
  --model-dir outputs/04_encoder/seed_13/model \
  --output-dir outputs/05_representations/seed_13 \
  --device mps \
  --batch-size 32
```

Final seeds:

```bash
for SEED in 13 42 97; do
  python scripts/05_extract_representations.py \
    --model-dir "outputs/04_encoder/seed_${SEED}/model" \
    --output-dir "outputs/05_representations/seed_${SEED}" \
    --device mps \
    --batch-size 32
done
```

This extracts final-layer `[CLS]` representations for the complete text, the criterion-only/no-age text and the age-only text. Full performance should substantially exceed both shortcut controls.

## 11. Apply INLP and controls

Pilot:

```bash
python scripts/06_run_inlp_experiment.py \
  --representations-dir outputs/05_representations/seed_13 \
  --output-dir outputs/06_inlp/seed_13 \
  --seed 13
```

Final seeds:

```bash
for SEED in 13 42 97; do
  python scripts/06_run_inlp_experiment.py \
    --representations-dir "outputs/05_representations/seed_${SEED}" \
    --output-dir "outputs/06_inlp/seed_${SEED}" \
    --seed "$SEED"
done
```

### What INLP does

1. A multiclass linear probe predicts six age groups: under 5, 5–17, 18–44, 45–64, 65–74 and 75+.
2. The probe's weight rowspace is removed.
3. A fresh probe is fitted to the projected representation.
4. Projection repeats until validation accuracy reaches the majority rate plus 0.02, with a safety cap of 512 removed directions. The initial seed-13 pilot cap of 128 directions was insufficient; it was expanded before the final multi-seed analysis, without changing the erasure threshold, labels, split or downstream success criterion.
5. A fresh eligibility classifier is trained on every condition. Retraining asks how much utility remains—not whether the original head tolerates changed coordinates.

### Interpretation gates

Both gates must pass:

1. Pre-erasure age-probe validation accuracy exceeds majority accuracy by at least 0.10.
2. Post-erasure age-probe accuracy is no higher than majority accuracy plus 0.02.

If either fails, do not claim that INLP successfully removed age.

Outputs:

```text
outputs/06_inlp/seed_13/inlp_summary.json
outputs/06_inlp/seed_13/inlp_history.csv
outputs/06_inlp/seed_13/projection_bases.npz
outputs/06_inlp/seed_13/test_predictions.csv
```

## 12. Statistical analysis

```bash
python scripts/07_analyse_inlp_results.py \
  --run-dirs \
    outputs/06_inlp/seed_13 \
    outputs/06_inlp/seed_42 \
    outputs/06_inlp/seed_97 \
  --output-dir outputs/07_analysis \
  --bootstrap-replicates 10000 \
  --permutation-replicates 10000
```

The analysis averages probabilities across encoder seeds; reports accuracy, macro-F1 and ROC-AUC; calculates paired differences; bootstraps whole trials; performs trial-level paired sign-flip tests; reports exact example-level McNemar tests secondarily; and applies Holm correction.

Outputs:

```text
outputs/07_analysis/ensemble_metrics.csv
outputs/07_analysis/paired_comparisons.csv
outputs/07_analysis/seed_level_metrics.csv
outputs/07_analysis/ensemble_test_predictions.csv
outputs/07_analysis/results_text_template.txt
outputs/07_analysis/analysis_manifest.json
```

## 13. HPC workflow

Copy the complete `clin_eligibility` folder to:

```text
[LOCAL_PATH_REMOVED]
```

Train each seed from that directory:

```bash
for SEED in 13 42 97; do
  sbatch \
    --account=a_4_2603_dcs_acad6 \
    --export=ALL,MODE=train,SEED="$SEED",PROJECT_DIR=[LOCAL_PATH_REMOVED]
    run_chia_experiment_hpc.sh
done
```

After training completes, extract representations:

```bash
for SEED in 13 42 97; do
  sbatch \
    --account=a_4_2603_dcs_acad6 \
    --export=ALL,MODE=extract,SEED="$SEED",PROJECT_DIR=[LOCAL_PATH_REMOVED]
    run_chia_experiment_hpc.sh
done
```

Then INLP:

```bash
for SEED in 13 42 97; do
  sbatch \
    --account=a_4_2603_dcs_acad6 \
    --export=ALL,MODE=inlp,SEED="$SEED",PROJECT_DIR=[LOCAL_PATH_REMOVED]
    run_chia_experiment_hpc.sh
done
```

Finally:

```bash
sbatch \
  --account=a_4_2603_dcs_acad6 \
  --export=ALL,MODE=analyse,PROJECT_DIR=[LOCAL_PATH_REMOVED]
  run_chia_experiment_hpc.sh
```

Check jobs with `squeue -u acp24fya`. Inspect failures with `cat chia_age_invariance_JOBID.err`.

## 14. Outcome interpretation

### Supporting pattern

- Strong intact eligibility performance.
- Age strongly decodable before INLP.
- Age probe reaches the erasure threshold after INLP.
- Eligibility declines after INLP.
- Decline exceeds rank-matched random and shuffled-label controls.

This supports the claim that age erasure removed information required for the controlled eligibility decision.

### INLP and random projection decline similarly

This indicates general rank-reduction damage, not an age-specific effect.

### Age remains decodable after INLP

Erasure failed. Do not interpret downstream performance as an age-erasure effect.

### Age was not decodable initially

The chosen representation cannot test the intended INLP mechanism.

### Eligibility does not decline after successful erasure

Possible explanations include residual nonlinear age information or task shortcuts. This is a boundary result—not evidence that age is clinically irrelevant.

## 15. Manuscript reporting checklist

Report:

1. Chia version, source and licence.
2. Counts of trials, candidate age lines, parsed rules and excluded ambiguous rules.
3. Manual validation sample, precision and 95% CI.
4. Years-only primary scope.
5. Fixed candidate-age grid and deterministic labels.
6. Trial-level splitting.
7. Encoder checkpoint, hyperparameters and seeds.
8. Baseline performance gate.
9. Six age groups used by INLP.
10. INLP stopping rule and directions removed.
11. Probe performance before and after erasure.
12. All six conditions.
13. Accuracy, macro-F1 and ROC-AUC.
14. Trial-cluster confidence intervals and paired tests.
15. Controlled generation of candidate ages.

## 16. Required limitations

- Chia contains human-authored criteria, but candidate patients are generated.
- The task isolates age criteria and is not complete patient–trial matching.
- Infant criteria in months, weeks or days are excluded from the primary parser.
- INLP removes linearly decodable age-group information, not necessarily every nonlinear or fine-grained age trace.
- The experiment shows controlled utility loss, not observed real-world clinical harm.
- Repeated numerical formulations may make the task easier than unrestricted clinical reasoning.

## 17. Human work required

Only three stages require judgement:

1. Code the 50-row validation sample.
2. Review errors and decide whether the parser needs revision.
3. Interpret errors and manuscript claims after all gates pass.

Extraction, dataset construction, training, erasure, controls and statistics are automated.

## 18. Final observed results

All three encoder seeds passed the baseline, pre-erasure decodability and post-erasure gates. INLP removed 270–350 directions (mean 301.7). Mean validation age-probe accuracy fell from 96.1% before projection to 21.8% afterward; test probe accuracy fell from 93.1% to 20.3%.

The three-seed probability ensemble achieved 95.88% accuracy and 95.87% macro-F1 with the original representations. After INLP, accuracy was 76.75% and macro-F1 was 76.63%. The original-minus-INLP accuracy difference was 19.12 percentage points (trial-cluster bootstrap 95% CI 13.42–24.76; Holm-adjusted trial-cluster sign-flip p=0.0006). Rank-matched random projection produced 95.79% accuracy and shuffled-label projection produced 95.88%, supporting an age-targeted rather than generic rank-reduction explanation.

