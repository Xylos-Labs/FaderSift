# Mixer hardware and emulator test

FaderSift v0.4 OSC is simulator-tested. Before claiming hardware
support, run this check against an emulator, then real hardware.

## Emulator (no hardware needed)

Virtual X32 from magical-mixing-console (Apache-2.0):

```sh
git clone https://github.com/matiasbarrios/magical-mixing-console
cd magical-mixing-console/src/virtual-devices
npm install
npm run x32
```

Then, from the FaderSift checkout:

```sh
python tools/emulator_check.py --profile x32 --host 127.0.0.1
python tools/emulator_check.py --profile x32 --host 127.0.0.1 --write
```

Expected: readback prints the current channel 1 level, the write
applies a +1 dB step, and the second readback is 1 dB higher.

Other emulators: the X32 emulator by Patrick-Gilles Maillot, and
fake-wing from the wing-mcp-server repository for WING.

## Real hardware

1. Mixer and computer on the same network, speakers off, no event.
2. Readback only first: `python tools/emulator_check.py --profile wing --host <mixer-ip>`
3. One bounded step: add `--write` on an unused channel.
4. Confirm the physical fader moved and readback matches.
5. Record mixer model, firmware, date and result in the release notes.

Never run the write step during a live event.
