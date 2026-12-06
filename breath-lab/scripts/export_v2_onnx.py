"""Export the breathing-classification-v2 transformer to a self-contained ONNX file.

  python scripts/export_v2_onnx.py --v2 /path/to/breathing-classification-v2 [--out models/v2_transformer.onnx]
  python scripts/export_v2_onnx.py --checkpoint best_model_epoch_31.pth     # just the weights file

The checkpoint is a plain git file (not LFS) in the authors' repo, so a single download is enough:
  https://raw.githubusercontent.com/peterprospl12/breathing-classification-v2/main/breathing_model/model/transformer/best_models/best_model_epoch_31.pth
Needs torch, torchaudio, onnx, onnxscript, onnxruntime (pip install -e ".[compare,onnx]").

The authors' repo ships an .onnx whose weights file (.onnx.data) is missing, so this re-exports
from their checkpoint. Input: raw mono audio at 44.1 kHz, float32, shape [samples] (any length,
the detector feeds up to 3.5 s). Output: logits [1, frames, 3] in v2 order (exhale, inhale,
silence). The mel spectrogram is part of the graph, so onnxruntime (or Unity Sentis) needs no
audio library. Afterwards the script checks the ONNX output against the PyTorch model.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import torch
import torchaudio
from _common import MODELS
from breathlab.detectors.v2 import CHECKPOINT_IN_REPO
from breathlab.v2_transformer import BreathPhaseTransformerSeq


class ConvMelDb(torch.nn.Module):
    """torchaudio MelSpectrogram(n_fft=2048, hop=512, n_mels=128, power=2, center=True, reflect pad,
    periodic Hann) + AmplitudeToDB(power), written with a real DFT as conv1d so it exports to ONNX
    (the exporter cannot handle STFT's complex output)."""

    def __init__(self, sr=44100, n_fft=2048, hop=512, n_mels=128):
        super().__init__()
        self.n_fft, self.hop = n_fft, hop
        win = torch.hann_window(n_fft, periodic=True, dtype=torch.float64)
        k = torch.arange(n_fft // 2 + 1, dtype=torch.float64)[:, None]
        n = torch.arange(n_fft, dtype=torch.float64)[None, :]
        ang = 2 * torch.pi * k * n / n_fft
        self.register_buffer("cos", (torch.cos(ang) * win).float().unsqueeze(1))
        self.register_buffer("sin", (-torch.sin(ang) * win).float().unsqueeze(1))
        fb = torchaudio.functional.melscale_fbanks(n_fft // 2 + 1, 0.0, sr / 2, n_mels, sr, None, "htk")
        self.register_buffer("fb", fb.float())          # [freqs, mels]

    def forward(self, audio):                           # [samples] -> [1, 1, mels, frames]
        x = torch.nn.functional.pad(audio.view(1, 1, -1), (self.n_fft // 2, self.n_fft // 2), mode="reflect")
        re = torch.nn.functional.conv1d(x, self.cos, stride=self.hop)
        im = torch.nn.functional.conv1d(x, self.sin, stride=self.hop)
        power = (re * re + im * im)[0].transpose(0, 1)  # [frames, freqs]
        mel = torch.matmul(power, self.fb).transpose(0, 1)  # [mels, frames]
        return (10.0 * torch.log10(torch.clamp(mel, min=1e-10))).view(1, 1, mel.shape[0], -1)


class WithMel(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.front = ConvMelDb()
        self.model = model

    def forward(self, audio):                           # [samples]
        return self.model(self.front(audio))


def reference(model, audio):
    """The authors' preprocessing (torchaudio), for the parity check."""
    mel = torchaudio.transforms.MelSpectrogram(sample_rate=44100, n_fft=2048, hop_length=512, n_mels=128, power=2.0)
    db = torchaudio.transforms.AmplitudeToDB(stype="power")
    return model(db(mel(audio.unsqueeze(0))).unsqueeze(0))


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--v2", help="breathing-classification-v2 checkout")
    src.add_argument("--checkpoint", help="path to best_model_epoch_31.pth")
    ap.add_argument("--out", default=str(MODELS / "v2_transformer.onnx"))
    ap.add_argument("--opset", type=int, default=18)
    ap.add_argument("--legacy", dest="dynamo", action="store_false", help="TorchScript exporter (bakes in the sequence length)")
    a = ap.parse_args()
    model = BreathPhaseTransformerSeq()
    ck = torch.load(a.checkpoint or Path(a.v2) / CHECKPOINT_IN_REPO, map_location="cpu", weights_only=True)
    model.load_state_dict(ck.get("model_state_dict", ck))
    net = WithMel(model).eval()
    x = torch.from_numpy(np.random.default_rng(0).normal(0, 0.02, int(3.5 * 44100)).astype(np.float32))
    torch.onnx.export(net, (x,), a.out, input_names=["audio"], output_names=["logits"],
                      dynamic_axes={"audio": {0: "samples"}, "logits": {1: "frames"}}, opset_version=a.opset,
                      dynamo=a.dynamo, external_data=False)
    import onnxruntime as ort
    sess = ort.InferenceSession(a.out, providers=["CPUExecutionProvider"])
    worst = 0.0
    for n in (int(0.2 * 44100), int(1.3 * 44100), int(3.5 * 44100)):
        xi = torch.from_numpy(np.random.default_rng(n).normal(0, 0.02, n).astype(np.float32))
        with torch.no_grad():
            ref = torch.softmax(reference(model.eval(), xi), -1).numpy()
        got = sess.run(None, {"audio": xi.numpy()})[0]
        got = np.exp(got - got.max(-1, keepdims=True))
        got /= got.sum(-1, keepdims=True)
        worst = max(worst, float(np.abs(ref - got).max()))
    print(f"wrote {a.out} ({Path(a.out).stat().st_size / 1e6:.1f} MB); max prob difference vs torch: {worst:.2e}")
    return 0 if worst < 1e-3 else 1


if __name__ == "__main__":
    sys.exit(main())
