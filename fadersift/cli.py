"""Command line interface: simulate, analyse, review, report, benchmark."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from .generate import generate
from .report import render_report
from .session import SessionError, analyse
from .state import StateError, approve, preview_measurement, reject, set_disabled, undo


def _print_proposals(result: dict) -> None:
    for proposal in result["proposals"]:
        print(
            f"{proposal['id']}: {proposal['channel']} {proposal['start_s']:.2f}s-{proposal['end_s']:.2f}s "
            f"{proposal['proposed_delta_db']:+.1f} dB - {proposal['evidence']}; {proposal['reason']}"
        )
    for item in result["abstentions"]:
        print(f"abstain {item['channel']}: {item['reason']}")
    if not result["proposals"] and not result["abstentions"]:
        print("no proposals")


def _review(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if args.undo:
        print(json.dumps(undo(run_dir), indent=2))
        return 0
    if args.disable or args.enable:
        print(json.dumps(set_disabled(run_dir, disabled=args.disable), indent=2))
        return 0
    if args.approve:
        print(json.dumps(approve(run_dir, args.approve, delta_db=args.delta), indent=2))
        return 0
    if args.reject:
        print(json.dumps(reject(run_dir, args.reject), indent=2))
        return 0
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    pending = [p for p in state["proposals"] if p["status"] == "pending"]
    if not pending:
        print("no pending proposals")
        return 0
    for proposal in pending:
        preview = preview_measurement(run_dir, proposal)
        print(
            f"{proposal['id']}: {proposal['channel']} {proposal['start_s']:.2f}s-{proposal['end_s']:.2f}s "
            f"{proposal['proposed_delta_db']:+.1f} dB"
        )
        print(f"  evidence: {proposal['evidence']}; {proposal['reason']}")
        print(
            f"  interval RMS {preview['before']['rms_dbfs']} -> {preview['after']['rms_dbfs']} dBFS; "
            f"mixed peak {preview['mixed_peak_after_dbfs']:.2f} dBFS"
        )
        answer = input("  approve? [y/N] ").strip().lower()
        if answer == "y":
            approve(run_dir, proposal["id"])
            print("  approved (virtual copy only; source files unchanged)")
        else:
            reject(run_dir, proposal["id"])
            print("  rejected; virtual state unchanged")
    return 0


def _benchmark(args: argparse.Namespace) -> int:
    from .benchmark import run_benchmark

    try:
        result = run_benchmark(args.suite, Path(args.out))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: result[k] for k in ("suite", "renders", "policies", "events", "tempo", "passed")}, indent=2))
    return 0 if result["passed"] else 1


def _reanalyse(args: argparse.Namespace) -> int:
    """Analyse the virtual state of a run as a fresh session."""
    import shutil

    from .audio import write_wav
    from .state import _load, _preview

    run_dir = Path(args.run)
    state = _load(run_dir)
    preview = _preview(state)
    session_dir = Path(args.out) / "virtual-session"
    stems = session_dir / "stems"
    stems.mkdir(parents=True, exist_ok=True)
    for channel in state["channels"]:
        write_wav(stems / channel["file"], preview["channels"][channel["id"]])
    shutil.copy(state["manifest"], session_dir / "session.json")
    result = analyse(stems, session_dir / "session.json", Path(args.out))
    render_report(Path(args.out))
    _print_proposals(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fadersift", description="Offline mixing assistant")
    sub = parser.add_subparsers(dest="command", required=True)

    sim = sub.add_parser("simulate", help="generate a deterministic synthetic session")
    sim.add_argument("--scenario", default="quiet-vocal")
    sim.add_argument("--seed", type=int, default=42)
    sim.add_argument("--out", required=True)

    ana = sub.add_parser("analyse", help="analyse stems against a session manifest")
    ana.add_argument("stems")
    ana.add_argument("--manifest", required=True)
    ana.add_argument("--out", required=True)

    rev = sub.add_parser("review", help="approve, reject or undo proposals in the terminal")
    rev.add_argument("run")
    rev.add_argument("--approve", metavar="ID")
    rev.add_argument("--reject", metavar="ID")
    rev.add_argument("--undo", action="store_true")
    rev.add_argument("--disable", action="store_true")
    rev.add_argument("--enable", action="store_true")
    rev.add_argument("--delta", type=float, default=None, help="submitted step in dB (validated against limits)")

    rep = sub.add_parser("report", help="regenerate the HTML report for a run")
    rep.add_argument("run")

    rea = sub.add_parser("reanalyse", help="analyse the virtual state of a run as a fresh session")
    rea.add_argument("run")
    rea.add_argument("--out", required=True)

    exp = sub.add_parser("export", help="export before/after WAVs for the committed virtual mix")
    exp.add_argument("run")
    exp.add_argument("--out", required=True)

    ini = sub.add_parser("init", help="scan stems and generate a session manifest")
    ini.add_argument("stems")
    ini.add_argument("--out", required=True)

    val = sub.add_parser("validate", help="validate stems against a session manifest")
    val.add_argument("stems")
    val.add_argument("--manifest", required=True)

    stu = sub.add_parser("studio", help="open the local mixer dashboard")
    stu.add_argument("--work-dir", default="studio-data")
    stu.add_argument("--port", type=int, default=8765)

    bench = sub.add_parser("benchmark", help="run a benchmark suite")
    bench.add_argument("--suite", default="smoke")
    bench.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "simulate":
            print(json.dumps(generate(Path(args.out), args.scenario, args.seed), indent=2))
            return 0
        if args.command == "analyse":
            result = analyse(Path(args.stems), Path(args.manifest), Path(args.out))
            render_report(Path(args.out))
            _print_proposals(result)
            for warning in result.get("warnings", []):
                print(f"warning {warning['channel']} [{warning['class']}/{warning['status']}]: {warning['reason']}")
            tempo = result.get("tempo", {})
            if tempo.get("bpm") is None:
                print("Tempo unavailable")
            else:
                print(f"tempo: {tempo['bpm']} BPM from {tempo.get('source')}")
            return 0
        if args.command == "review":
            code = _review(args)
            try:
                render_report(Path(args.run))
            except Exception as exc:
                state = json.loads((Path(args.run) / "state.json").read_text(encoding="utf-8"))
                print(f"warning: action committed at revision {state['revision']}, report rendering failed ({exc}); run 'fadersift report' to regenerate", file=sys.stderr)
            return code
        if args.command == "report":
            print(render_report(Path(args.run)))
            return 0
        if args.command == "benchmark":
            return _benchmark(args)
        if args.command == "reanalyse":
            return _reanalyse(args)
        if args.command == "export":
            from .export import export_run

            comparison = export_run(Path(args.run), Path(args.out))
            print(json.dumps(comparison, indent=2))
            return 0
        if args.command == "init":
            from .manifest import init_manifest, scan_stems

            for row in scan_stems(Path(args.stems)):
                print(row)
            manifest = init_manifest(Path(args.stems), Path(args.out))
            print(f"wrote {args.out} with {len(manifest['channels'])} channels; "
                  "confirm roles and alignment, then set alignment_confirmed to true")
            return 0
        if args.command == "studio":
            from .studio import serve

            serve(Path(args.work_dir), args.port)
            return 0
        if args.command == "validate":
            from .manifest import validate_manifest

            manifest = validate_manifest(Path(args.stems), Path(args.manifest))
            print(f"valid: {len(manifest['channels'])} channels, alignment confirmed")
            return 0
    except (SessionError, StateError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
