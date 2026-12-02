#!/usr/bin/env python3
"""Fine-tune a biomedical encoder on the controlled Chia eligibility task."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import classification_report
from torch.nn import CrossEntropyLoss
from torch.optim import AdamW
from torch.utils.data import DataLoader
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from chia_age_utils import macro_metrics, save_json, sha256_file
from model_utils import EligibilityTextDataset, TextBatchCollator, move_batch, resolve_device, set_seed


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "outputs/03_eligibility_dataset"
DEFAULT_MODEL = "microsoft/BiomedNLP-BiomedBERT-base-uncased-abstract-fulltext"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/04_encoder/seed_13")
    parser.add_argument("--model-name", default=DEFAULT_MODEL)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "mps", "cuda"])
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--gradient-accumulation", type=int, default=1)
    parser.add_argument("--learning-rate", type=float, default=2e-5)
    parser.add_argument("--weight-decay", type=float, default=0.01)
    parser.add_argument("--warmup-ratio", type=float, default=0.10)
    parser.add_argument("--max-length", type=int, default=192)
    parser.add_argument("--patience", type=int, default=2)
    parser.add_argument("--minimum-validation-macro-f1", type=float, default=0.85)
    parser.add_argument("--num-workers", type=int, default=0)
    return parser.parse_args()


@torch.no_grad()
def evaluate(model, loader, device, loss_function) -> tuple[dict, pd.DataFrame]:
    model.eval()
    losses: list[float] = []
    labels_all: list[int] = []
    probabilities_all: list[float] = []
    ids_all: list[str] = []
    for batch in loader:
        inputs, labels, example_ids = move_batch(batch, device)
        logits = model(**inputs).logits
        loss = loss_function(logits, labels)
        probabilities = torch.softmax(logits, dim=-1)[:, 1]
        losses.append(float(loss.detach().cpu()))
        labels_all.extend(labels.detach().cpu().tolist())
        probabilities_all.extend(probabilities.detach().cpu().tolist())
        ids_all.extend(example_ids)
    y_true = np.asarray(labels_all, dtype=int)
    y_prob = np.asarray(probabilities_all, dtype=float)
    y_pred = (y_prob >= 0.5).astype(int)
    metrics = macro_metrics(y_true, y_pred, y_prob)
    metrics["loss"] = float(np.mean(losses))
    predictions = pd.DataFrame(
        {"example_id": ids_all, "label": y_true, "probability_eligible": y_prob, "prediction": y_pred}
    )
    return metrics, predictions


def main() -> None:
    args = arguments()
    set_seed(args.seed)
    device = resolve_device(args.device)
    if hasattr(torch, "set_float32_matmul_precision"):
        torch.set_float32_matmul_precision("high")
    print(f"Using device: {device}")

    frames = {
        split: pd.read_csv(args.data_dir / f"{split}.csv.gz")
        for split in ("train", "validation", "test")
    }
    tokenizer = AutoTokenizer.from_pretrained(args.model_name, use_fast=True)
    model = AutoModelForSequenceClassification.from_pretrained(args.model_name, num_labels=2)
    model.to(device)

    collator = TextBatchCollator(tokenizer, args.max_length)
    loaders = {
        split: DataLoader(
            EligibilityTextDataset(frame),
            batch_size=args.batch_size,
            shuffle=(split == "train"),
            collate_fn=collator,
            num_workers=args.num_workers,
            pin_memory=(device.type == "cuda"),
        )
        for split, frame in frames.items()
    }
    label_counts = frames["train"]["eligible"].value_counts().reindex([0, 1], fill_value=0).to_numpy()
    class_weights = len(frames["train"]) / (2 * np.maximum(label_counts, 1))
    loss_function = CrossEntropyLoss(weight=torch.tensor(class_weights, dtype=torch.float32, device=device))

    optimizer = AdamW(model.parameters(), lr=args.learning_rate, weight_decay=args.weight_decay)
    updates_per_epoch = math.ceil(len(loaders["train"]) / args.gradient_accumulation)
    total_updates = max(1, updates_per_epoch * args.epochs)
    scheduler = get_linear_schedule_with_warmup(
        optimizer,
        num_warmup_steps=int(total_updates * args.warmup_ratio),
        num_training_steps=total_updates,
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    best_model_dir = args.output_dir / "model"
    history: list[dict] = []
    best_score = -math.inf
    stale_epochs = 0
    optimizer.zero_grad(set_to_none=True)

    for epoch in range(1, args.epochs + 1):
        model.train()
        running_loss: list[float] = []
        for step, batch in enumerate(loaders["train"], start=1):
            inputs, labels, _ = move_batch(batch, device)
            logits = model(**inputs).logits
            loss = loss_function(logits, labels) / args.gradient_accumulation
            loss.backward()
            running_loss.append(float(loss.detach().cpu()) * args.gradient_accumulation)
            if step % args.gradient_accumulation == 0 or step == len(loaders["train"]):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)

        validation_metrics, _ = evaluate(model, loaders["validation"], device, loss_function)
        record = {
            "epoch": epoch,
            "training_loss": float(np.mean(running_loss)),
            **{f"validation_{key}": value for key, value in validation_metrics.items()},
        }
        history.append(record)
        print(json.dumps(record, indent=2))
        score = validation_metrics["macro_f1"]
        if score > best_score + 1e-6:
            best_score = score
            stale_epochs = 0
            model.save_pretrained(best_model_dir)
            tokenizer.save_pretrained(best_model_dir)
        else:
            stale_epochs += 1
            if stale_epochs >= args.patience:
                print(f"Early stopping after epoch {epoch}.")
                break

    model = AutoModelForSequenceClassification.from_pretrained(best_model_dir).to(device)
    final_metrics = {}
    for split in ("validation", "test"):
        metrics, predictions = evaluate(model, loaders[split], device, loss_function)
        final_metrics[split] = metrics
        predictions.to_csv(args.output_dir / f"{split}_predictions.csv", index=False)
        if split == "test":
            report = classification_report(
                predictions["label"], predictions["prediction"], digits=4, zero_division=0
            )
            (args.output_dir / "test_classification_report.txt").write_text(report, encoding="utf-8")

    metadata = {
        "model_name": args.model_name,
        "seed": args.seed,
        "device": str(device),
        "max_length": args.max_length,
        "batch_size": args.batch_size,
        "gradient_accumulation": args.gradient_accumulation,
        "learning_rate": args.learning_rate,
        "weight_decay": args.weight_decay,
        "best_validation_macro_f1": best_score,
        "minimum_validation_macro_f1": args.minimum_validation_macro_f1,
        "baseline_gate_passed": bool(best_score >= args.minimum_validation_macro_f1),
        "data_hashes": {
            f"{split}.csv.gz": sha256_file(args.data_dir / f"{split}.csv.gz")
            for split in ("train", "validation", "test")
        },
        "metrics": final_metrics,
        "history": history,
    }
    save_json(args.output_dir / "training_summary.json", metadata)
    pd.DataFrame(history).to_csv(args.output_dir / "training_history.csv", index=False)
    print(json.dumps(final_metrics, indent=2))
    if not metadata["baseline_gate_passed"]:
        raise SystemExit(
            f"STOP: validation macro-F1 {best_score:.4f} is below the prespecified "
            f"{args.minimum_validation_macro_f1:.4f} gate. Do not interpret an INLP comparison yet."
        )


if __name__ == "__main__":
    main()
