# FaderSift - offline mixing assistant

[![CI](https://github.com/Xylos-Labs/FaderSift/actions/workflows/ci.yml/badge.svg)](https://github.com/Xylos-Labs/FaderSift/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-blue.svg)](pyproject.toml)

FaderSift is an offline, rule-based assistant for synchronized WAV
stems. It proposes gain changes for review and exports
before-and-after mixes while preserving the source files.

Public source preview v0.1.0-alpha.1 by Xylos Labs. Human listening
check on the synthetic demo passed on 2026-12-20. PyPI publication, live mixer control and real-time
audio are separate future steps.

## What v0.1 proves

An engineer loads five synchronized stems, sees where a vocal drops
below a chosen reference, inspects the evidence, and approves a small
gain change on a virtual copy. The report shows what improved, what
remains unresolved and how to undo. Source files are never modified.
There are no device writes, no network control and no automatic
playback in v0.1.

The first algorithms are signal processing and explicit rules, not a
trained model: active-window RMS against the engineer's reference,
persistent-evidence checks, bounded 3 dB steps, abstention on
silence, protected intervals and missing references.

## Quickstart

```sh
python3 -m fadersift simulate --scenario quiet-vocal --seed 42 --out demo
python3 -m fadersift analyse demo/stems --manifest demo/session.json --out runs/demo
python3 -m fadersift review runs/demo
python3 -m fadersift report runs/demo
python3 -m fadersift benchmark --suite smoke --out runs/smoke
```

Input contract: mono, 16-bit PCM WAV at 48 kHz, one file per role,
equal sample counts, alignment confirmed in the session manifest.
Levels are file levels in dBFS; they do not infer audience sound
pressure.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

## Limits

A quiet verse can be intentional. Without arrangement context the
assistant cannot distinguish an intentional drop from a fault, so
engineers can protect intervals in the manifest. Synthetic benchmark
results show recovery of known synthetic changes only. They do not
establish artistic preference, real acoustic feedback detection or
concert readiness.

## License

Apache-2.0. The only runtime dependency is NumPy.

## FaderSift Studio Demo

![FaderSift Studio](docs/assets/FaderSift-Studio-UI.gif)

![FaderSift Studio workflow](docs/assets/FaderSift-Studio.gif)

## Status

Public source preview v0.1.0-alpha.1. Milestones 1-6 are complete:
core engine, controls and safety, detector suite with a reproducible
benchmark (held-out: 40/40 fault coverage, unnecessary proposals cut
from 3.00 to 0.75 per minute), release candidate audit, audible
before/after export, and the local FaderSift Studio dashboard.
CI is green on Ubuntu, Windows and macOS with Python 3.10 and 3.12.

Roadmap: v0.2 Studio GUI polish, v0.3 real-time audio monitoring,
v0.4 digital mixer integration, v0.5 ML mixing assistant, v0.6
Sinhala and English voice assistant, v0.7 adaptive room acoustics,
v1.0 validated live sound assistant.

## Hear the approved mix

```sh
fadersift simulate --scenario quiet-vocal --seed 42 --out demo
fadersift analyse demo/stems --manifest demo/session.json --out runs/vocal
fadersift review runs/vocal --approve vocal-1
fadersift export runs/vocal --out previews/approved
fadersift review runs/vocal --undo
fadersift export runs/vocal --out previews/undone
```

Open `previews/approved/listen.html` offline to switch between
before.wav and after.wav at the same playback position.

## Import your own stems

```sh
fadersift init ./my-stems --out ./session.json
fadersift validate ./my-stems --manifest ./session.json
fadersift analyse ./my-stems --manifest ./session.json --out runs/rehearsal
```

Stems must be mono 16-bit PCM WAV at 48 kHz with equal lengths.
Confirm roles and a common start, then set alignment_confirmed to
true. Without a reference level you get measurements only.
