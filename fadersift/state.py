"""Durable approvals, rejection, undo and the decision event log.

One authoritative state file per run (state.json) holds proposals,
virtual gains, the disable flag, a monotonic revision and ordered
decision events. Commits write a temporary snapshot in the same
directory, flush it, then atomically replace the previous snapshot
under a per-run writer lock. A blocked attempt is logged as an event
without changing the mix or the revision. Source files are never
modified and nothing is written to any device.
"""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .audio import measure, peak_dbfs, sha256_file, window_slice
from .session import MAX_CUMULATIVE_DB, MAX_STEP_DB, PEAK_CEILING_DBFS, load_session

MIN_EDIT_SPACING_S = 5.0


class StateError(ValueError):
    pass


@contextmanager
def _writer_lock(run_dir: Path):
    run_dir.mkdir(parents=True, exist_ok=True)
    handle = (run_dir / ".writer.lock").open("a+")
    try:
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except ImportError:  # Windows
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        yield
    finally:
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except ImportError:
            import msvcrt

            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        handle.close()


def _load(run_dir: Path) -> dict:
    try:
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"cannot read run state in {run_dir}: {exc}") from exc
    state.setdefault("events", [])
    return state


def _atomic_write_json(path: Path, data) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _commit(run_dir: Path, state: dict, record: dict, bump_revision: bool = True) -> dict:
    revision_before = state["revision"]
    if bump_revision:
        state["revision"] += 1
    record = {
        "sequence": len(state["events"]) + 1,
        "run_id": state["run_id"],
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "revision_before": revision_before,
        "revision_after": state["revision"],
        **record,
    }
    state["events"].append(record)
    try:
        _atomic_write_json(run_dir / "state.json", state)
    except OSError as exc:
        state["events"].pop()
        state["revision"] = revision_before
        raise StateError(f"snapshot write failed, state unchanged at revision {revision_before}: {exc}") from exc
    try:  # derived export; the state file above is authoritative
        _atomic_write_json(run_dir / "decisions.json", state["events"])
    except OSError:
        pass
    return record


def _blocked(run_dir: Path, state: dict, proposal: dict | None, reason_code: str, message: str):
    record = {
        "action": "approve",
        "result": "blocked",
        "decision": "blocked",
        "reason_code": reason_code,
        "reason": message,
        "proposal": None if proposal is None else proposal["id"],
        "channel": None if proposal is None else proposal["channel"],
        "sample_range": None if proposal is None else [proposal.get("start_sample"), proposal.get("end_sample")],
    }
    try:
        _commit(run_dir, state, record, bump_revision=False)
    except StateError:
        pass
    raise StateError(message)


def _preview(state: dict, extra_gain: dict | None = None) -> dict:
    session = load_session(Path(state["stems_dir"]), Path(state["manifest"]))
    gains = list(state["virtual_gains"]) + ([extra_gain] if extra_gain else [])
    mixed = np.zeros(session["samples"], dtype=np.float64)
    source_mixed = np.zeros(session["samples"], dtype=np.float64)
    per_channel = {}
    source = {}
    for channel in session["channels"]:
        source[channel["id"]] = channel["samples"]
        source_mixed += channel["samples"]
        samples = channel["samples"].copy()
        for gain in gains:
            if gain["channel"] != channel["id"]:
                continue
            start = int(gain.get("start_sample", round(gain["start_s"] * 48000)))
            end = int(gain.get("end_sample", round(gain["end_s"] * 48000)))
            samples[start:end] *= 10.0 ** (gain["delta_db"] / 20.0)
        per_channel[channel["id"]] = samples
        mixed += samples
    return {"channels": per_channel, "mixed": mixed, "source": source, "source_mixed": source_mixed, "session": session}


def preview_measurement(run_dir: Path, proposal: dict) -> dict:
    state = _load(run_dir)
    before = _preview(state)
    gain = {
        "channel": proposal["channel"],
        "start_s": proposal["start_s"],
        "end_s": proposal["end_s"],
        "start_sample": proposal.get("start_sample"),
        "end_sample": proposal.get("end_sample"),
        "delta_db": proposal["proposed_delta_db"],
    }
    after = _preview(state, gain)
    channel_before = window_slice(before["channels"][proposal["channel"]], proposal["start_s"], proposal["end_s"])
    channel_after = window_slice(after["channels"][proposal["channel"]], proposal["start_s"], proposal["end_s"])
    return {
        "before": measure(channel_before),
        "after": measure(channel_after),
        "mixed_peak_before_dbfs": peak_dbfs(before["mixed"]),
        "mixed_peak_after_dbfs": peak_dbfs(after["mixed"]),
        "channel_peak_after_dbfs": peak_dbfs(after["channels"][proposal["channel"]]),
        "channel_peak_before_dbfs": peak_dbfs(before["channels"][proposal["channel"]]),
    }


def _find_proposal(state: dict, proposal_id: str) -> dict:
    for proposal in state["proposals"]:
        if proposal["id"] == proposal_id:
            return proposal
    raise StateError(f"unknown proposal: {proposal_id}")


def _check_source_hashes(state: dict) -> str | None:
    for channel in state["channels"]:
        path = Path(state["stems_dir"]) / channel["file"]
        try:
            current = sha256_file(path)
        except OSError as exc:
            return f"source file unreadable ({channel['file']}): {exc}; fresh analysis required"
        if current != channel["sha256"]:
            return f"source hash changed for {channel['file']}; stale action refused, fresh analysis required"
    return None


def _cumulative_exceeds(state: dict, candidate: dict) -> bool:
    points = {candidate["start_s"], candidate["end_s"]}
    overlapping = []
    for gain in state["virtual_gains"]:
        if gain["channel"] != candidate["channel"]:
            continue
        if gain["start_s"] < candidate["end_s"] and gain["end_s"] > candidate["start_s"]:
            overlapping.append(gain)
            points.add(max(gain["start_s"], candidate["start_s"]))
            points.add(min(gain["end_s"], candidate["end_s"]))
    ordered = sorted(points)
    for left, right in zip(ordered, ordered[1:]):
        midpoint = (left + right) / 2.0
        total = candidate["delta_db"] + sum(
            g["delta_db"] for g in overlapping if g["start_s"] <= midpoint < g["end_s"]
        )
        if abs(total) > MAX_CUMULATIVE_DB + 1e-9:
            return True
    return False


def approve(
    run_dir: Path,
    proposal_id: str,
    expected_revision: int | None = None,
    delta_db: float | None = None,
) -> dict:
    with _writer_lock(run_dir):
        state = _load(run_dir)
        proposal = _find_proposal(state, proposal_id)
        if expected_revision is not None and expected_revision != state["revision"]:
            _blocked(run_dir, state, proposal, "stale_revision",
                     f"stale approval: expected revision {expected_revision}, state is at {state['revision']}; conflict, reload and retry")
        if state["disabled"]:
            _blocked(run_dir, state, proposal, "disabled",
                     "assistant is disabled; approvals are blocked until re-enabled and a fresh analysis is run")
        if proposal["status"] != "pending":
            _blocked(run_dir, state, proposal, "not_pending",
                     f"proposal {proposal_id} is already {proposal['status']}")
        hash_error = _check_source_hashes(state)
        if hash_error:
            _blocked(run_dir, state, proposal, "source_changed", hash_error)
        delta = proposal["proposed_delta_db"] if delta_db is None else float(delta_db)
        if abs(delta) > MAX_STEP_DB + 1e-9:
            _blocked(run_dir, state, proposal, "step_limit",
                     f"submitted step {delta:+.1f} dB exceeds the {MAX_STEP_DB:.0f} dB step limit")
        for other in state["proposals"]:
            if other["id"] == proposal_id or other["status"] != "pending":
                continue
            if other["channel"] == proposal["channel"] and other["start_s"] < proposal["end_s"] and other["end_s"] > proposal["start_s"]:
                _blocked(run_dir, state, proposal, "overlapping_pending",
                         f"overlapping pending edit {other['id']} on the same channel; resolve it first")
        session = load_session(Path(state["stems_dir"]), Path(state["manifest"]))
        for channel in session["channels"]:
            if channel["id"] != proposal["channel"]:
                continue
            for interval in channel.get("protected_intervals", []):
                if proposal["start_s"] < float(interval[1]) and proposal["end_s"] > float(interval[0]):
                    _blocked(run_dir, state, proposal, "protected",
                             "proposal overlaps a protected interval; protected by engineer")
        for gain in state["virtual_gains"]:
            if gain["channel"] == proposal["channel"] and abs(proposal["start_s"] - gain["start_s"]) < MIN_EDIT_SPACING_S - 1e-9:
                _blocked(run_dir, state, proposal, "edit_spacing",
                         f"same-channel edits must start at least {MIN_EDIT_SPACING_S:.0f} s apart on the session timeline")
        candidate = {
            "proposal": proposal_id,
            "channel": proposal["channel"],
            "start_s": proposal["start_s"],
            "end_s": proposal["end_s"],
            "start_sample": proposal.get("start_sample"),
            "end_sample": proposal.get("end_sample"),
            "delta_db": delta,
        }
        if _cumulative_exceeds(state, candidate):
            _blocked(run_dir, state, proposal, "cumulative_limit",
                     f"cumulative change would exceed {MAX_CUMULATIVE_DB:.0f} dB on part of this interval")
        preview = preview_measurement(run_dir, {**proposal, "proposed_delta_db": delta})
        peaks = [preview["mixed_peak_after_dbfs"], preview["channel_peak_after_dbfs"]]
        if any(p is not None and p > PEAK_CEILING_DBFS for p in peaks):
            which = "summed preview" if preview["mixed_peak_after_dbfs"] is not None and preview["mixed_peak_after_dbfs"] > PEAK_CEILING_DBFS else "channel preview"
            _blocked(run_dir, state, proposal, "peak_ceiling",
                     f"{which} peak would exceed {PEAK_CEILING_DBFS} dBFS ceiling")
        proposal["status"] = "approved"
        for other in state["proposals"]:
            if other["id"] != proposal_id and other["status"] == "pending":
                other["status"] = "stale"
        state["virtual_gains"].append(candidate)
        return _commit(
            run_dir,
            state,
            {
                "action": "approve",
                "result": "applied",
                "decision": "approved",
                "reason_code": "approved_by_engineer",
                "proposal": proposal_id,
                "channel": proposal["channel"],
                "interval_s": [proposal["start_s"], proposal["end_s"]],
                "sample_range": [proposal.get("start_sample"), proposal.get("end_sample")],
                "evidence": proposal["evidence"],
                "delta_db": delta,
                "old_gain_db": 0.0,
                "new_gain_db": delta,
                "preview": preview,
                "remaining_error_db": round(abs(proposal["measured_deviation_db"]) - abs(delta), 3),
            },
        )


def reject(run_dir: Path, proposal_id: str) -> dict:
    with _writer_lock(run_dir):
        state = _load(run_dir)
        proposal = _find_proposal(state, proposal_id)
        if proposal["status"] != "pending":
            raise StateError(f"proposal {proposal_id} is already {proposal['status']}")
        proposal["status"] = "rejected"
        return _commit(
            run_dir,
            state,
            {"action": "reject", "result": "applied", "decision": "rejected",
             "reason_code": "rejected_by_engineer", "proposal": proposal_id,
             "channel": proposal["channel"],
             "sample_range": [proposal.get("start_sample"), proposal.get("end_sample")],
             "reason": "rejected by engineer"},
        )


def undo(run_dir: Path) -> dict:
    """Undo restores the preceding gain state as a new revision. It never
    reactivates a consumed proposal and never re-enables approvals."""
    with _writer_lock(run_dir):
        state = _load(run_dir)
        if not state["virtual_gains"]:
            raise StateError("nothing to undo")
        gain = state["virtual_gains"].pop()
        for proposal in state["proposals"]:
            if proposal["id"] == gain["proposal"]:
                proposal["status"] = "undone"
        return _commit(
            run_dir,
            state,
            {"action": "undo", "result": "applied", "decision": "undo",
             "reason_code": "undo_by_engineer", "proposal": gain["proposal"],
             "channel": gain["channel"], "delta_db": -gain["delta_db"],
             "old_gain_db": gain["delta_db"], "new_gain_db": 0.0,
             "sample_range": [gain.get("start_sample"), gain.get("end_sample")]},
        )


def set_disabled(run_dir: Path, disabled: bool) -> dict:
    with _writer_lock(run_dir):
        state = _load(run_dir)
        state["disabled"] = disabled
        invalidated = []
        if disabled:
            for proposal in state["proposals"]:
                if proposal["status"] == "pending":
                    proposal["status"] = "invalidated"
                    invalidated.append(proposal["id"])
        return _commit(
            run_dir,
            state,
            {"action": "disable" if disabled else "enable", "result": "applied",
             "decision": "disabled" if disabled else "enabled",
             "reason_code": "engineer_control",
             "invalidated_proposals": invalidated,
             "reason": "pending approvals invalidated; undo preserved" if disabled
             else "re-enabled; fresh analysis required before new approvals"},
        )
