# FaderSift - offline mixing assistant

FaderSift is an offline, rule-based assistant for synchronized WAV
stems. It proposes gain changes for review and exports
before-and-after mixes while preserving the source files.

Public source preview v0.1.0-alpha.1 by Xylos Labs. Human listening
check on the synthetic demo is still pending; no audio-quality claim
is made yet. PyPI publication, live mixer control and real-time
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

Apache-2.0 for original code, pending dependency review before any
public release.

## Milestone status

Milestone 1 (end-to-end demo) and Milestone 2 (controls, safety and
reporting) are complete locally: durable approvals with a writer lock
and atomic state snapshots, step/cumulative/spacing/peak limits,
emergency disable, undo that never reactivates a consumed proposal,
source-versus-preview comparison in the report, and benchmark
validity checks. No public release until Milestone 3 completes with
reproducible benchmark results.

Milestone 3 (detector suite and reproducible benchmark) is complete
locally: loud-bass correction, clipping and noise-floor warnings,
experimental sustained-tone warning (opt-in per channel, precision
0.5 on held-out synthetic renders because held notes look identical),
tempo estimation with silence abstention, mixed-fault handling, and
smoke/development/held-out benchmark suites (20/120/200 renders).
Held-out: persistence and single-window rules both covered 40/40
faults with 3.0 dB mean improvement; persistence cut unnecessary
intentional-accent edits from 3.0 to 0.75 per minute. Publication
remains a separate decision after benchmark review.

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
