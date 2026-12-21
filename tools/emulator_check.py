"""Check FaderSift OSC against a mixer emulator or real hardware.

Usage:
  python tools/emulator_check.py --profile x32 --host 127.0.0.1
  python tools/emulator_check.py --profile wing --host 192.168.1.50 --write

Readback only by default. --write applies one bounded +1 dB step on
channel 1 after reading the current level. Never run --write during
a live event.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fadersift.osc import MixerLink


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=["wing", "x32"], default="x32")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--channel", type=int, default=1)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    link = MixerLink(profile=args.profile, host=args.host, dry_run=False)
    current = link.read_fader_db(args.channel, timeout=2.0)
    print(f"readback channel {args.channel}: {current:.1f} dB")
    if args.write:
        record = link.set_fader_checked(args.channel, current + 1.0)
        print(f"wrote +1 dB step: {record}")
        print(f"readback after: {link.read_fader_db(args.channel, timeout=2.0):.1f} dB")
    link.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
