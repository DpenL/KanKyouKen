"""Architecture of the breathing-classification-v2 transformer, re-declared here so its checkpoint
can be loaded as plain weights (torch.load(weights_only=True)) without running downloaded code.

Source: github.com/peterprospl12/breathing-classification-v2, breathing_model/model/transformer/model.py
(MIT licence, (c) 2024 Piotr Sulewski). Paper: Szymanski, Sankowski, Sulewski, Czartowski, Medina Quero,
"Acoustic Respiratory Phase Detection on Mobile Devices", arXiv:2611.16710.
Output class order of that model: 0 = exhale, 1 = inhale, 2 = silence.
Requires torch + torchaudio (only for this comparison; the bench itself does not need them).
"""

from __future__ import annotations

import math

import numpy as np
import torch
import torch.nn as nn

from .phases import Phase

SR44 = 44100


class PositionalEncoding(nn.Module):
    def __init__(self, d_model: int, dropout: float = 0.1, max_len: int = 1000):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        position = torch.arange(0, max_len, dtype=torch.float32).unsqueeze(1)
        div_term = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(position * div_term)
        pe[:, 1::2] = torch.cos(position * div_term)
        self.dropout = nn.Dropout(p=dropout)
        self.register_buffer("pe", pe.unsqueeze(0))

    def forward(self, x):
        return self.dropout(x + self.pe[:, :x.size(1), :])


def _conv(cin, cout):
    return nn.Sequential(nn.Conv2d(cin, cout, kernel_size=(3, 3), stride=1, padding=1), nn.BatchNorm2d(cout),
                         nn.ReLU(), nn.MaxPool2d(kernel_size=(2, 1), stride=(2, 1)))


class BreathPhaseTransformerSeq(nn.Module):
    def __init__(self, n_mels=128, d_model=192, nhead=8, num_layers=6, num_classes=3):
        super().__init__()
        self.conv_layers = nn.Sequential(_conv(1, 32), _conv(32, 64), _conv(64, 128))
        self.feature_projection = nn.Linear(128 * (n_mels // 8), d_model)
        layer = nn.TransformerEncoderLayer(d_model=d_model, nhead=nhead, dropout=0.1, batch_first=True)
        self.pos_encoder = PositionalEncoding(d_model=d_model, dropout=0.1)
        self.transformer_encoder = nn.TransformerEncoder(encoder_layer=layer, num_layers=num_layers)
        self.dropout = nn.Dropout(0.3)
        self.head = nn.Sequential(nn.LayerNorm(d_model), nn.Linear(d_model, num_classes))

    def forward(self, spec):                      # [B, 1, n_mels, T]
        f = self.conv_layers(spec).permute(0, 3, 1, 2)
        b, t, c, fr = f.size()
        f = self.feature_projection(f.contiguous().view(b, t, c * fr))
        return self.head(self.dropout(self.transformer_encoder(self.pos_encoder(f))))


class V2Detector:
    """Streaming use as in the authors' inference code: last 3.5 s of 44.1 kHz audio -> mel (dB)
    -> model; the decision is the mean probability over the last 0.2 s of frames."""

    def __init__(self, checkpoint_path, buffer_s=3.5, decision_s=0.2):
        import torchaudio
        self.model = BreathPhaseTransformerSeq()
        ck = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        self.model.load_state_dict(ck.get("model_state_dict", ck))
        self.model.eval()
        self.mel = torchaudio.transforms.MelSpectrogram(sample_rate=SR44, n_fft=2048, hop_length=512, n_mels=128,
                                                        power=2.0)
        self.db = torchaudio.transforms.AmplitudeToDB(stype="power")
        self.buf = int(buffer_s * SR44)
        self.last = int(decision_s * SR44 / 512)

    @torch.no_grad()
    def probs(self, audio44_until_now: np.ndarray) -> np.ndarray:
        """p(inhale, exhale, none) in breathlab's Phase order, for the most recent ~0.2 s."""
        w = torch.from_numpy(np.ascontiguousarray(audio44_until_now[-self.buf:], dtype=np.float32))
        p = torch.softmax(self.model(self.db(self.mel(w.unsqueeze(0))).unsqueeze(0)), -1)[0, -self.last:].mean(0)
        p = p.numpy()
        out = np.empty(3)
        out[Phase.INHALE], out[Phase.EXHALE], out[Phase.NONE] = p[1], p[0], p[2]
        return out
