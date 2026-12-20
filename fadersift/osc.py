"""Minimal OSC 1.0 codec and mixer mapping (v0.4, simulator first).

Writes are dry-run by default. A real send requires an explicit
MixerLink with dry_run=False, and every gain write is bounded by the
same step limit as offline proposals.
"""
from __future__ import annotations

import socket
import struct

MAX_STEP_DB = 3.0


def _pad(data: bytes) -> bytes:
    return data + b"\x00" * ((4 - len(data) % 4) % 4)


def encode(address: str, value: float) -> bytes:
    return _pad(address.encode() + b"\x00") + _pad(b",f\x00") + struct.pack(">f", value)


def encode_query(address: str) -> bytes:
    return _pad(address.encode() + b"\x00") + _pad(b",\x00")


def fader_to_db(value: float, profile: str = "x32") -> float:
    """Inverse of db_to_fader, for readback values."""
    if profile == "wing":
        return value
    if value >= 0.5:
        return value * 40 - 30
    if value >= 0.25:
        return value * 80 - 50
    if value >= 0.0625:
        return value * 160 - 70
    if value > 0:
        return value * 480 - 90
    return float("-inf")


def decode(packet: bytes):
    end = packet.index(b"\x00")
    address = packet[:end].decode()
    rest = packet[(end + 4) // 4 * 4:]
    if not rest.startswith(b",f"):
        raise ValueError("only float OSC messages are supported")
    value = struct.unpack(">f", rest[4:8])[0]
    return address, value


PROFILES = {
    "wing": {"port": 2223, "fader": "/ch/{ch}/fdr", "mute": "/ch/{ch}/mute"},
    "x32": {"port": 10023, "fader": "/ch/{ch:02d}/mix/fader", "mute": "/ch/{ch:02d}/mix/on"},
}


def fader_address(profile: str, channel: int) -> str:
    return PROFILES[profile]["fader"].format(ch=channel)


def db_to_fader(db: float, profile: str = "x32") -> float:
    """Encode a dB target the way each mixer expects it.

    WING takes the dB value itself as a float (-144..+10).
    X32 takes a 0..1 position with a piecewise fader law
    (0.75 = 0 dB, 0.5 = -10 dB, 1.0 = +10 dB).
    """
    import math

    if not math.isfinite(db):
        raise ValueError("fader dB must be finite")
    if profile == "wing":
        return max(-144.0, min(10.0, db))
    if db >= -10:
        return min(1.0, (db + 30) / 40)
    if db >= -30:
        return (db + 50) / 80
    if db >= -60:
        return (db + 70) / 160
    if db >= -90:
        return (db + 90) / 480
    return 0.0


class MixerLink:
    def __init__(self, profile="wing", host="127.0.0.1", port=None, dry_run=True):
        if profile not in PROFILES:
            raise ValueError(f"unknown mixer profile: {profile}")
        self.profile = profile
        self.host = host
        self.port = port or PROFILES[profile]["port"]
        self.dry_run = dry_run
        self.sent = []
        self._socket = None if dry_run else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def set_fader_db(self, channel: int, current_db: float, target_db: float) -> dict:
        step = target_db - current_db
        if abs(step) > MAX_STEP_DB:
            raise ValueError(f"step {step:.1f} dB exceeds the {MAX_STEP_DB} dB limit")
        address = fader_address(self.profile, channel)
        packet = encode(address, db_to_fader(target_db, self.profile))
        record = {"address": address, "channel": channel, "target_db": target_db,
                  "dry_run": self.dry_run}
        if not self.dry_run:
            self._socket.sendto(packet, (self.host, self.port))
        self.sent.append(record)
        return record

    def read_fader_db(self, channel: int, timeout: float = 1.0) -> float:
        """Query the mixer for the current fader level in dB."""
        if self.dry_run:
            raise ValueError("readback needs a real connection (dry_run=False)")
        address = fader_address(self.profile, channel)
        self._socket.settimeout(timeout)
        self._socket.sendto(encode_query(address), (self.host, self.port))
        packet, _ = self._socket.recvfrom(4096)
        reply_address, value = decode(packet)
        if reply_address != address:
            raise ValueError(f"unexpected readback address: {reply_address}")
        return fader_to_db(value, self.profile)

    def set_fader_checked(self, channel: int, target_db: float) -> dict:
        """Read current level from the mixer, then apply a bounded step."""
        current_db = self.read_fader_db(channel)
        record = self.set_fader_db(channel, current_db, target_db)
        record["readback_db"] = current_db
        return record

    def close(self):
        if self._socket:
            self._socket.close()


class MixerSimulator:
    """UDP listener that records OSC writes, for tests and demos."""

    def __init__(self, port=0):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", port))
        self.socket.settimeout(2.0)
        self.port = self.socket.getsockname()[1]
        self.received = []
        self.state = {}

    def poll(self):
        try:
            packet, sender = self.socket.recvfrom(4096)
        except socket.timeout:
            return None
        try:
            message = decode(packet)
        except Exception:
            end = packet.index(b"\x00")
            address = packet[:end].decode()
            value = self.state.get(address, 0.75)
            self.socket.sendto(encode(address, value), sender)
            return (address, value)
        self.received.append(message)
        self.state[message[0]] = message[1]
        return message

    def close(self):
        self.socket.close()
