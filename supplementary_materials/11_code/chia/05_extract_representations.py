#!/usr/bin/env python3
"""Extract CLS representations for full-age and no-age inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from chia_age_utils import save_json
from model_utils import EligibilityTextDataset, TextBatchCollator, move_batch, resolve_device


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "outputs/03_eligibility_dataset"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "outputs/04_encoder/seed_13/model")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/05_representations/seed_13")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "mps", "cuda"])
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--max-length", type=int, default=192)
    return parser.parse_args()


@torch.no_grad()
def encode(model, loader, device) -> np.ndarray:
    model.eval()
    representations: list[np.ndarray] = []
    for batch in loader:
        inputs, _, _ = move_batch(batch, device)
        output = model.base_model(**inputs, return_dict=True)
        if not hasattr(output, "last_hidden_state"):
            raise RuntimeError("The selected encoder does not expose last_hidden_state.")
        representations.append(output.last_hidden_state[:, 0, :].detach().float().cpu().numpy())
    return np.concatenate(representations, axis=0).astype(np.float32)


def main() -> None:
    args = arguments()
    device = resolve_device(args.device)
    print(f"Using device: {device}")
    tokenizer = AutoTokenizer.from_pretrained(args.model_dir, use_fast=True)
    model = AutoModelForSequenceClassification.from_pretrained(args.model_dir).to(device)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"model_dir": str(args.model_dir.resolve()), "device": str(device), "files": {}}

    for split in ("train", "validation", "test"):
        frame = pd.read_csv(args.data_dir / f"{split}.csv.gz")
        for condition, text_column in (
            ("full", "text_full"),
            ("no_age", "text_no_age"),
            ("age_only", "text_age_only"),
        ):
            dataset = EligibilityTextDataset(frame, text_column=text_column)
            loader = DataLoader(
                dataset,
                batch_size=args.batch_size,
                shuffle=False,
                collate_fn=TextBatchCollator(tokenizer, args.max_length),
                pin_memory=(device.type == "cuda"),
            )
            matrix = encode(model, loader, device)
            path = args.output_dir / f"{split}_{condition}.npz"
            np.savez_compressed(
                path,
                X=matrix,
                y=frame["eligible"].to_numpy(dtype=np.int64),
                age_years=frame["candidate_age_years"].to_numpy(dtype=np.float32),
                # Explicit Unicode dtypes keep the NPZ portable and allow the
                # downstream loader to retain NumPy's safe allow_pickle=False.
                age_group=frame["age_group"].to_numpy(dtype=str),
                example_id=frame["example_id"].to_numpy(dtype=str),
                trial_id=frame["trial_id"].to_numpy(dtype=str),
                rule_id=frame["rule_id"].to_numpy(dtype=str),
            )
            manifest["files"][path.name] = {"rows": int(len(frame)), "dimensions": int(matrix.shape[1])}
            print(f"Saved {path}: {matrix.shape}")

    save_json(args.output_dir / "representation_manifest.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
