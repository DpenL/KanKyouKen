"""Microphone input at the rate a detector wants, whatever the device offers.

Windows WASAPI (shared mode) and many headset mics only open at their native rate (often
48 kHz). MicStream first tries the requested rate; if the device refuses, it opens at the
device's default rate and resamples the stream with soxr (stateful, so no clicks at block
edges). Needs: sounddevice (PortAudio), soxr -> pip install -e ".[live]".
"""

from __future__ import annotations

import queue

import numpy as np


def parse_device(device):
    return int(device) if isinstance(device, str) and device.isdigit() else device


class MicStream:
    def __init__(self, sr_out: int, device=None, block_s: float = 0.05):
        import sounddevice as sd
        self.sd, self.sr_out, self.device = sd, sr_out, parse_device(device)
        info = sd.query_devices(self.device, "input")
        self.device_name = info["name"]
        try:
            sd.check_input_settings(device=self.device, samplerate=sr_out, channels=1, dtype="float32")
            self.sr_in = sr_out
        except Exception:
            self.sr_in = int(info["default_samplerate"])
        self._rs = None
        if self.sr_in != sr_out:
            import soxr
            self._rs = soxr.ResampleStream(self.sr_in, sr_out, 1, dtype="float32")
        self._q: queue.Queue = queue.Queue()
        self.overflows = 0
        self.stream = sd.InputStream(samplerate=self.sr_in, channels=1, dtype="float32", device=self.device,
                                     blocksize=int(round(block_s * self.sr_in)), callback=self._cb)

    def _cb(self, data, frames, t, status):
        if status and status.input_overflow:
            self.overflows += 1
        self._q.put(data[:, 0].copy())

    def describe(self) -> dict:
        return {"device": self.device_name, "device_rate": self.sr_in, "rate": self.sr_out,
                "resampled": self._rs is not None}

    def read(self) -> np.ndarray:
        x = self._q.get()
        return x if self._rs is None else self._rs.resample_chunk(x)

    def __enter__(self):
        self.stream.start()
        return self

    def __exit__(self, *exc):
        self.stream.stop()
        self.stream.close()
