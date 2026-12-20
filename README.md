# Cut2Clip

Cut2Clip is a free, open-source desktop app for Windows (macOS
second). Give it a video or live stream URL and it makes
ready-to-post vertical Shorts and Reels, 10-120 seconds long
(40 by default; 9:16, 1080x1920, H.264/AAC, MP4).

For recorded videos, it finds the best moments from YouTube's Most
Replayed heatmap. Moments that lots of viewers commented on with a
timestamp ("1:23", "1:02:03") count extra, and when there is no
heatmap it falls back to audio energy and the transcript. For live
streams, it watches the chat and cuts a clip of the chosen
length around every spike. Each clip keeps the speaker in frame (MediaPipe and YOLOv8,
smoothed so the camera doesn't jump) and gets word-by-word captions
from faster-whisper, in Hormozi, TikTok, karaoke or neon style.
Everything runs locally on your PC. No cloud, no watermark, no
subscription.

Install it, paste a link, and your clips are ready. Built with the
GSD workflow — see `.planning/`.

## Status
- **v1.0.9** (2026-12-21) — Live Monitor summary counts live clips correctly, sidebar selected page is a white pill on the lilac panel, UI text cleaned of duplicate hints/labels, and the Live Monitor page tidied (see CHANGELOG).
- **v1.0.8** (2026-12-21) — step-by-step wizard, extended keyframe editor with live preview, manual video/webcam frame editor, trending caption/effects cards with before/after compare, effects preserved when reframing is off, cancellation through every render path, download format fallback, and release security automation (Dependabot, CodeQL, provenance attestation, SBOM, checksum) (see CHANGELOG).
- **v1.0.7** (2026-12-16) — new full-shape app icon, professional window chrome (icon in title bar/taskbar, cream Windows 11 caption bar, rounded corners), installer/exe publisher metadata, and direct in-app yt-dlp updates that no longer wait for a Cut2Clip release (see CHANGELOG).
- **v1.0.6** (2026-12-16) — Claymorphism look, clip length choice (10-120s, 40 by default), batch Cancel, platform and saved presets, keyframe timeline, thumbnail and audio extraction in Review, Ctrl+Alt+M live toggle, bundled yt-dlp 2026.12.12, the yt-dlp popup no longer repeats on every launch, and update/installer hardening (see CHANGELOG).
- **v1.0.5** (2026-12-12) — Full v2: local file upload, aspect ratio (9:16/1:1/16:9) and caption language choice, in-app review with preview, reframing keyframes and Shift/Zoom re-render, cinematic effects and background music with ducking, full caption customisation, Enter-to-Detect; plus per-run "Save to…", yt-dlp and Cut2Clip self-update checks, Device & GPU visibility, download progress for the Whisper model and yt-dlp updates, and faster startup (see CHANGELOG).
- **v1.0.4** (2026-11-24) — Header logo (text-only wordmark with a real-text tagline), live-chat packaging fix, download progress with megabytes, and recorder error reporting (see CHANGELOG).
- **Phase 1 done**: ingestion plus highlight detection.
- **Phase 2 done**: live rolling buffer plus chat spike detector
  (Z-score > 2.5, 45s cooldown, 40s clip per spike).
- **Phase 3 done**: auto-framing (MediaPipe + YOLOv8n via ONNX
  Runtime) and Hormozi-style captions (faster-whisper).
  Demo: `demo/rick-vertical-15s.mp4`.
- **Phase 4 done**: PySide6 GUI plus PyInstaller packaging
  (one-file bundle, smoke-tested).
- **Phase 5 done**: full verification — 99 tests pass, a real
  40-second pre-recorded clip processed end to end
  (`demo/rick-40s-vertical.mp4`: 1080x1920, H.264/AAC, exactly
  40.000s, face-centred framing, Hormozi captions burned in).
  See `.planning/phase-5/VERIFICATION.md`.
- Full changelog: `CHANGELOG.md`.

## Setup

### Windows (recommended)
1. Install **Python 3.12** and FFmpeg (both `ffmpeg` and `ffprobe` must be on PATH).
2. Double-click `scripts\setup_windows.bat`. It creates `.venv`, installs dependencies, and runs the system doctor.
3. Launch with `.venv\Scripts\python.exe -m src.gui_main` or use the Start Menu shortcut after installing the packaged release.

### Linux / macOS (development)
```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e ".[dev]"
```

Run `python -m src.doctor` at any time to check Python packages, FFmpeg/ffprobe, NVIDIA availability, RAM-based performance recommendation, and cached Whisper models. The doctor is standard-library-only and can run even before the application dependencies are installed. The deterministic build test run excludes tests that need live YouTube access, long real-time stream playback, or first-time AI model downloads; run the full integration suite separately on a network-enabled Windows PC after the Whisper model has been downloaded.


## Desktop app
```bash
.venv/bin/python -m src.gui_main
```
Paste a YouTube pre-recorded video URL, press Detect. Cut2Clip reads the Most Replayed heatmap when available, boosts it with timestamped comment spikes, and falls back to streamed audio-energy plus available caption transcript signals when the heatmap is absent. It then shows ranked highlight windows of the chosen clip length. Tick the ones you want and press Process Selected, or press Auto-Clip Top 3. Each selected segment is downloaded separately, transcribed locally with Whisper, automatically reframed to 9:16, captioned, and exported as MP4. The original source is preserved, and previous exports are not silently overwritten. A live stream shows the monitor tab — Start monitoring
and clips appear as chat spikes. Settings (output folder, Whisper model, performance mode, caption style, device, Z threshold) are remembered between runs.

Pre-recorded ranking uses YouTube's Most Replayed heatmap boosted
by comment spikes: comments that mention a timestamp ("1:23",
"1:02:03") vote for that moment, so a scene viewers kept
commenting on outranks a slightly stronger replay peak nobody
mentioned. At most 100 comments are fetched (no API key, plain
yt-dlp); when comments are disabled or unavailable the heatmap
alone is used.

## Command line
```bash
# Show metadata for a URL (pre-recorded vs live, heatmap, captions)
.venv/bin/python -m src.cli probe "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

# Ranked highlight windows (heatmap + comment spikes, else audio + transcript fallback;
# the audio is streamed and scored in memory, never saved)
.venv/bin/python -m src.cli clips "https://www.youtube.com/watch?v=dQw4w9WgXcQ" -n 3

# Monitor a live stream for chat spikes (saves finished 9:16 captioned clips;
# add --no-process for raw 16:9 cuts, --model small for better captions)
.venv/bin/python -m src.cli live "<live url>" --seconds 600 --out live-clips

# Reframe a local clip to 1080x1920 and burn captions
# (--caption-style hormozi|tiktok|karaoke|neon, default hormozi)
.venv/bin/python -m src.cli process input.mp4 --out vertical.mp4 --model tiny
```

## Build the Windows exe and installer
On Windows, run `scripts\build_windows.bat`. It runs the dependency doctor, the automated test suite, builds the portable EXE, performs a packaged GUI smoke test, and builds the Inno Setup installer when `iscc` is installed. For manual details, see `packaging/build-windows.md`. In short:
```powershell
pyinstaller cut2clip.spec
# -> dist\cut2clip.exe
```

## Layout
```
src/
  ingestion.py    yt-dlp probe, pre-recorded/live detection, audio/section download
  highlights.py   heatmap peaks, audio energy, transcript hooks, windows
  live_chat.py    chat velocity (Z-score) and live chat reader
  ring_buffer.py  rolling 80s buffer via streamlink + ffmpeg
  live_monitor.py spike -> 40s clip monitor
  framing.py      MediaPipe/YOLOv8 subject tracking, 9:16 reframe
  captions.py     faster-whisper word timestamps, ASS captions, burn-in
  pipeline.py     process_clip: reframe + captions for one clip
  performance.py  hardware-aware Lite/Balanced/Fast profiles and FFmpeg encoder selection
  cli.py          probe, clips, live, process commands
  doctor.py       dependency, FFmpeg, GPU and Whisper-cache diagnostics
  gui/            PySide6 main window and QThread workers
  gui_main.py     desktop entry point (--smoke-test for packaging)
tests/            pytest suite (99 passed, 7 deselected — the 7 need live YouTube, model downloads or real-time playback; incl. offscreen GUI tests)
.planning/        PROJECT.md REQUIREMENTS.md ROADMAP.md STATE.md phase-N/PLAN.md
packaging/        build-windows.md
```

## Known issues
- The real live-stream run could not be completed on the build
  VM (streamlink cannot reach YouTube through the VM's proxy);
  monitor logic is proven by synthetic burst tests. First live
  run on a real PC is a manual check (see
  `.planning/phase-5/VERIFICATION.md`).
- CUDA is not verified yet: the Device and Performance settings are
  now wired through (GUI, CLI and live), and faster-whisper detects
  CUDA via CTranslate2 without PyTorch, but caption speed on a real
  NVIDIA GPU is still unmeasured, and the Windows bundle ships
  CPU-only ctranslate2 unless a CUDA build is installed.
- First launch of the one-file bundle is slow (it unpacks
  itself); Whisper models download on first use (~75 MB for
  tiny).
- MediaPipe prints a harmless `TypeError: 'NoneType' object is
  not callable` warning from its FaceDetector teardown at
  shutdown. It does not affect the output.
- Facebook live chat is not supported in v1 (needs login/API
  approval). YouTube and Twitch first.
- The macOS build is untested (no Mac was available).

## Notes
- Only process URLs you have the right to clip.
- Live mode needs the machine on and the stream running.
- On an NVIDIA GPU, YOLO prefers CUDAExecutionProvider when
  available and faster-whisper uses CUDA when CTranslate2 reports a
  GPU; a CUDA-enabled ctranslate2 build is needed for GPU captions
  on Windows. CPU fallback works everywhere.
  On this VM's CPU a 40-second clip takes a few minutes; the
  exact timing is in `.planning/phase-5/VERIFICATION.md`.

## Performance modes

Cut2Clip now supports adaptive processing profiles:

- **Auto** chooses Lite on systems with 8 GB RAM or less / 4 CPU cores or less, Fast on systems with at least 24 GB RAM and 8 cores, and Balanced otherwise.
- **Lite** reduces AI frame sampling and detection resolution, limits FFmpeg CPU threads, and uses the tiny Whisper model when no model is explicitly selected.
- **Balanced** provides a middle ground for everyday laptops and desktops.
- **Fast** uses denser subject sampling and a faster software encoding preset.

FFmpeg probes for a working NVIDIA NVENC, Intel Quick Sync, or AMD AMF H.264 encoder and uses one when available. If no hardware encoder passes the probe, it falls back to tuned x264 software encoding. Whisper model instances are cached between clips, CPU inference uses int8, and decoding uses greedy beam size 1 with VAD to reduce work on short clips.

When reframing and captions are both enabled, the vertical frames and ASS captions are sent through one FFmpeg encode rather than encoding the video once for reframing and again for captions. The final resolution remains 1080×1920.

CLI example:

```bash
python -m src.cli process input.mp4 --performance lite --device auto --model tiny
```

## Code signing policy

Windows releases are not code-signed yet, so SmartScreen may
show "Unknown publisher" for the installer. Each release ships
a `.sha256` checksum file next to the installer so the download
can be verified. The signing plan (SignPath Foundation's free
open-source program) is documented in
[`packaging/CODE_SIGNING.md`](packaging/CODE_SIGNING.md).
Team roles: Rayhan Khan is the author, reviewer and approver
for releases. Cut2Clip collects no personal data; it runs
locally and only contacts the network for downloads the user
starts (videos, model files, update checks).
