"""The temporal head: one stage of MS-TCN (Farha and Gall, CVPR 2019) over frozen per-step features."""
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from .features import device
from .segmenter import IGNORE


class DilatedResidual(nn.Module):
    def __init__(self, dilation: int, width: int):
        super().__init__()
        self.conv = nn.Conv1d(width, width, 3, padding=dilation, dilation=dilation)
        self.mix = nn.Conv1d(width, width, 1)
        self.drop = nn.Dropout(0.5)

    def forward(self, x):
        return x + self.drop(self.mix(F.relu(self.conv(x))))


class TCN(nn.Module):
    """[B, dim, T] features -> [B, n_classes, T] logits; 10 layers see about 2,000 steps (4.5 minutes)."""

    def __init__(self, dim: int, n_classes: int, width: int = 64, layers: int = 10):
        super().__init__()
        self.drop = nn.Dropout(0.5)  # on the input features: there are few labelled videos
        self.inp = nn.Conv1d(dim, width, 1)
        self.layers = nn.Sequential(*(DilatedResidual(2 ** i, width) for i in range(layers)))
        self.out = nn.Conv1d(width, n_classes, 1)

    def forward(self, x):
        return self.out(self.layers(self.inp(self.drop(x))))


def _tensor(feats: np.ndarray, dev) -> torch.Tensor:
    return torch.from_numpy(feats.astype(np.float32)).T[None].to(dev)


def fit(sequences: list[tuple[np.ndarray, np.ndarray]], n_classes: int, steps: int = 500, seed: int = 0) -> TCN:
    """Train on (features [T, D], labels [T]) per video. Each video goes in whole, so unlabelled steps are
    context; IGNORE steps add no loss. Loss: cross-entropy plus 0.15 x the truncated smoothing loss of MS-TCN."""
    torch.manual_seed(seed)
    dev = device()
    model = TCN(sequences[0][0].shape[1], n_classes).to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=5e-4)
    data = [(_tensor(f, dev), torch.from_numpy(y)[None].to(dev)) for f, y in sequences if (y != IGNORE).any()]
    model.train()
    for _ in range(steps):
        for x, y in data:
            logits = model(x)
            log_p = F.log_softmax(logits, dim=1)
            smooth = F.mse_loss(log_p[:, :, 1:], log_p.detach()[:, :, :-1], reduction="none").clamp(max=16).mean()
            loss = F.cross_entropy(logits, y, ignore_index=IGNORE) + 0.15 * smooth
            opt.zero_grad()
            loss.backward()
            opt.step()
    return model.eval()


def predict(model: TCN, feats: np.ndarray) -> np.ndarray:
    """[T, n_classes] class probabilities per step."""
    with torch.inference_mode():
        logits = model(_tensor(feats, next(model.parameters()).device))
    return F.softmax(logits, dim=1)[0].T.cpu().double().numpy()  # MPS has no float64


def save(path: Path, model: TCN, meta: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "dim": model.inp.in_channels,
                "n_classes": model.out.out_channels, "meta": meta}, path)


def load(path: Path) -> tuple[TCN, dict]:
    saved = torch.load(path, map_location="cpu", weights_only=True)
    model = TCN(saved["dim"], saved["n_classes"])
    model.load_state_dict(saved["state_dict"])
    return model.eval().to(device()), saved["meta"]
