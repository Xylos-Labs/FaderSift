# FaderSift Studio · Multitrack workspace

**Design handoff for the existing Python and vanilla JavaScript app**

![Studio playback and mix review](FaderSift-Studio-UI.gif)

## Run the prototype

Download FaderSift-Studio.html and open it in a desktop browser. Start at low speaker volume. No installation, microphone permission or internet connection is needed. Press Play to start the original 16-second synthetic piece Night Transit. The GIF is a silent, time-compressed screen capture.

1. Click the timeline near 4 seconds. Select Apply +3 dB and compare B (Before) with A (After) during seconds 4–12. U undoes this single demo suggestion.
2. Use M to mute a track and S to solo one or several tracks. The eight matching sliders change the working mix. Reset mix clears those settings and the suggestion.
3. Use Space for playback and the left and right arrows to seek by a second. Stop returns to the beginning. Loop starts enabled.
4. Export WAV saves the current side with the current fader, mute and solo settings. Output volume changes listening level only. Lower gains if export exceeds the −1 dBFS sample peak ceiling.

This standalone design prototype uses generated audio, a scripted suggestion and memory-only changes. Its 32 kHz mono export is for demonstration. It does not read projects, persist approvals, capture microphones or replace the production engine. Meters are visual indicators. The animation is not a microphone recording.

## Design system

| Area | Desktop specification |
|---|---|
| Header | 52 px. FaderSift identity, project, source badge and reset |
| Transport | 59 px. Stop, play, loop, timecode, tempo, A/B, listening level, export |
| Arrangement | 228 px pinned track headers, 36 px ruler, 51 px lanes, shared playhead |
| Lower dock | Mixer 30%, frequency plot 44%, review 26%. Maintain selected track color throughout |
| Footer | Mode, duration, shortcuts and format |

Use a #101319 canvas, #1B2029 panels, #343C49 dividers and #63F3C1 active state. Preserve per-track hues across timeline, mixer and selection. Never encode mute or warning state by hue alone. Target 1280 × 830. The prototype uses a desktop minimum width of 1030 px. For narrower production screens collapse the dock into Mixer, Spectrum and Review tabs. Keep transport and track labels pinned while the timeline scrolls.

## Implementation sequence for the repository

### UI-01 · Preserve existing behavior

Branch from the tested Studio revision. Keep fadersift studio, the Python analysis and export services, project import, alignment confirmation, existing safety checks and CLI tests. Keep this HTML under examples/ as a reference. Do not replace studio.py with it. Place the GIF beside this document or update its relative path.

### UI-02 · Render real tracks

Separate layout CSS, transport, timeline, mixer and review modules into packaged static assets. Use stable channel IDs. Supply per-track peak bins from the actual session. Request visible ranges at the current zoom. Do not reuse the summed waveform for each lane. Draw empty spans only when data supports them. Keep a seconds ruler unless tempo is known. Use a shared sample index for seeking and highlights. Keep edit spans distinct from analysis evidence.

### UI-03 · Integrate transport

Use synchronized decoded buffers or an equivalent shared clock. Keep B for Before and A for After. Test a paused seek to 10 s and ten rapid switches. Crossfade monitoring only. Invalidate stale After audio on undo, import and revision change. Compute the true per-channel RMS and peak envelopes from source data. Label the spectrum by the actual signal point and sample rate. Cache static waveforms and animate only the cursor and active overlays.

### UI-04 · Protect the mixing workflow

In production make mute, solo and free-fader audition local monitoring controls initially. Label audition clearly and offer Reset audition. Exclude these controls from committed export. Disable them if independent source buffers are unavailable. Only apply gain edits through the Python approval service with revision, limits, source identity, peak checks and undo. Never bypass those checks with the standalone WAV encoder. Show the engineer the exact interval, remaining error and current revision.

### UI-05 · Add the separate v0.3 Live Monitor tab

Keep Arrange for file playback. On entering Live Monitor pause the transport, clear any active solo audition and require explicit microphone permission. Reuse the meter and spectrum components with the live data source. Show actual device channels, input rate, status and Stop. Do not route microphone input to speakers, recording or WAV export. Release tracks on Stop, device loss and tab exit. Leave offline playback paused on return.

### UI-06 · Test and package

- Verify no autoplay, play/pause, loop, seek, solo combinations, muted output, keyboard focus and reduced motion.
- Check visual alignment at 1280 × 830, 1440 × 900, 200% browser zoom and narrow layouts.
- Compare approved production export PCM against the CLI. Confirm unchanged output before approval and after undo. Block stale responses and duplicate clicks.
- Test both positive and negative gain proposals. Never show the scripted synth suggestion on imported material.
- Verify installed wheel assets, Chromium, Firefox and WebKit behavior. Document actual platforms tested. Listen to edit boundaries and rapid switches separately.
- Publish a new capture from the integrated build before describing it as a shipped feature.

## Suggested repository paths

- examples/FaderSift-Studio.html
- docs/FaderSift-Studio-UI.md
- docs/FaderSift-Studio-UI.gif

For the repository README use the following snippet.

~~~markdown
### Studio interface prototype
![FaderSift Studio multitrack prototype](docs/FaderSift-Studio-UI.gif)
[Try the standalone demo](examples/FaderSift-Studio.html) — download the HTML and open it locally.
~~~
