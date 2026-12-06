import json
import socket
import subprocess
import sys
from pathlib import Path

from breathlab.events import BreathTracker, TrackerConfig
from breathlab.phases import Phase

ROOT = Path(__file__).resolve().parent.parent


def feed(tr, seq, hop=0.1):
    """seq: list of (phase, seconds). Returns all events."""
    out, t = [], 0.0
    for ph, dur in seq:
        for _ in range(int(round(dur / hop))):
            out += tr.update(t, ph)
            t += hop
    return out


def test_debounce_and_backdating():
    tr = BreathTracker(TrackerConfig(min_dwell_s=0.2))
    ev = feed(tr, [(Phase.NONE, 1.0), (Phase.INHALE, 0.1), (Phase.NONE, 0.5), (Phase.INHALE, 2.0)])
    phases = [e for e in ev if e["type"] == "phase"]
    assert len(phases) == 1                      # the 0.1 s blip is ignored
    assert phases[0]["phase"] == "inhale"
    assert abs(phases[0]["t"] - 1.6) < 1e-6      # back-dated to where the inhale began


def test_breath_cycle_with_hold():
    tr = BreathTracker(TrackerConfig(min_dwell_s=0.2))
    seq = [(Phase.INHALE, 4), (Phase.NONE, 1), (Phase.EXHALE, 5)] * 3
    ev = feed(tr, seq)
    breaths = [e for e in ev if e["type"] == "breath"]
    assert len(breaths) == 2                     # a cycle is reported when the next inhale starts
    b = breaths[0]
    assert abs(b["inhale_s"] - 4) < 0.15 and abs(b["exhale_s"] - 5) < 0.15
    assert abs(b["cycle_s"] - 10) < 0.15 and abs(b["rate_bpm"] - 6) < 0.1


def test_state_reports_elapsed():
    tr = BreathTracker(TrackerConfig(min_dwell_s=0.2))
    feed(tr, [(Phase.EXHALE, 2.0)])
    s = tr.state()
    assert s["phase"] == "exhale" and 1.6 < s["phase_elapsed"] < 2.0


def test_serve_fake_sends_protocol_messages():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(5)
    port = rx.getsockname()[1]
    subprocess.run([sys.executable, str(ROOT / "scripts" / "serve.py"), "--source", "fake", "--fast",
                    "--duration", "30", "--jitter", "0", "--no-frames", "--port", str(port), "--listen-port", "0"],
                   check=True, timeout=60)
    msgs = []
    rx.settimeout(0.5)
    try:
        while True:
            msgs.append(json.loads(rx.recvfrom(65536)[0]))
    except socket.timeout:
        pass
    types = [m["type"] for m in msgs]
    assert types[0] == "hello" and types[-1] == "bye"
    assert all(m["v"] == 1 for m in msgs)
    assert [m["seq"] for m in msgs] == list(range(1, len(msgs) + 1))
    breaths = [m for m in msgs if m["type"] == "breath"]
    assert len(breaths) >= 2 and all(abs(b["rate_bpm"] - 7.5) < 0.5 for b in breaths)
