# Changelog

## Unreleased - v0.1.0 candidate (not published)

- Offline rule-based mixing assistant: simulate, analyse, review, reanalyse, report, benchmark.
- Persistent-evidence balance proposals with bounded 3 dB steps and human approval.
- Durable approvals: writer lock, atomic state snapshots, revision and source-hash checks, undo, emergency disable.
- Detectors: clipping, noise floor, experimental sustained tone (opt-in), tempo with silence abstention.
- Reproducible synthetic benchmark: smoke 20, development 120, held-out 200 renders.
- Known limitations: synthetic evaluation only; tone precision 0.5 on held-out renders; no live audio, hardware control or voice commands; public name undecided (FaderSift collides with existing audio projects and the PyPI name is taken).
