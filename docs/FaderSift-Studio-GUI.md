# FaderSift Studio · GUI development plan

**Xylos Labs · Proposed v0.2.0 · 20 December 2026**  
[Source repository](https://github.com/Xylos-Labs/FaderSift) · Starting point: public CLI preview v0.1.0-alpha.1

**Product goal** — A musician opens a local project, finds a quiet vocal passage, reviews a bounded correction, hears the approved result, undoes it and exports a comparison without typing a command.

This is an implementation specification. Directory names, endpoints, build scripts and performance budgets below are proposals. Inspect the current checkout before changing it. Preserve the public CLI and existing evidence. Paper work is outside this milestone.

## 1. Start here

1. Create a feature branch from the current main commit. Record the commit, Python version and existing CI results. Run the existing tests and smoke benchmark separately. Check that the disk-full test patches the renamed module.
2. Run the CLI example below in a clean directory. Keep its files as local reference fixtures. Verify that the proposal ID is vocal-1 before approval.
3. Build one usable screen using that real demo. Load the approved export, draw the timeline, switch A/B at 10 seconds and show the selected interval. Mark this fixture read-only.
4. Connect the same screen to a fresh pending run through Python. Demonstrate approve → listen → undo → export before adding secondary panels or desktop installers.

~~~sh
fadersift simulate --scenario quiet-vocal --seed 42 --out demo
fadersift analyse demo/stems --manifest demo/session.json --out runs/vocal
fadersift review runs/vocal --approve vocal-1
fadersift export runs/vocal --out previews/approved
fadersift review runs/vocal --undo
fadersift export runs/vocal --out previews/undone
~~~

**First pull request** — Include the fixture generator, a screenshot of the real comparison screen and browser tests for no autoplay, seeking, paused switching and playback continuity. Generate audio during setup. Keep private recordings and machine-specific logs out of Git.

## 2. Scope and priorities

| Priority | Deliverable | Completion test |
|---|---|---|
| P0 | Demo, import, validation, role assignment and alignment | Open a valid five-stem project and explain invalid files individually |
| P0 | Waveforms, timeline, transport, A/B and channel levels | Hear the correct revision while seeking and switching |
| P0 | Inspector, decisions, undo, disable and reanalysis | Same result as CLI, including stale requests and blocked changes |
| P0 | Save, reopen, recovery and export | Reopen the committed state and reproduce the same audio |
| P0 | Offline operation, keyboard access and local data protection | Complete the main flow with the network disconnected |
| P1 | Spectrum, project search, shortcuts editor and desktop installers | Add after the complete browser workflow passes |
| Later | Live microphone monitoring, hardware writes, learned mixing, talkback | Separate milestones with their own evaluation |

Show approved gain as a read-only indicator. Keep freehand fader edits, solo, mute and EQ out of the first build unless their monitoring and export semantics have been defined. Do not display inactive decorative controls.

## 3. Screens and interaction design

### A. Home

Show **Open project**, **Import stems** and **Try the demo** above recent projects. Each recent item shows project name, channel count, last saved time and missing-source status. Allow removing a recent entry without deleting files. The demo opens a fresh project every time.

### B. Import and setup

1. Drop files or use an accessible picker. Show file name, format, duration, sample rate and per-file validation results. Start with the existing mono PCM16, 48 kHz, equal-length WAV contract. Explain that one stereo mix cannot provide separate instrument controls.
2. Assign a unique channel ID and editable display name. Choose role, optional RMS reference and protected time ranges. Validate finite numbers, ordered intervals inside the recording and duplicate IDs.
3. Show aligned waveform starts. Require explicit confirmation of common start time. Equal duration alone cannot prove alignment. Missing reference means measurements only.
4. Show local storage requirements before copying. Allow cancellation and retry. Preserve the original recordings. Never silently trim, normalize, convert or upload them.
5. Start analysis only after validation. Show real progress by stage, using an indeterminate indicator when totals are unavailable.

### C. Studio workspace

Design at 1440 × 900 first. Use a charcoal canvas, neutral raised panels and restrained teal accents. Keep the waveform and selected proposal visually dominant.

| Region | Suggested dimensions | Content |
|---|---|---|
| Header | 52 px high | Project, saved status, revision, approval status, export |
| Transport | 56 px high | Play/pause, stop, current time, duration, Before/After, loop selection, output volume |
| Track headers | 176 px wide | Role, channel label, selected state, warning count |
| Timeline | Flexible, at least 260 px high | Shared ruler, waveform lanes, cursor, selected edit and evidence range |
| Inspector | 336 px wide | Suggested change, reference, measurements, limits, reason, actions |
| Mixer | Resizable, initially 240 px | Compact strips, playback meters, peak hold, approved gain and mono mix bus |
| Footer | 28 px high | File format, job status, playback state and errors |

At 1024–1279 px collapse the inspector into a drawer. Below 1024 px use tabs for Tracks, Mixer and Review with persistent transport. Allow horizontal track scrolling while keeping labels visible. A narrow viewport must still allow approval and undo. Support desktop browser zoom to 200%.

**Visual tokens** — Canvas #101419, panel #1A212A, border #384553, primary text #F4F7FA, secondary text #B7C3D0, active #54DFCA, warning #FFD27A and error #FF9090. Use dark text on bright buttons. Use local system fonts, tabular digits, 14–16 px body text and an 8 px spacing grid. Check contrast in the implemented states. Pair colors with icons and words.

### D. Review inspector

For a pending vocal proposal show **Vocal · 08.00–16.00 s · +3.0 dB**. Display the evidence span separately from the edit span. Show the source measurement window, target, predicted remaining shortfall, step cap and reason. Label estimates clearly. After approval replace estimates with committed measurements. Never present a channel increase as the change in the entire mix.

- **Approve** submits the exact pending ID and displayed revision. No optimistic gain changes. Disable repeated clicks while waiting.
- **Reject** records the decision and leaves playback unchanged.
- **Undo** restores the previous committed gain state. Invalidate old approval controls. Preserve history.
- **Disable approvals** invalidates pending actions while allowing playback and undo. Re-enabling requires fresh analysis.
- **Reanalyse** creates a clearly labelled descendant run. Preserve the original baseline, prior gain history and cumulative limits. Test that repeated reanalysis cannot reset caps.
- Keep warnings separate. A sustained-tone warning has no approval button. Show “Tempo unavailable” if no reliable estimate exists.

### E. Export and history

Show revision, affected channels, peak checks, destination and expected files. Produce before.wav, after.wav, comparison.json and listen.html through the existing exporter. Export only committed decisions. Refuse to overwrite a previous export. If blocked, explain the channel, limit and recovery action. Allow reopening an earlier comparison without changing project state.

## 4. Implementation architecture

Use React, TypeScript and Vite with Tailwind CSS for the UI. Use Canvas for waveform peaks and Web Audio for playback. Keep one Python implementation of analysis, validation, approval and export. Add FastAPI and an ASGI server as optional Studio dependencies. Use HTTP for commands and polling for jobs first. Add WebSockets only if polling becomes inadequate. Defer Tauri packaging until the browser version is stable.

~~~mermaid
flowchart TD
    UI[React workspace] --> API[Local Python API]
    UI --> Audio[Web Audio transport]
    API --> Jobs[Analysis and export jobs]
    API --> State[Revision and approval service]
    Jobs --> Engine[Existing Python engine]
    State --> Engine
    Engine --> Disk[Local project store]
    Disk --> Render[Revision audio and peaks]
    Render --> API
    API --> Audio
~~~

### Proposed code layout

| Path | Responsibility |
|---|---|
| fadersift/studio/app.py | Loopback launcher, session bootstrap, bundled frontend |
| fadersift/studio/contracts.py | Typed requests, responses, errors and API version |
| fadersift/studio/services.py | Adapter to actual engine functions and state locks |
| fadersift/studio/projects.py | Imports, project IDs, hashes, migrations and recovery |
| fadersift/studio/jobs.py | Bounded background queue, progress and cancellation |
| fadersift/studio/media.py | Revision audio, byte ranges and waveform peak cache |
| studio/src/features/ | Home, import, timeline, mixer, inspector and export |
| studio/src/audio/ | Shared clock, scheduling, A/B routing and disposal |
| studio/src/api/ | Typed client and error translation |
| tests/studio/ and studio/e2e/ | API integration and browser tests |

Keep layout consistent with the actual checkout. Call Python services directly. Avoid parsing CLI output or implementing DSP a second time in JavaScript. Generate TypeScript types from the API schema. Maintain one committed server state and a separate client view state for cursor, zoom, tabs and playback volume.

## 5. Local API contract

Proposed prefix is /api/v1. IDs are server-issued opaque values. Jobs return HTTP 202 with a job ID. Short reads return 200. All mutations require a valid session and an operation ID. Run mutations also require the expected revision.

| Method and path | Purpose |
|---|---|
| GET /health | App version, engine version and supported input formats |
| GET /projects | Recent local projects |
| POST /projects/demo | Generate a fresh synthetic project |
| POST /imports | Stream selected WAV files to isolated staging storage |
| POST /imports/{id}/validate | Validate metadata, roles, references and alignment |
| POST /projects | Commit a validated import, return project ID |
| GET /projects/{id} | Read manifest summary, source status and active run |
| POST /projects/{id}/analyse | Start initial analysis |
| GET /jobs/{id} and POST /jobs/{id}/cancel | Read status or request cooperative cancellation |
| GET /runs/{id} | Revision, proposals, measurements, warnings and decisions |
| POST /runs/{id}/decisions | Approve, reject, undo, disable or enable |
| POST /runs/{id}/reanalyse | Create a child run from committed state |
| GET /runs/{id}/revisions/{rev}/audio/{side} | Stream before or approved after audio |
| GET /runs/{id}/revisions/{rev}/peaks | Return min/max waveform bins by channel and zoom |
| POST /runs/{id}/exports | Render a verified comparison from a specific revision |
| GET /exports/{id}/download | Download a local comparison ZIP |

Example approval request to POST /api/v1/runs/run_42/decisions

~~~json
{
  "operation_id": "review-42-001",
  "expected_revision": 0,
  "action": "approve",
  "proposal_id": "vocal-1"
}
~~~

Example response

~~~json
{
  "run_id": "run_42",
  "revision": 1,
  "approvals_enabled": true,
  "decision": "approved",
  "media_status": "rendering",
  "job_id": "render_42_1"
}
~~~

Persist the operation result with the decision. An identical retry returns the same result. Reject reuse with a different payload. On timeout retrieve the current state before retrying. Use 409 for stale revision, 422 for invalid input or blocked gain, 403 for invalid session and 404 for missing resources. Return machine-readable code, user message and recovery action. Never return raw stack traces or private paths.

**Race test** — Two tabs attempt approval from revision 0. Exactly one commit succeeds. The other receives a conflict and refreshes. A late render response for revision 1 must never replace audio after undo creates revision 2.

## 6. Playback, meters and waveform rendering

- Use integer source sample indices and half-open intervals. Convert to seconds only at the UI boundary. Keep one transport clock. Decode both comparison buffers before enabling switching on short sessions.
- On a user gesture, resume AudioContext. Schedule both sources at the same clock time and offset. Route each through a gain node. Use complementary linear ramps over approximately 10 ms when switching correlated signals. Avoid an equal-power boost on identical material. Coalesce rapid switches.
- Pause stores the sample position. Seek and resume recreate synchronized sources. Stop resets to zero. Loop playback stays inside the chosen region. Never autoplay. Dispose nodes when projects close.
- When a revision changes, mark the previous After buffer stale. Pause, preserve position, load matching audio and require a deliberate resume. Never play old audio under a new revision label.
- Playback volume and switch ramps affect monitoring only. Keep the engine render and exported PCM unchanged. If a preview fails the existing peak checks, show the reason and block that preview.
- Precompute min/max bins at several zoom levels. Draw only visible lanes. Use time-indexed RMS and peak envelopes for per-channel playback meters. The mixed output alone cannot reconstruct per-channel levels. Label whole-file readings separately. Display silence as −∞ or a clear empty state.
- Avoid decoding every stem simultaneously. Two ten-minute mono float32 mixes at 48 kHz consume about 220 MiB before overhead. Set a measured memory budget. For larger projects, serve bounded chunks or clearly limit preview duration until streaming is tested.
- Proposed targets for a short demo on a documented test laptop are cursor response under 100 ms and A/B position drift under 20 ms after ten switches. Measure an audio marker or captured output, not just the time label. Report measured values and test hardware.

## 7. Project storage and offline operation

Store a versioned project record with project ID, display name, manifest, source hashes, active run, parent run, revision and last-opened time. Keep engine state authoritative. Save committed changes atomically. Store disposable waveform caches separately using the source hash, revision and bin size as cache keys.

- Browser imports create managed local copies. A browser file selector does not provide reusable local paths. Warn about storage use and offer explicit project removal with confirmation.
- On reopen verify identity and hashes. If audio changed, disable approvals and exports, allow relinking only after a hash match or create a new analysis. Never silently swap a source.
- After a crash restore the last valid committed state, mark incomplete jobs interrupted and discard incomplete renders. Never replay approval requests automatically.
- Bind only to loopback on an available port. Serve bundled assets from the same origin. Validate Host and Origin, use a short-lived session bootstrap and require a session-bound token for mutations. Keep tokens out of logs and persistent URLs. Disable permissive CORS.
- Restrict imports and exports to managed directories. Prevent path traversal and symlink escapes. Cap upload sizes, sample counts and concurrent jobs. Escape file names and labels. Avoid external fonts, analytics, CDNs and network uploads.

## 8. Accessibility and keyboard map

| Key | Action |
|---|---|
| Space | Play or pause |
| A / B | Select original or approved audio |
| Left / Right | Seek one second |
| Shift + Left / Right | Seek five seconds |
| L | Toggle selection loop |
| Escape | Close dialog or cancel a pending UI interaction |
| ? | Show shortcuts |

Ignore shortcuts while typing and respect native button and slider behavior. Keep approval and undo as deliberate focused actions. Include visible focus, accessible names, reduced motion, numeric alternatives to canvas levels, keyboard seeking and status announcements for decisions. Never announce every meter update.

## 9. Test matrix and release evidence

| Layer | Required tests |
|---|---|
| Existing engine | Full original suite, renamed failure injection, smoke benchmark and unchanged CLI workflow |
| API | Fresh project, validation, operation retries, concurrent approvals, stale media, disable, rollback and interrupted export |
| Import | Wrong format, duplicate IDs, unequal length, missing reference, unconfirmed alignment, missing source and cancelled copy |
| Audio | No autoplay, paused switching, rapid switching, seek, loop, project close and revision changes |
| Browser | Demo through export, keyboard navigation, 200% zoom, narrow layout and refresh during a job |
| Packaging | Clean install outside checkout, bundled assets present, offline startup, missing optional dependencies and shutdown |
| Human review | Boundary clicks, switching gaps, intelligibility and whether the engineer understands what changed |

### Golden demo checks

1. The quiet-vocal proposal is +3 dB over [8, 16) s. In the 10–12 s verification window the vocal stem changes from −26 to −23 dBFS. Its shortfall falls from 6 to 3 dB.
2. In the supplied M5 comparison the full mix moved from about −18.62 to −17.89 dBFS in that window. Treat this as fixture-specific. Never expect +3 dB on the whole mix.
3. Before approval, after rejection and after complete undo, exported before and after PCM must match. Approved output differs only inside the edit interval. Confirm source hashes are unchanged.
4. The bass reference test moves from −18 to −21 dBFS. Excess reads 6 → 3 dB. A warning-only event never offers approval.
5. Play through 7–9 s and 15–17 s continuously. Then switch at 10 s. Log browser, output device, timestamp and observed artifacts. Keep listening results separate from automated results.

### CI and packaging

Preserve the reported Ubuntu, Windows and macOS Python 3.10/3.12 matrix. Add frontend type checks, lint, unit tests, production build and browser integration tests. Start browser automation on Chromium, then check Firefox and WebKit. Record which combinations actually ran.

Target distribution commands after implementation

~~~sh
python -m pip install ".[studio]"
fadersift studio
~~~

Bundle production assets in the wheel and source distribution. End users should not need Node to launch Studio. Test the CLI-only install without web dependencies. For a later Tauri wrapper, package a matching backend per OS, wait for readiness, open the local view and shut down the child on exit. Keep installers and PyPI publication independent of the first source preview.

## 10. GitHub work queue

| Issue | Work | Depends on | Merge evidence |
|---|---|---|---|
| FS-01 | Record baseline and build real demo fixture | — | CLI logs and PCM comparison |
| FS-02 | Build responsive shell and read-only timeline | 01 | Desktop and narrow screenshots |
| FS-03 | Implement synchronized A/B transport | 02 | Browser tests and listening notes |
| FS-04 | Add local API and project store | 01 | API contracts and isolation tests |
| FS-05 | Connect approval, rejection, disable and undo | 03, 04 | Two-tab conflict test and correct revision audio |
| FS-06 | Add import, validation, reanalysis and reopen | 04, 05 | Valid and invalid stem walkthrough |
| FS-07 | Connect export and history | 05, 06 | CLI parity and immutable exports |
| FS-08 | Add playback meters and keyboard support | 03, 05 | Meter accuracy and accessibility checks |
| FS-09 | Bundle UI, extend CI and update public README | 06–08 | Clean install, screenshots and release notes |
| FS-10 | Run private musician trial and resolve blockers | 09 | Observations, fixes and known limitations |

**Start with FS-01 through FS-03.** The first demo should let someone hear the exact comparison and locate the edited passage without opening a terminal after launch. The full milestone requires an interactive approval workflow.

## 11. Definition of done

- [ ] Fresh install launches the local dashboard offline using the documented command.
- [ ] A musician can complete import → analyse → review → approve → compare → undo → export without terminal input after launch.
- [ ] CLI and GUI produce equal PCM for the same state. Stale, blocked and failed operations cannot change approved audio.
- [ ] No original file changes, unexpected playback, hidden normalization or outbound audio transfer.
- [ ] Supported environments, browser results, human listening notes and remaining limits are documented.
- [ ] The README shows an actual Studio screenshot, a short synthetic walkthrough and accurate installation instructions. Remove outdated milestone wording.
- [ ] Preserve the CLI alpha tag. Prepare a separate Studio preview tag only after owner review.

**Next milestone** — Read-only live input selection, level meters, dropout reporting and disconnect recovery. Keep mixer writes outside that first live-input build.
