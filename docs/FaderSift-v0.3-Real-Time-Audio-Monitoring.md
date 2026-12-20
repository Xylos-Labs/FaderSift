# FaderSift Studio v0.3 — Real-time audio monitoring

**Xylos Labs · Implementation plan · 20 December 2026**  
[Repository](https://github.com/Xylos-Labs/FaderSift) · Target milestone v0.3.0 · Python, NumPy and vanilla JavaScript

## 1. What we are building

A musician opens Studio, selects **Live Monitor**, grants microphone access and sees the input level, peak history and frequency spectrum. A loud transient lights a warning. Disconnecting the microphone clears the readings and explains how to recover. Stop releases the device. The musician can return to the original offline project without losing a decision.

**Monitoring means visual metering in v0.3.** No microphone audio goes to speakers, headphones, files, Python, analytics or remote services. The existing offline A/B player stays separate. No automatic gain, EQ, feedback cancellation, mixer writes, voice commands or live recording.

This document describes proposed work. Targets are acceptance criteria to measure, not results already achieved.

### First issue to implement

Create a local branch from the tested Studio revision. Build one screen that can start the default microphone on a user click, display a mono RMS meter and release every media track on Stop. Before wiring the microphone, make a deterministic synthetic signal pass through the same measurement code. Demonstrate both paths without modifying the active project. Then add the remaining features below.

## 2. Decisions and priorities

**Use browser capture first.** The Studio UI already runs in a browser. Use getUserMedia for permission and input, Web Audio for signal routing, AudioWorklet for continuous block measurements and Canvas for display. Python continues serving the local app and managing offline analysis. This keeps the base install small and gives the user a visible browser permission prompt.

| Priority | Scope |
|---|---|
| P0 | Explicit start and stop, device selection, permission errors, one input device, mono or stereo meters, peak hold, near-full-scale warning, spectrum, stale-data detection and clean shutdown |
| P0 | Synthetic demo, deterministic tests, accessible interface, no feedback path, no audio persistence, offline workflow regression |
| P1 | Freeze display, peak reset, frequency cursor, resume after interruption, diagnostics summary, compact layout |
| Later | Native ASIO or multichannel interface support, calibrated SPL, simultaneous playback and capture, recording, hardware control |

Support one browser-exposed input stream at a time. Treat mono as the baseline. Show two meters only if two channels actually reach the graph. A browser device label does not establish access to independent mixer channels. If discrete WING or X32 inputs become necessary, design a separate optional native adapter with the same measurement interface. Avoid two capture engines in the first release.

## 3. Repository integration

The reviewed source snapshot uses fadersift/studio.py for HTML and the loopback HTTP server, fadersift/cli.py for the studio command and pyproject.toml for setuptools packaging. Compare against current main before patching.

| Proposed path | Responsibility |
|---|---|
| fadersift/studio.py | Preserve existing routes, add mode navigation and serve an explicit allowlist of Studio assets |
| fadersift/static/live/controller.js | State machine, permissions, lifecycle, device selection and cleanup |
| fadersift/static/live/meter-core.js | Pure measurement functions and per-channel accumulators |
| fadersift/static/live/meter-worklet.js | Input block processing, frame counts and periodic summaries |
| fadersift/static/live/view.js | Accessible controls, meter drawing and diagnostics |
| fadersift/static/live/spectrum.js | Selected-channel analyser, display scaling and peak labels |
| fadersift/static/live/demo.js | Synthetic fixtures, clearly marked as simulated |
| fadersift/static/live/live.css | Namespaced layout, theme, focus and reduced motion |
| tests/test_live_assets.py | Static routes, response types, packaging and offline compatibility |
| tests/web/ | DSP unit tests and browser integration tests using a controlled input |
| docs/live-monitor.md | Quickstart, limitations, privacy and troubleshooting |

Keep the offline dashboard working while introducing the new panel. Load the live controller only on demand. Serve JS modules as text/javascript and CSS as text/css. Keep media, export and project routes behind their existing access controls. Serve only a fixed list of non-sensitive static assets. Never expose the work directory or secrets through an asset route.

If the current build still lists only the fadersift package, merge this configuration into pyproject.toml and test both wheel and sdist.

~~~toml
[tool.setuptools.package-data]
fadersift = ["static/live/*.js", "static/live/*.css"]
~~~

Keep the existing startup command. No extra runtime framework, npm install or PyAudio driver should be required for the user.

~~~sh
python -m pip install .
fadersift studio
~~~

Open the loopback URL printed by the CLI on the machine connected to the microphone. Avoid sharing the session URL. Test a fresh installation outside the checkout so missing packaged files are caught.

## 4. Signal flow and isolation

~~~mermaid
flowchart TD
    Start[Start button] --> Permission[Browser permission]
    Permission --> Input[Selected microphone]
    Demo[Synthetic demo] --> Select[Exclusive source]
    Input --> Select
    Select --> Split[Preserve input channels]
    Split --> Meter[Meter worklet]
    Split --> FFT[Selected channel analyser]
    Meter --> Values[Scalar level summaries]
    Values --> Panel[Meter panel]
    FFT --> Plot[Spectrum canvas]
    Meter --> Zero[Silent output only]
~~~

Prefer an input-only worklet with zero outputs. Verify that it continues processing on each supported browser. Where graph pulling requires a connected sink, use a worklet that explicitly writes zeros to every output sample and a fixed zero-gain sink. Never connect the raw MediaStream source or analyser to the audio destination. Test the graph with a known nonzero input and verify that the sink receives silence. Do not add an unmute control.

Keep the existing playback element paused in live mode. Block Space, A, B and U from triggering offline actions while the live panel owns focus. Pause playback before requesting capture. On return leave it paused at the previous position. Do not modify the project revision, approved intervals, rendered audio or export history.

## 5. Device access and lifecycle

### States

| State | UI and allowed transitions |
|---|---|
| idle | No stream. Show Start and Try demo. Do not prompt on load. |
| requesting | Explain permission prompt. Disable duplicate starts. Cancel invalidates the pending request. |
| running | Show actual device, channels, analysis sample rate and live values. Allow Stop or switch. |
| demo | Label every display “Synthetic”. Never request microphone access. |
| interrupted | Clear stale values and show why. Offer Resume or choose another input. |
| error | Release resources. Explain the next action without repeated prompts. |
| stopping | Invalidate callbacks, release resources, then return to idle. |

### Start sequence

1. Check secure context, mediaDevices, getUserMedia, AudioContext and AudioWorklet availability. If unsupported, explain the limitation and keep offline mode available.
2. Start only from a user gesture. Create or resume a dedicated audio context. Request audio only. Prefer echo cancellation, noise suppression and automatic gain control off. Treat these as preferences and inspect actual track settings.
3. Use default input on first use. After permission, enumerate audioinput devices and refresh labels. For explicit selection, request that exact device. Never silently substitute another microphone.
4. Read the delivered track settings and context sample rate. Show “unknown” for unavailable settings. Use the context rate for DSP calculations. Handle 44.1 and 48 kHz without converting to the offline WAV format.
5. Load the worklet, connect the graph and require a first valid measurement before showing Running. Distinguish a silent input from a missing callback.
6. Register track ended, mute, unmute, devicechange and context state events. Use a unique generation number for every start, stop and switch. Ignore messages from earlier generations.

Illustrative constraints for the controller

~~~js
const constraints = {
  video: false,
  audio: {
    ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
    echoCancellation: { ideal: false },
    noiseSuppression: { ideal: false },
    autoGainControl: { ideal: false },
    channelCount: { ideal: 2 }
  }
};
~~~

Handle late permission responses explicitly. If Cancel or Stop happens during a prompt, increment the generation. When an obsolete request resolves, stop all returned tracks immediately. Do not rely on a timeout to dismiss the browser prompt.

### Stop and recovery

- Make Stop idempotent. Cancel animation frames and timers, detach listeners, stop every stream track, disconnect nodes, close message ports and close the dedicated context. Clear references, numeric displays and in-memory buffers.
- Run the same cleanup on failed setup, mode change, pagehide and project close. For this release, stop capture when the page becomes hidden. Explain this policy in the UI. Require a new click to restart.
- On device change, refresh the list. If the selected track ends or disappears, release it and ask the user to select a replacement. Switching devices stops the old stream before opening the next.
- Prevent duplicate active streams in one tab. If another Studio tab exists, show an advisory using a local coordination mechanism where supported. Do not claim exclusive hardware access across applications.
- Never auto-restart capture after reload, sleep, connection loss or permission revocation.

| Error | User-facing response |
|---|---|
| NotAllowedError | “Microphone access was denied. Check site permissions, then select Retry.” |
| NotFoundError | “No input was found. Connect a microphone and refresh devices.” |
| NotReadableError | “The input could not be opened. Check the device and other audio apps.” |
| OverconstrainedError | “This device cannot provide the requested settings. Select another input or use defaults.” |
| Missing worklet or rejected module | “The meter engine could not start. Microphone access has stopped.” |
| Stream interrupted | “Input interrupted. Readings cleared. Select Resume when ready.” |

## 6. Measurement specification

### Channel meters

Process normalized floating-point PCM one channel at a time. Use the actual input block length. Avoid assuming a fixed render quantum. Accumulate sample count, sum of squares, maximum absolute sample, near-rail count and longest consecutive near-rail run across blocks. Avoid per-sample allocations, logging, network requests and file operations on the audio thread.

| Quantity | Proposed definition |
|---|---|
| RMS | 20 × log10(sqrt(sum(x²) / N)) over each 100 ms measurement interval |
| Sample peak | 20 × log10(max(abs(x))) over the same interval |
| Silence | Return null for zero amplitude, display −∞ dBFS, keep the graph active |
| Peak hold | Highest sample peak over the preceding 1.5 s, with a manual reset |
| Near full scale | Amber indicator at or above −3 dBFS sample peak |
| Possible clipping | Flag three or more consecutive samples with absolute magnitude ≥ 0.999. Count isolated hits separately. Preserve runs across block boundaries. |
| Over range | Count samples above absolute 1.0 without clamping the measured value |
| Channel imbalance | Optional absolute difference between active left and right RMS values. Suppress when either channel is silent. |

These are display defaults. Sample peaks do not measure true peak, perceived loudness, sound pressure or hearing exposure. A near-rail run is a warning and cannot prove analog clipping. Do not change microphone gain. Do not reuse the offline −1 dBFS export limit as a live control rule.

Use non-overlapping 100 ms summaries in the first implementation. Split a block if it crosses the interval boundary. Send about ten messages per second to the UI. Draw smoothly with requestAnimationFrame and an optional display-only decay. Keep numerical results independent of animation. Report invalid inputs without propagating NaN or Infinity into JSON.

### Spectrum

Use an AnalyserNode on the selected channel. Start with fftSize 4096, smoothingTimeConstant 0.65, and a logarithmic display from 20 Hz to min(20 kHz, sampleRate / 2). Bin spacing is sampleRate / fftSize, about 11.72 Hz at 48 kHz. Display frequency, relative magnitude and selected channel. Skip DC when reporting the strongest bin. Never infer pitch from silence. Use an analyser-specific label for spectral magnitude, separate from channel RMS.

Draw at a target of 20–30 frames per second while visible. Reuse typed arrays and scale canvas backing resolution for device pixel ratio. For multiple bins per pixel, preserve prominent peaks. Freeze holds the displayed graph only. Keep an obvious “Microphone active” indicator and a working Stop button while frozen. If this is confusing, defer Freeze to a later build.

### Health and timing

Track worklet frame index, processed sample count, summary sequence, message arrival time, track state and context state. Flag a stale display after 500 ms without a summary while visible. Clear level values after one second without updates. If no valid data arrives for two seconds, stop and offer recovery.

Separate observed input interruptions, missing summaries, delayed UI updates and stream restarts. A busy browser thread can delay messages even when input is intact. Do not present these counters as measured hardware dropouts or end-to-end audio latency. Record callback gaps only when supported by actual timing evidence.

## 7. Internal contracts

The browser owns live state. No new microphone upload route or WebSocket is required. The controller should expose start, stop, switchDevice, startDemo, resetPeakHold and dispose. Route every state change through one controller.

Example worklet message with illustrative values

~~~json
{
  "type": "levels",
  "generation": 3,
  "sequence": 42,
  "sampleRate": 48000,
  "startFrame": 196800,
  "frames": 4800,
  "channels": [
    {
      "index": 0,
      "rmsDbfs": -15.01,
      "peakDbfs": -12.0,
      "nearRailSamples": 0,
      "possibleClipEvents": 0
    }
  ]
}
~~~

The message contains only scalar metrics. Do not send PCM blocks to the main UI for metering. Keep FFT arrays inside the browser. Never persist raw audio, device IDs, device names, tokens or live measurements by default. An optional user-initiated diagnostic export may contain app version, browser family, rates, channel count, summary gaps and error categories. Show the contents before saving.

## 8. Studio interface

Reuse the current dark dashboard and existing typography. Add a clear mode selector for Offline Studio and Live Monitor. Keep Stop visible at all screen sizes.

| Region | Content |
|---|---|
| Top bar | Mode, active indicator, elapsed time, Start or Stop, device selector |
| Input card | Device label, mono/stereo status, context rate, processing settings and permission help |
| Meter panel | Large horizontal bars with −60, −48, −36, −24, −18, −12, −6, −3 and 0 dBFS marks, exact RMS and peak values |
| Spectrum | Frequency grid, selected channel, strongest bin and freeze status |
| Health panel | Last valid update, interruptions, delayed updates and reset peak button |
| Footer | “Local visual monitoring only. No recording or speaker output.” |

On narrow screens put Stop first, stack channel meters, then show the spectrum and health panel. Add text labels alongside color. Use native buttons and select elements with keyboard focus. Ignore global shortcuts in editable fields or when a button has focus. Escape stops live capture when no modal is open. Do not announce every meter update to screen readers. Announce only state transitions and meaningful warnings. Respect reduced motion.

## 9. Deterministic fixtures and acceptance tests

Create browser-local signals. Never route synthetic tones to speakers. Feed the same samples directly to the pure DSP module in unit tests. Generate at both 44.1 and 48 kHz. Test multiple block sizes including sizes that do not divide a 100 ms interval.

| Test input | Required outcome |
|---|---|
| Digital silence for 3 s | No warning, null dBFS, healthy summaries and no dominant pitch |
| 1 kHz sine at −12 dBFS peak | Peak near −12 and RMS near −15.01 dBFS, tolerances ±0.1 dB. Spectrum peak within one FFT bin. |
| Stereo left −12 and right −24 dBFS peak | Separate peaks and 12 dB RMS difference within ±0.2 dB |
| One isolated full-scale sample | Near-rail count increments without a sustained clipping event |
| Three rail samples crossing a block boundary | Exactly one possible-clipping event, no repeated counts during a continuous run |
| Single transient followed by silence | Peak held for the configured interval and eventually clears |
| Invalid numerical sample | Diagnostics increment, no invalid UI values, later windows recover |
| Missing input versus silence | Missing callbacks trigger stale state. A silent connected input stays healthy. |
| Cancel while permission is pending | Late stream is immediately released, no running indicator |
| Disconnect then select new device | Old levels clear and old messages cannot overwrite the new stream |
| Start and stop 20 times | No live tracks, duplicate timers, accumulating contexts or unhandled errors after stop |
| Switch offline → live → offline | Playback stays paused, original project revision and export hashes unchanged |

### Browser automation

Use a test-only device adapter or browser fake microphone. Keep the production permission path intact. Use mocked rejection for denial, missing device and busy device. Exercise rapid start/stop, tab hiding, interruption, retry, invalid settings and a second session. Verify that no live capture requests hit the Python server. Check that ordinary browser assets still load while network access outside loopback is blocked.

### Human hardware trial

Run on at least one laptop microphone and, when available, one USB input. Record the tested OS, browser, input type and app revision. Never collect private recordings.

1. Open Studio offline. Confirm no prompt or active microphone indicator before Start.
2. Start with the default input. Speak normally, pause and observe the level change. Do not use loud test sounds to force clipping.
3. Check that no microphone audio comes out of speakers. Verify the offline player remains paused.
4. If a USB input is available, disconnect it while running. Confirm the panel clears and no other input starts automatically.
5. Press Stop. Confirm all tracks ended and check browser device indicators. Repeat after switching tabs and closing Studio.
6. Save pass, fail or untested for each observation. A fake device test alone cannot certify hardware behavior.

## 10. Performance budgets

These are proposed engineering targets for a documented reference machine. Collect real measurements before claiming performance.

| Metric | Target |
|---|---|
| First meter reading after permission and graph readiness | Within 500 ms |
| Summary cadence | Approximately 10 per second |
| Display freshness | 95th percentile under 250 ms during a foreground 10-minute run |
| Spectrum refresh | At least 20 FPS under normal load on the reference machine |
| Stop | All owned tracks ended within 1 s of user action |
| Long run | 30 minutes with no crash, unbounded queue or persistent memory growth |
| Disk use | No new audio files or live-session logs containing microphone data |

Use monotonic timestamps. Measure display freshness independently of hardware input latency. Record CPU and memory at start, 10 minutes and 30 minutes. If the UI falls behind, discard obsolete display updates, reduce spectrum redraw frequency and keep Stop responsive.

## 11. CI, packaging and release

Preserve existing Python tests and the offline smoke benchmark across the supported matrix. Add a separate frontend testing job. Node can be a development-only dependency. Do not require Node to run the installed Studio.

| Job | Evidence |
|---|---|
| Engine regression | Existing tests and benchmark exit codes, including offline preview and export |
| Asset packaging | Wheel and sdist contain live JS and CSS. Installed application serves the correct MIME types outside checkout. |
| DSP unit tests | Deterministic numerical results at both sample rates and varied block boundaries |
| Chromium integration | Synthetic mode, mocked permission errors, fake input, state transitions, cleanup and offline isolation |
| Additional browsers | Firefox and WebKit results where available. List actual browser and OS combinations. |
| Hardware trial | Separate manual checklist. Document any device or platform not tested. |

Suggested local baseline from a clean environment. The last two lines are development scripts to create in the frontend test package.

~~~sh
python -m pip install -e .
python -m unittest discover -s tests -v
fadersift benchmark --suite smoke --out runs/v03-smoke
python -m pip install build
python -m build
npm run test:live
npm run test:browser
~~~

Before tagging, update the package version, README, changelog and help text. Publish a screenshot from a real running build. Use a clearly labelled synthetic demo for a public GIF. Include permission troubleshooting and a browser compatibility table. Never expose a session URL in a screenshot. Keep the existing CLI and Studio release tags intact.

## 12. GitHub issue backlog

Use FS-11 onward as proposed labels following FS-01 through FS-10. Check for existing duplicates first.

| Issue | Deliverable | Depends on | Merge evidence |
|---|---|---|---|
| FS-11 | Baseline, dedicated Live Monitor tab and packaged static assets | Existing Studio | Clean wheel install and offline regression |
| FS-12 | Pure RMS, peak, near-rail and peak-hold logic | 11 | Numerical fixture tests |
| FS-13 | AudioWorklet and silent synthetic demo | 12 | Correct readings, silent sink and active demo badge |
| FS-14 | Default microphone, permissions and Stop | 13 | No prompt on load, first reading and complete cleanup |
| FS-15 | Device selector, stereo routing and actual settings | 14 | No duplicated mono channels or silent fallback |
| FS-16 | Spectrum, responsive meters and keyboard access | 13–15 | Screenshot, frequency test and keyboard walkthrough |
| FS-17 | Interrupted input, stale display and recovery | 14–15 | Disconnect, late response and repeated lifecycle tests |
| FS-18 | Privacy and offline isolation review | 14–17 | Network trace, unchanged project state and no audio files |
| FS-19 | Browser matrix, hardware trial and performance report | 16–18 | Recorded results with limitations |
| FS-20 | Documentation, demo GIF and release candidate | 19 | Owner-reviewed checklist and change log |

### Delivery sequence

- **Build A — FS-11 to FS-13.** Run the synthetic demo without a microphone prompt. Stop here to verify the measurement math and silent routing.
- **Build B — FS-14 to FS-15.** Demonstrate a laptop microphone and release it reliably. No advanced charts are needed for this checkpoint.
- **Build C — FS-16 to FS-18.** Finish the visual workflow and recovery paths. Confirm that live mode cannot modify offline decisions.
- **Build D — FS-19 to FS-20.** Collect compatibility evidence, document limitations and prepare a candidate. Keep publishing as a separate owner action.

## 13. Definition of done

- [ ] Fresh Studio installation includes all live assets and starts without additional runtime tooling.
- [ ] Start requires user action. Input selection is clear. Stop, cancel, mode switch and page close all release capture.
- [ ] Synthetic and real input modes are clearly distinguished. No audio monitoring output, raw audio storage or automatic mixer control exists.
- [ ] RMS, peak, spectrum and warning tests pass at both sample rates.
- [ ] Stale readings clear. No silent microphone substitution occurs.
- [ ] At least one real input completes a documented start → meter → stop trial. Untested platforms are identified.
- [ ] Existing offline approve, undo, A/B and export behavior remains covered. Track the earlier paused-seek issue separately.
- [ ] Save test summaries, clean-install output, measurements, screenshots and manual notes under a local evidence/v03 directory. Exclude private paths and device identifiers from shared artifacts.
- [ ] Public documentation describes only capabilities actually demonstrated.

**Next decision after v0.3** — Review whether users need a native multichannel input adapter or read-only mixer telemetry. Keep all hardware writes outside this milestone.
