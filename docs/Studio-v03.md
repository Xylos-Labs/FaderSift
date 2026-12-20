# FaderSift Studio 0.3.0.dev0

Local integration build based on Xylos-Labs/FaderSift commit b165296bd63a48deba79d8c1256748c5df865cd2. No remote repository or public release changes are required to try it.

## Run from source

Use Python 3.10 or newer and an isolated environment. In the extracted project directory run the following commands.

~~~sh
python -m venv .venv
~~~

Activate with `.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` in a POSIX shell. Then run

~~~sh
python -m pip install .
python -m fadersift studio --work-dir studio-data-v03
~~~

Open the full local URL printed by the process in a desktop browser on the same machine. Keep that temporary URL private. Stop Studio with Ctrl+C. If the port is occupied, append `--port 8877`. Initial installation may need internet for NumPy. Studio uses local assets.

## Try the integrated arrangement

1. The quiet-vocal fixture loads first. Select **Night Transit demo** to generate eight local stems and a fresh analysis. This uses the real Python proposal engine. Allow processing to finish before continuing.
2. Listen at low volume. Click the waveform around 5 seconds and press Play. The white rectangle shows the proposed region. Choose Approve to commit the suggested Lead change. Playback pauses while the current revision is loaded.
3. Press Play and compare Before and After. B selects the original, A selects the approved mix. U requests undo. Space toggles playback outside controls. Click a waveform to seek. The optional loop covers the entire session.
4. Mute, solo, volume and channel faders are for audition. Reset returns channel controls to unity. The export always uses the approved Python state, independent of audition and A/B selection.
5. Export creates an export-N folder in the work directory containing before.wav, after.wav, comparison.json and listen.html. The server reports the folder name. Undo never rewrites an existing export.

## Import WAV stems

Drag files onto Arrange or use Import WAV. Choose 1–16 equal-length mono 48 kHz PCM16 WAV files, up to 32 MiB total. Check the shared start time and explicitly confirm alignment. Optional channel RMS targets are in dBFS. Empty targets allow measurements without gain proposals. Names come from file names. Use the CLI for larger projects and custom manifests.

The server saves local copies in separate session folders. New imports and Night Transit create new runs. Studio starts in the quiet-vocal run on restart. Use the CLI with the saved analysis folder to revisit previous imports. Remove unwanted session folders manually after closing the app. Do not distribute a work directory containing personal recordings.

## Live Monitor

The Live Monitor tab pauses Arrange. Select Silent demo first. Its 220 Hz signal should measure roughly −23 dBFS RMS and −20 dBFS peak. The FFT shows the nearest spectral bin. Start microphone requests browser permission. After permission, select an input and press Start again to switch. The display shows up to two channels, 100 ms RMS, sample peak, 1.5 s hold and possible clips. Three consecutive samples at or above 0.999 absolute amplitude count as one event.

The worklet has zero outputs. The live graph does not connect to speakers or send samples to Python. Stop, Escape, switching to Arrange or hiding the page releases the stream. The synthetic demo does not request microphone permission. The microphone device can apply its own processing. The readings do not measure room SPL or certify acoustic safety.

## Verification and remaining checks

Run the engine suite and smoke benchmark from the source root.

~~~sh
python -m unittest discover -s tests -v
python -m fadersift benchmark --suite smoke --out runs/smoke-v03
~~~

Use a new output directory on subsequent runs. This development version has been exercised on Linux with Python 3.12 and headless Chromium using synthetic and simulated input. Check actual microphones, USB disconnection, human listening, cross-platform CI and browser compatibility before release. No live hardware control or recording is included.

## Apply to an existing Git checkout instead

The separate patch contains the code, tests and documentation. Start with a clean checkout at the base commit named above. If your main branch has advanced, check the patch first and resolve any differences locally.

~~~sh
git switch -c feature/studio-v03
git apply --check ../FaderSift-v03.patch
git apply ../FaderSift-v03.patch
git status --short
~~~

Do not apply the patch inside the supplied source ZIP. It already includes the changes.
