"""Breath bridge: stream breath events to a game as JSON over UDP (protocol v1, docs/PROTOCOL.md).

  python scripts/serve.py --source fake                 # no mic, no model: scripted 4-4 breathing
  python scripts/serve.py --source fake --pattern 3-1-5 --jitter 0.3 --dropout 0.1
  python scripts/serve.py --source mic                  # live mic + trained head (sounddevice)
  python scripts/serve.py --source wav --wav x.wav --realtime
  python scripts/serve.py --source fake --print         # also print every message

Sends to 127.0.0.1:9763 by default; listens on 9764 for messages from the game
({"type": "expect", "phase": "exhale"} tells the detector which phase the game expects).
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time

import numpy as np
from _common import MODELS
from breathlab.events import PROTOCOL_VERSION, BreathTracker, TrackerConfig
from breathlab.pacer import BreathPattern
from breathlab.phases import Phase


class Bridge:
    def __init__(self, host: str, port: int, listen_port: int | None, echo: bool):
        self.addr = (host, port)
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx = None
        if listen_port:
            self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.rx.bind(("127.0.0.1", listen_port))
            self.rx.setblocking(False)
        self.echo, self.seq = echo, 0
        self.expected: Phase | None = None
        self.t0_wall = time.time()

    def send(self, msg: dict, t: float | None = None) -> None:
        self.seq += 1
        out = {"v": PROTOCOL_VERSION, "seq": self.seq, "wall": round(time.time(), 3), **msg}
        if t is not None:
            out["t_wall"] = round(self.t0_wall + t, 3)
        data = json.dumps(out, separators=(",", ":"))
        self.tx.sendto(data.encode(), self.addr)
        if self.echo:
            print(data, flush=True)

    def poll(self) -> None:
        while self.rx is not None:
            try:
                data, _ = self.rx.recvfrom(4096)
            except (BlockingIOError, OSError):
                return
            try:
                m = json.loads(data)
                if m.get("type") == "expect":
                    p = m.get("phase")
                    self.expected = None if p in (None, "none_expected") else Phase[p.upper()]
            except (ValueError, KeyError, AttributeError):
                continue


def emit_frame(br: Bridge, tr: BreathTracker, t, raw: Phase, p, level_db, send_frames: bool):
    conf = float(np.max(p)) if p is not None else 1.0
    events = tr.update(t, raw, conf, level_db)
    for e in events:  # events first, so a frame never reports a phase before its event
        br.send(e, e["t"])
    if send_frames:
        msg = {"type": "frame", "t": round(t, 3), "raw": raw.name.lower(), **tr.state()}
        if p is not None:
            msg["p"] = [round(float(x), 3) for x in p]
        if level_db is not None:
            msg["level_db"] = round(level_db, 1)
        br.send(msg, t)


def run_fake(a, br, tr):
    """Scripted breathing from a pattern: per-segment duration jitter, random dropouts."""
    rng = np.random.default_rng(a.seed)
    pat = BreathPattern.parse(a.pattern)
    t, hop = 0.0, a.hop or 0.1
    segs = []
    start = time.time()
    while a.duration <= 0 or t < a.duration:
        if not segs:  # schedule one more cycle: (phase, end time)
            end = t
            for _, ph, d in pat.segments:
                end += max(0.3, d * (1 + rng.normal(0, a.jitter)))
                segs.append((ph, end))
        ph, end = segs[0]
        if t >= end:
            segs.pop(0)
            continue
        raw = Phase.NONE if rng.random() < a.dropout else ph
        p = np.full(3, 0.1)
        p[raw] = 0.8
        level = -30.0 if raw != Phase.NONE else -60.0
        br.poll()
        emit_frame(br, tr, t, raw, p, level, not a.no_frames)
        t += hop
        if not a.fast:
            time.sleep(max(0.0, start + t - time.time()))


def run_audio(a, br, tr):
    from breathlab.audio import SR, load_wav
    from breathlab.detector import BreathDetector
    from breathlab.head import DenseHead
    from breathlab.postprocess import PhasePostProcessor, PostProcConfig
    from breathlab.yamnet import YamnetEmbedder

    head = DenseHead.load(a.head or next(p for p in (MODELS / "head_all.json", MODELS / "head_w975_botb.json")
                                         if p.exists()))
    cfg = (PostProcConfig(use_bias=False, use_prototypes=False, decision="threshold", exhale_hold_s=0.3)
           if a.breeze_rule else PostProcConfig())
    hop = a.hop or (a.input_s if a.input_s < 0.975 else 0.25)
    det = BreathDetector(YamnetEmbedder(), head, PhasePostProcessor(cfg),
                         expected_fn=lambda t: br.expected, hop_s=hop, input_s=a.input_s)
    level = [-90.0]

    def handle(chunk):
        rms = float(np.sqrt(np.mean(np.square(chunk)) + 1e-12))
        level[0] = 20 * np.log10(rms)
        br.poll()
        for f in det.push(chunk):
            emit_frame(br, tr, f.t, f.phase, f.p_raw, level[0], not a.no_frames)

    step = int(0.05 * SR)
    if a.source == "wav":
        x = load_wav(a.wav)
        for i in range(0, len(x), step):
            handle(x[i:i + step])
            if a.realtime:
                time.sleep(0.05)
        return
    import queue

    import sounddevice as sd
    q = queue.Queue()
    with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=step, device=a.device,
                        callback=lambda d, *_: q.put(d[:, 0].copy())):
        br.t0_wall = time.time()
        while True:
            handle(q.get())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["fake", "mic", "wav"], default="fake")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9763)
    ap.add_argument("--listen-port", type=int, default=9764, help="0 = do not listen for game messages")
    ap.add_argument("--print", dest="echo", action="store_true")
    ap.add_argument("--no-frames", action="store_true", help="send only phase/breath events")
    ap.add_argument("--min-dwell", type=float, default=TrackerConfig.min_dwell_s)
    ap.add_argument("--hop", type=float, default=None)
    # fake source
    ap.add_argument("--pattern", default="4-4")
    ap.add_argument("--jitter", type=float, default=0.1, help="relative sd of segment durations")
    ap.add_argument("--dropout", type=float, default=0.0, help="share of frames reported as none")
    ap.add_argument("--duration", type=float, default=0.0, help="seconds, 0 = forever")
    ap.add_argument("--fast", action="store_true", help="do not wait in real time")
    ap.add_argument("--seed", type=int, default=0)
    # audio sources
    ap.add_argument("--wav")
    ap.add_argument("--realtime", action="store_true")
    ap.add_argument("--device", default=None)
    ap.add_argument("--head", default=None)
    ap.add_argument("--input-s", type=float, default=0.975)
    ap.add_argument("--breeze-rule", action="store_true")
    a = ap.parse_args(argv)

    br = Bridge(a.host, a.port, a.listen_port or None, a.echo)
    tr = BreathTracker(TrackerConfig(min_dwell_s=a.min_dwell))
    br.send({"type": "hello", "source": a.source, "min_dwell_s": a.min_dwell,
             "input_s": None if a.source == "fake" else a.input_s})
    try:
        (run_fake if a.source == "fake" else run_audio)(a, br, tr)
    except KeyboardInterrupt:
        pass
    br.send({"type": "bye"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
