#!/bin/bash
#SBATCH --job-name=chia_age_invariance
#SBATCH --partition=gpu
#SBATCH --qos=gpu
#SBATCH --gres=gpu:a100:1
#SBATCH --account=a_4_2603_dcs_acad6
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=12:00:00
#SBATCH --output=chia_age_invariance_%j.out
#SBATCH --error=chia_age_invariance_%j.err
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=[REDACTED_EMAIL]

set -euo pipefail

module load Python/3.11.3-GCCcore-12.3.0

PROJECT_DIR=${PROJECT_DIR:-${SLURM_SUBMIT_DIR:-$PWD}}
VENV_DIR=${VENV_DIR:-[HPC_HOME]/agefair/.venv}
MODE=${MODE:-train}
SEED=${SEED:-13}

if [ ! -f "$VENV_DIR/bin/activate" ]; then
  echo "Existing virtual environment not found: $VENV_DIR" >&2
  echo "Create/install it interactively on a compute node, or pass VENV_DIR to sbatch." >&2
  exit 1
fi

source "$VENV_DIR/bin/activate"
export USE_TF=0
export TRANSFORMERS_NO_TF=1
export TOKENIZERS_PARALLELISM=false
export HF_HOME=${HF_HOME:-[HPC_HOME]/hf_cache}
export HF_DATASETS_CACHE=${HF_DATASETS_CACHE:-$HF_HOME/datasets}
mkdir -p "$HF_HOME" "$HF_DATASETS_CACHE"

cd "$PROJECT_DIR"
echo "Mode: $MODE"
echo "Seed: $SEED"
echo "Project: $PROJECT_DIR"

if [ "$MODE" = "train" ]; then
  python scripts/04_train_eligibility_encoder.py \
    --data-dir outputs/03_eligibility_dataset \
    --output-dir "outputs/04_encoder/seed_${SEED}" \
    --seed "$SEED" \
    --device cuda \
    --batch-size 32
elif [ "$MODE" = "extract" ]; then
  python scripts/05_extract_representations.py \
    --data-dir outputs/03_eligibility_dataset \
    --model-dir "outputs/04_encoder/seed_${SEED}/model" \
    --output-dir "outputs/05_representations/seed_${SEED}" \
    --device cuda \
    --batch-size 64
elif [ "$MODE" = "inlp" ]; then
  python scripts/06_run_inlp_experiment.py \
    --representations-dir "outputs/05_representations/seed_${SEED}" \
    --output-dir "outputs/06_inlp/seed_${SEED}" \
    --seed "$SEED"
elif [ "$MODE" = "analyse" ]; then
  python scripts/07_analyse_inlp_results.py \
    --run-dirs outputs/06_inlp/seed_13 outputs/06_inlp/seed_42 outputs/06_inlp/seed_97 \
    --output-dir outputs/07_analysis \
    --bootstrap-replicates 10000 \
    --permutation-replicates 10000
else
  echo "Unknown MODE=$MODE. Expected train, extract, inlp, or analyse." >&2
  exit 1
fi

echo "Completed mode $MODE for seed $SEED."

