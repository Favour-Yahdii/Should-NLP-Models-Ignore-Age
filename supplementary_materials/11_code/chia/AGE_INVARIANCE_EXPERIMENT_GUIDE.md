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

## 3. Environment

```bash
cd "[LOCAL_PATH_REMOVED]"
source /opt/miniconda3/bin/activate reason
python -m pip install -r requirements_age_invariance.txt
```

## 4. Automated age-rule audit

Run:

```bash
python scripts/01_audit_chia_age_rules.py
```

The script reads every paired Chia `.txt` and `.ann` file, uses linked Chia annotations where available, searches for explicit participant-age expressions in years, converts supported expressions into bounds, flags ambiguous expressions and draws a stratified random sample of 50 parsed rules.


## 5. Manual validation codebook

Open `supplementary_materials/08_chia_experiment/validation/chia_age_rule_validation.xlsx` and complete the `validation_sample` sheet. 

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


## 6. Quantify parser validation

After all 50 decisions are complete:

```bash
python 11_code/chia/02_summarise_age_rule_validation.py
```

The prespecified gate is estimated precision ≥0.90. If precision is below 0.90, stop, revise the parser and draw a fresh sample. For a non-reportable provisional summary only:

```bash
python 11_code/chia/02_summarise_age_rule_validation.py --allow-incomplete
```

## 7. Construct the eligibility dataset

```bash
python 11_code/chia/03_build_eligibility_dataset.py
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
supplementary_materials/08_chia_experiment/data/all_examples.csv.gz
supplementary_materials/08_chia_experiment/data/rules_used.csv
supplementary_materials/08_chia_experiment/data/dataset_manifest.json
supplementary_materials/08_chia_experiment/data/plit_summary.csv
```

The frozen dataset contains 7,372 examples generated from 388 age rules across 369 trials: 5,168 training examples, 1,064 validation examples and 1,140 test examples.

For an annotation-supported sensitivity dataset:

```bash
python 11_code/chia/03_build_eligibility_dataset.py \
  --require-annotation-support \
  --output-dir <INSERT DIR>
```

## 8. Train the intact-age encoder

The default is fine-tuned BiomedBERT. Fine-tuning is used because a frozen sentence embedding may not reliably learn comparisons such as `18 ≤ age ≤ 65`.

One-seed  pilot:

```bash
python 11_code/chia/04_train_eligibility_encoder.py \
  --seed 13 \
  --device <mps or CUDA> \
  --batch-size 16 \
  --output-dir <DIR>
```

Validation macro-F1 must be at least 0.85. If not, stop; a weak baseline makes later degradation uninterpretable.

Inspect:

```text
supplementary_materials/08_chia_experiment/model_audit/encoder_seed_13/training_summary.json
supplementary_materials/08_chia_experiment/model_audit/encoder_seed_13/test_classification_report.txt
```

After the pilot passes, run seeds 13, 42 and 97:

```bash
for SEED in 13 42 97; do
  python 11_code/chia/04_train_eligibility_encoder.py \
    --seed "$SEED" \
    --device <mps or CUDA> \
    --batch-size 16 \
    --output-dir "<DIR>"
done
```

## 9. Extract representations

Pilot:

```bash
python 11_code/chia/05_extract_representations.py \
  --model-dir <MODEL_DIR> \
  --output-dir <OUTPUT_DIR> \
  --device <mps or CUDA> \
  --batch-size 32
```

Final seeds:

```bash
for SEED in 13 42 97; do
  python 11_code/chia/05_extract_representations.py \
  --model-dir <MODEL_DIR> \
  --output-dir <OUTPUT_DIR> \
  --device <mps or CUDA> \
  --batch-size 32
done
```

This extracts final-layer `[CLS]` representations for the complete text, the criterion-only/no-age text and the age-only text. Full performance should substantially exceed both shortcut controls.

## 10. Apply INLP and controls

Pilot:

```bash
python 11_code/chia/06_run_inlp_experiment.py \
  --representations-dir <OUTPUT_DIR_FROM_STEP_9) \
  --output-dir <OUTPUT_DIR> \
  --seed 13
```

Final seeds:

```bash
for SEED in 13 42 97; do
  python 11_code/chia/06_run_inlp_experiment.py \
  --representations-dir <OUTPUT_DIR_FROM_STEP_9) \
  --output-dir <OUTPUT_DIR> \
  --seed "SEED"
done
```

### What INLP does

1. A multiclass linear probe predicts six age groups: under 5, 5–17, 18–44, 45–64, 65–74 and 75+.
2. The probe's weight rowspace is removed.
3. A fresh probe is fitted to the projected representation.
4. Projection repeats until validation accuracy reaches the majority rate plus 0.02, with a safety cap of 512 removed directions. 
5. A fresh eligibility classifier is trained on every condition. Retraining asks how much utility remains—not whether the original head tolerates changed coordinates.

### Interpretation gates

Both gates must pass:

1. Pre-erasure age-probe validation accuracy exceeds majority accuracy by at least 0.10.
2. Post-erasure age-probe accuracy is no higher than majority accuracy plus 0.02.

If either fails, do not claim that INLP successfully removed age.

Outputs are in 

```text
supplementary_materials/08_chia_experiment/model_audit
```

## 11. Statistical analysis

```bash
python 11_code/chia/07_analyse_inlp_results.py \
  --run-dirs \
    <OUTPUT_FROM_STEP_11>
  --output-dir <OUTPUT_DIR> \
  --bootstrap-replicates 10000 \
  --permutation-replicates 10000
```

The analysis averages probabilities across encoder seeds; reports accuracy, macro-F1 and ROC-AUC; calculates paired differences; bootstraps whole trials; performs trial-level paired sign-flip tests; reports exact example-level McNemar tests secondarily; and applies Holm correction.

Outputs are in 

```text
supplementary_materials/08_chia_experiment/results
```
```

