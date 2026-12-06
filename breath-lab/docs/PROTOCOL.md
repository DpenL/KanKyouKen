# Breath bridge protocol, v1

`scripts/serve.py` sends one JSON object per UDP datagram to `127.0.0.1:9763` (`--host`, `--port`).
It listens on `127.0.0.1:9764` (`--listen-port`, 0 = off) for messages from the game.
UDP on localhost was chosen because any engine can read it in a few lines, a lost packet only costs one frame, and the bridge can be swapped for an in-engine detector later without changing the game side.

## Common fields (every message)

| field | meaning |
|---|---|
| `v` | protocol version (1) |
| `seq` | message counter from 1; a gap means lost datagrams |
| `type` | `hello`, `frame`, `phase`, `breath`, `bye` |
| `wall` | sender's Unix time (s) when the message was sent |
| `t` | stream time (s) the message *describes* (not when it was sent) |
| `t_wall` | best estimate of the Unix time that `t` corresponds to. Use this to line breath up with game events. |

`t` lags `wall` by the detector delay: about 0.5 s with 0.975 s windows, about 0.1 s with 0.195 s snippets, plus `min_dwell_s` for `phase` events. A game should therefore **judge timing after the fact**. For example, store the strike's Unix time, then look up which phase covered it once the events for that moment have arrived. It should not ask "what is the phase right now?".

## Bridge → game

```jsonc
{"type":"hello","source":"fake|mic|wav","min_dwell_s":0.2,"rule":"argmax",
 "detector":{"name":"v2","kind":"v2","sample_rate":44100,"hop_s":0.2,"lag_s":0.1,...}} // once at start
{"type":"info","mic":{"device":"Headset Microphone","device_rate":48000,"rate":44100,"resampled":true}} // mic sources, after hello
{"type":"frame","t":12.3,"raw":"exhale","phase":"exhale","phase_elapsed":1.4,
 "p":[0.1,0.8,0.1],"level_db":-31.2}                                           // every hop (0.1–0.25 s)
{"type":"phase","t":11.9,"phase":"exhale","prev":"inhale","prev_duration":3.8} // confirmed change, back-dated
{"type":"breath","t":16.1,"inhale_s":3.8,"exhale_s":4.2,"cycle_s":8.0,"rate_bpm":7.5} // once per cycle
{"type":"bye"}
```

* `phase` values: `inhale`, `exhale`, `none`. `none` covers silence, holds, speech and other sounds.
* `raw` is the per-frame classifier output after the BotB/Breeze post-processing. `phase` is the debounced tracker state. Use `phase` for gameplay, and `raw` only for debugging views.
* `p` = (inhale, exhale, none) probabilities, when the source has them.
* `level_db` = RMS level of the latest audio chunk in dBFS. It is a cheap cue for shouts such as kiai, and needs no classifier. It must be calibrated per microphone.
* `breath` is emitted when the next inhale starts, so it arrives one inhale late. A hold between inhale and exhale is counted in `cycle_s`, but not in `inhale_s` or `exhale_s`.
* `hello.detector` is the detector's `describe()` (docs/DETECTORS.md); log it with every session. Absent for `fake`. (Before 7 Dec 2026, `hello` carried `input_s` instead; still protocol v1, since receivers ignore unknown fields.)
* `t` of a `frame` is the moment the decision describes, i.e. newest audio minus the detector's `lag_s` (0.1 s for v2, 0.49 s for 0.975 s YAMNet windows).
* `--no-frames` sends only `hello`, `phase`, `breath` and `bye`.

## Game → bridge

```jsonc
{"type":"expect","phase":"exhale"}   // the phase the game's pacer expects now; null = no expectation
```

With `--rule botb`, this biases the classifier toward the expected phase (×1.3 / ×0.85). Send it on every pacer change. Leave it out when the game only observes breathing and has no pacer: there is nothing to bias toward then, and biasing would make detection agree with the game rather than with the player. The `fake` source ignores it.

## Versioning

New optional fields may appear within v1; ignore unknown fields. Renamed or removed fields mean v2.
