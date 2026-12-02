#!/usr/bin/env python3
"""PyTorch helpers shared by the eligibility encoder scripts."""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from typing import Callable

import numpy as np
import torch
from torch.utils.data import Dataset


def set_seed(seed: int) -> None:
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def resolve_device(requested: str) -> torch.device:
    if requested != "auto":
        device = torch.device(requested)
    elif torch.cuda.is_available():
        device = torch.device("cuda")
    elif torch.backends.mps.is_available():
        device = torch.device("mps")
    else:
        device = torch.device("cpu")
    if device.type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but torch.cuda.is_available() is false.")
    if device.type == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError("MPS was requested but torch.backends.mps.is_available() is false.")
    return device


class EligibilityTextDataset(Dataset):
    def __init__(self, frame, text_column: str = "text_full") -> None:
        self.frame = frame.reset_index(drop=True)
        self.text_column = text_column

    def __len__(self) -> int:
        return len(self.frame)

    def __getitem__(self, index: int) -> dict:
        row = self.frame.iloc[index]
        return {
            "text": str(row[self.text_column]),
            "label": int(row["eligible"]),
            "example_id": str(row["example_id"]),
        }


@dataclass
class TextBatchCollator:
    tokenizer: object
    max_length: int

    def __call__(self, records: list[dict]) -> dict:
        encoded = self.tokenizer(
            [record["text"] for record in records],
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )
        encoded["labels"] = torch.tensor([record["label"] for record in records], dtype=torch.long)
        encoded["example_ids"] = [record["example_id"] for record in records]
        return encoded


def move_batch(batch: dict, device: torch.device) -> tuple[dict, torch.Tensor, list[str]]:
    labels = batch["labels"].to(device)
    example_ids = batch["example_ids"]
    inputs = {key: value.to(device) for key, value in batch.items() if key not in {"labels", "example_ids"}}
    return inputs, labels, example_ids

