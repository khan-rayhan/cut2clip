# Changelog

## [1.0.11] - 2027-01-02

### Changed
- Soft glass look: panels, sidebar, step pills, inputs and
  secondary buttons are now translucent with bright white
  highlight borders, so the background shows through in
  layers instead of sitting on flat opaque pastel. The
  Claymorphism colours, pink primary and plum text are
  unchanged, and text contrast stays above 4.5:1.
- Ambient light: the flat cream background now carries
  three soft radial pastel glows (peach, lilac and light
  pink). The glow is rendered once to a cached image and
  only redrawn when the window is resized, so video
  preview performance is unaffected. There is no backdrop
  blur; the layered translucent surfaces provide the glass
  effect.
- Clearer visual hierarchy: the Export step now has one
  pink primary action ("Process Selected"); "Auto-Clip
  Top 3" is a secondary button. Option labels use
  semibold instead of bold and combo boxes use normal
  weight, so headings and the primary action stand out.
- UI font sizes are now exactly four -- 11, 13, 16 and
  24 px -- instead of five.
- Spacing and padding follow an 8-point grid across the
  main window, settings, review, live monitor and
  keyframe editor (margins, gaps, button/nav/chip/input
  padding), replacing scattered 10/14/18 px values.

### Fixed
- Keyframe editor no longer forces a 1434 px minimum
  width. Tool and preset buttons use an equal-unit grid
  that reflows on narrow windows (Apply full width, tools
  and presets in balanced rows), so the editor stacks
  correctly below 900 px down to a 433 px minimum instead
  of clipping the right side of the Frame page. Controls
  are visible again on the white review panel -- secondary
  buttons and inputs use near-opaque white with lilac
  borders instead of washing out white-on-white -- and the
  editor and preview sit in peach and lilac panels with
  proper margins.
- Manual frame editor stacks the canvas above its controls
  below 640 px instead of clipping at narrow window
  widths; the X/Y/W/H fields reflow into a 2x2 grid and
  drag-to-frame mapping stays correct after the reflow
  (regression-tested).
- Wizard step pills ("1 Source" to "6 Export") no longer
  clip their labels on narrow windows: when the measured
  label widths do not fit one row, the pills reflow into
  two rows of three with full labels; wide windows keep
  the single row of six.

### Security
- Updated the Windows release workflow to
  `softprops/action-gh-release` v3 (Dependabot PR #8),
  moving the release-attach step off the deprecated
  Node 20 action runtime onto Node 24. CI-only change;
  the app itself is unchanged.
- Updated the CodeQL workflow to `github/codeql-action` v4
  (init and analyze), addressing the GHSA-r4rr-x8p7-qv2x
  advisory in which registry and external repository tokens
  given to `codeql-action/init` could be exposed through
  later job steps, debug artifacts, or the Actions cache.
  CI-only change; the app itself is unchanged.

## [1.0.10] - 2026-12-21

### Fixed
- Keyframe editor tool and preset buttons now share one
  width per row on Windows fonts: each button's minimum is
  normalised to the widest label in its row before the
  layout distributes space, instead of Qt honouring every
  label's different minimum. The editor also fits normal
  window widths now: below 900 px the live preview stacks
  under the controls instead of forcing a 960x720 minimum,
  and the preview expands instead of a fixed 336 px width.
- Scrolling the mouse wheel over a combo box, spin box or
  slider no longer silently changes its value.
- Clearing the finished-clip selection now resets the
  preview to its empty state ("Select a finished clip to
  preview.") instead of leaving the old clip on screen;
  the preview also shows a loading placeholder.
- Theme fonts resolve to a single installed family at
  runtime (Fredoka/Nunito when present, system font
  otherwise) instead of a CSS-style family list Qt QSS
  does not support.
- Taskbar button now shows the Cut2Clip icon instead of a
  generic glyph: the Windows AppUserModelID is set before Qt
  loads, and the window icon prefers the native multi-size
  `icon.ico` (now bundled beside `app-icon.png`), falling
  back to the PNG artwork.
- Right-click context menus (e.g. in the Source URL field) now
  use the Claymorphism theme -- white rounded menu, plum text,
  pink highlight -- instead of the dark system menu with
  unreadable purple text.

## [1.0.9] - 2026-12-21

### Fixed
- Live Monitor summary now counts live clips from the live
  clips list instead of the finished-clips list, and refreshes
  as live clips are added or removed.
- Sidebar selected page now shows as a white rounded pill
  with dark text on the lilac panel, instead of the Windows
  system-blue highlight.

### Changed
- UI text cleaned up: removed duplicate hints and labels
  (Source status line, Detect heading, Finished-clips hint,
  Live Monitor subtitle and threshold chip) and shortened
  wizard hints and per-page summaries to the essentials.
- Live Monitor page tidied: threshold presets now sit beside
  the spike-threshold control, Clear log beside the Monitor log
  heading, Start Monitoring is larger and right-aligned, the
  log/clips areas share space 3:2, and the status summary is a
  white info card.

## [1.0.8] - 2026-12-21

### Added
- Per-page details and quick actions across the wizard, Live
  Monitor and Settings, one topic per page: Source gets Paste
  link / Clear and a source summary (host, clip length, aspect,
  language); Detect gets Select all / none / Top 3 only with a
  selected-count line (Process Selected now follows the ticks);
  Frame gets a framing summary and Reset shift/zoom; Caption
  gets a sample preview strip and a plain-language description
  of the chosen style; Effects describes the chosen look and
  music; Export shows the full recipe summary and Open output
  folder; Live Monitor gets Low/Medium/High threshold presets,
  Clear log and a status line; Settings gets Reset defaults.
  Wizard step pills no longer restyle on every keystroke.
  Effects also gets a before/after compare (Original vs
  With effect sample frames) that updates on card select.
- Trending caption styles as visual selectable cards in the
  Caption step -- Hormozi, MrBeast bold, Karaoke highlight,
  Neon glow, Minimal clean, Bangla bold (Nirmala UI),
  Outline pop, Gradient (solid per-word colour ramp, since
  ASS has no true per-word gradient), plus TikTok and Custom.
  Each card shows a sample thumbnail; clicking it selects the
  ASS style (the dropdown stays in sync). The Effects step
  gets the same visual preset cards, including new Zoom
  punch, Shake, Flash and Blur background effects alongside
  the existing cinematic looks.
- Manual frames editor in Review: place the main video frame
  and the webcam (facecam) frame by hand on the output canvas
  -- drag to move, corner handles to resize, arrow keys nudge,
  numeric X/Y/W/H (%) for both the output position and the
  source crop each frame is cut from (Source crop mode shows
  the crop rectangles over the source frame, e.g. the facecam
  corner). Presets: Full frame, Split video/webcam top-bottom
  (either order), Side by side, and PiP webcam in any corner.
  Apply to re-render composes the layout in one ffmpeg
  split/crop/scale/overlay encode (effects, captions and music
  still apply in the same pass) instead of auto-framing; the
  live clip frame feeds the canvas so placement is WYSIWYG.
- Keyframe editor details and tools: a summary line (count,
  time span, zoom and X ranges), per-keyframe move speed in
  the list, Undo/Redo (Ctrl+Z / Ctrl+Y), Copy/Paste keyframe
  at the playhead (Ctrl+C / Ctrl+V, via the clipboard),
  Snap to playhead, 0.1s nudge buttons and arrow keys
  (Shift for 1s), and one-click preset moves at the playhead
  (Zoom in/out, Pan left/right/up/down).
- Live preview panel beside the keyframe editor: the selected
  clip's frame with the framing crop outlined (outside dimmed),
  updating instantly as keyframes are edited, selected or
  scrubbed, with Play preview animation and a time scrubber.
  The crop follows the chosen output aspect (9:16 / 1:1 / 16:9).
- Extended keyframe editor in Review: a detail list (time, X/Y
  shift, zoom, easing mode, hold), edit controls for the
  selected keyframe, easing modes (Linear, Smooth, Ease in,
  Ease out, Ease in-out), per-keyframe hold duration,
  Duplicate/Delete/Reset, an interpolation preview at any
  time, and Apply to re-render. Y shift and easing/hold are
  honoured by the re-render framing; older 3-value keyframes
  keep working unchanged.
- Repository security automation: Dependabot now opens weekly
  update pull requests for Python dependencies and GitHub
  Actions, and a CodeQL workflow scans the Python code on
  pushes, pull requests and weekly (findings under Security →
  Code scanning).
- Each release installer now gets a SLSA build-provenance
  attestation (verify with `gh attestation verify`) and an
  SPDX SBOM (`Cut2Clip-sbom.spdx.json`) listing the Python
  dependencies in the build, published beside the installer.
- The release workflow now publishes a SHA-256 checksum file
  (`Cut2Clip-Setup-<version>.exe.sha256`) beside the installer
  on every release, so anyone can verify the download matches
  the file the workflow built.

### Changed
- Dependency and CI updates from Dependabot: actions/checkout
  4 to 7, actions/setup-python 5 to 7, actions/upload-artifact
  4 to 7, actions/attest-build-provenance 2 to 4, and the
  PyInstaller build requirement raised to >=6.22.3,<7. The av
  update was not taken: the av>=11,<14 pin stays because
  faster-whisper 1.2.1 needs an av API removed in av 14+.
- Make Clips is now a clean step-by-step wizard, one job per
  page instead of one long scroll: 1 Source (live /
  pre-recorded link or file), 2 Detect (highlight windows),
  3 Frame (preview, shift/zoom, keyframe editor, manual
  video + webcam frames), 4 Caption (style and custom look),
  5 Effects (effects, music, thumbnail/audio), 6 Export
  (render, progress, finished clips). A numbered step
  indicator sits on top with Back / Next below; Next stays
  locked until a source is set and highlight windows are
  found, Detect jumps straight to step 2 when windows arrive,
  and every control keeps its existing wiring. The
  Claymorphism theme is unchanged; Live Monitor and Settings
  stay as they were.
- Keyframe editor UI tidy: buttons are now grouped into three
  even rows (main actions with a wider Apply, edit tools, and
  preset moves under their own label) with equal heights,
  equal widths and consistent 8px gaps instead of crowded
  differently-sized strips. The keyframe list selection uses
  the Claymorphism pink instead of system blue, and timeline
  time labels no longer clip at the strip's bottom edge.
- Keyframe editor layout: the left editor column sits higher
  (tighter top spacing, slimmer timeline strip) and the
  keyframe list box is bigger (132-188 px tall, expanding),
  so more keyframes are visible without scrolling.
- Keyframe editor "Apply to re-render" button colour fixed:
  proper primary pink (#C22E63) with white text and styled
  hover / pressed / focus / disabled states, instead of the
  washed-out white-on-cream it could render as.
- Longer, cleaner keyframe preview scrubber: the live-preview
  panel is wider (336 px) with a compact Play button and time
  readout, so the time scrubber now spans most of the transport
  row (about 192 px, more than double the old track). The track
  is a thin clean bar -- elapsed part pink, rest soft lilac --
  with a round pink handle and no ticks or border box.
- Cleaner keyframe live preview: the panel is now just a
  borderless lilac Source stage (crop outlined, outside dimmed)
  over an Output stage, one small label each with the framing
  values muted beside Output -- no title, crosshair, helper
  text or duplicate "Preview at" row. Play, the time scrubber
  and a current / total time readout sit in one tidy transport
  row under the panel.
- Keyframe editor UI polish: tidy title/hint, equal detail
  columns with taller centred controls, compact keyframe list
  (no giant empty area), equal buttons, and a wider lilac
  Claymorphism live-preview panel whose Play button and time
  scrubber no longer clip. The editor now has a 720x548
  minimum size so panels never overlap or cramp.

### Fixed
- Manual-frames editor tests now close and delete their Qt
  widgets and quit the test application cleanly, so the test
  process no longer segfaults during teardown after passing.
- Cancelling a clip now stops the running FFmpeg encode in
  every path — manual layout, caption burn, effects-only,
  music-only and local section cuts — instead of only being
  noticed between steps; a cancelled clip's staged output is
  never promoted. Settings are also flushed to disk on save
  (QSettings.sync), and section downloads fall back to the
  best combined stream with an MP4 remux when a video exposes
  no MP4 streams, instead of failing format selection.
- Effects are no longer silently dropped when reframing is
  off: the caption-only path applies the chosen effect before
  burning captions, and effects (with or without music) now
  render in one encode at the source frame size instead of
  copying the input unchanged.
- Slider handles are back to the 24 px accessible target size,
  and the keyframe editor minimum height has headroom so its
  bottom buttons fit on Windows fonts.
- UI consistency pass over every tab and option (wizard
  steps, Live Monitor, Settings, dialogs): caption/effects
  preset cards no longer clip their sample/name text, slider
  tracks are visible with a pink filled portion, wizard
  panels fill their page with controls kept at the top,
  Live Monitor is a titled Claymorphism panel with labelled
  log/clips areas and an empty-state hint, Settings labels
  and dropdowns align at one width, and dialogs/checkboxes
  follow the theme.

## [1.0.7] - 2026-12-16

### Added
- Direct yt-dlp updates in the installed app: a new yt-dlp no
  longer waits for the next Cut2Clip release. The launch check
  (and Settings → Check) pops "Update now / Later" when PyPI
  has a newer yt-dlp; Update downloads the wheel with MB
  progress, verifies it against PyPI's published SHA-256 and
  size (https, PyPI hosts only, size-capped), and installs it
  into the user data folder (`%LOCALAPPDATA%\Cut2Clip\yt-dlp`
  on Windows), where it is loaded in preference to the bundled
  copy and takes effect immediately. A broken update rolls
  back to the previous version automatically, and a bundled
  yt-dlp newer than the downloaded one wins after an app
  upgrade. Source runs keep updating yt-dlp with pip.

### Changed
- New app icon: the lilac/mint phone-and-film-strip artwork
  now fills the whole icon shape with no blank space around
  it, cropped tight to its bounds. The same artwork is used
  everywhere — exe, installer, title bar, taskbar and
  Alt-Tab — as a multi-size icon (16-256 px).
- Professional window chrome: the title bar, taskbar and
  Alt-Tab now show the Cut2Clip icon at every size (Qt never
  set a window icon before, so Windows showed a generic
  glyph), the app registers a stable AppUserModelID so the
  taskbar groups and pins it under its own icon, and on
  Windows 11 the caption bar matches the app (cream with
  plum text, soft peach border, rounded corners) instead of
  the default dark strip. Window margins and header alignment
  were tidied to match. The title bar now shows just the app
  icon and "Cut2Clip v<version>".

### Fixed
- Windows no longer shows a blank publisher for the app: the
  exe now carries a version resource (company, product, file
  description, version) and an application manifest
  (asInvoker, PerMonitorV2 DPI), and the installer carries its
  own VersionInfo block, publisher/support/update URLs and a
  stable AppId. This does not by itself remove the SmartScreen
  "Unknown publisher" warning — that needs code signing; see
  `packaging/CODE_SIGNING.md` for the prepared plan.

## [1.0.6] - 2026-12-16

### Added
- Clip length choice: Settings has a "Clip length" control,
  10-120 seconds (40 by default, remembered). It sets the
  highlight-window size for pre-recorded videos and the live
  clip size (centred on the chat spike; the live ring buffer
  now retains enough footage for a 120-second clip). The CLI
  takes the same choice as `--duration` on `clips` and `live`.
- Cancel button for a pre-recorded batch: queued clips are
  dropped and the clip being made stops at its next progress
  step. Finished clips stay, and the summary counts what was
  saved, failed and cancelled.
- Presets in Settings: platform starting points (YouTube
  Shorts, Twitter / X, Instagram Reels, TikTok) plus built-in
  and your own saved presets. Applying one sets performance,
  captions, effects, aspect, device, music volume and clip
  length; "Save preset" stores the current settings under a
  name. User presets are JSON files in the config folder.
- Review extras: a visual keyframe timeline (Ctrl+click to
  add, drag to move, Delete to remove) synced with the
  existing keyframe list, a "Save thumbnail" button that
  writes a frame from the selected clip into a `_thumbnails`
  folder beside it, and an "Extract audio" button that writes
  full, voice-leaning and music-leaning audio tracks beside
  the clip (a frequency split, not AI source separation).
- Ctrl+Alt+M toggles live monitoring from anywhere in the app
  once a live stream is detected.
- A `batch` CLI command processes several local files one at a
  time through the batch queue; one failure does not stop the
  rest.
- A manual "Check for updates" now answers with a dialog: it
  says when Cut2Clip is already up to date, and warns when the
  check could not reach the network, instead of only leaving a
  status-bar line that is easy to miss. The quiet check after
  launch stays silent in both cases.

### Changed
- Documentation wording pass (2026-12-15): the README
  introduction was rewritten in plainer language. No code,
  feature, or UI changes in that pass.
- Bundled yt-dlp updated to 2026.12.12 (the dependency floor in
  `requirements.txt` and `pyproject.toml` is now
  `yt-dlp>=2026.12.12`), so the installed app ships the current
  downloader instead of 2026.11.23.
- New Claymorphism look for the whole app (chosen by Rayhan from
  eight UI previews, finalised 2026-12-13): puffy pastel panels
  — peach Source, baby-blue Style/Settings, mint Review/Device
  & GPU, lilac Finished clips/Updates — with thick white borders,
  26px rounded corners and soft clay shadows on a warm cream
  page, replacing the space-artwork + Liquid Glass theme. Deep
  plum text, Fredoka/Nunito font pairing with Segoe UI fallback
  (no fonts bundled), and a darkened pink primary button
  (#C22E63, 5.43:1 contrast on white; the preview pink #E85D8A
  was only 3.3:1). Accent green and danger red were darkened to
  pass 4.5:1 contrast too. All features are unchanged — this is
  a visual theme change only, in plain PySide6 QSS with no new
  dependency.
- Section headings are larger (16px) for a clearer hierarchy,
  and the Review section now shows an empty-state hint ("No
  highlight windows yet — paste a URL or upload a file above,
  then press Detect.") until highlight windows are found.

### Fixed
- The seven modules from the uploaded 100-file zip
  (`audio_separation`, `batch_queue`, `hotkeys`,
  `keyframe_editor`, `platform_presets`, `presets`,
  `thumbnail`) were unwired and four of them could not even
  import. They are fixed and wired in as the presets, review
  extras, hotkey and batch features above. That zip's
  ingestion regression (downloads dropped to 720p with
  `skip_download` set, which broke pre-recorded downloads)
  was not taken: downloads stay 1080p, guarded by a test.
- The Windows installer is English throughout: the desktop-
  shortcut task and the launch checkbox were in Bangla; they
  now use Inno Setup's built-in English messages, and the
  installer language is pinned to English with no language
  detection or picker.
- Accessibility and safety pass (ECC Minor): every interactive
  control has an accessible name, slider handles are 24px
  targets, the unused background artwork (288 KB) is no
  longer shipped, dependencies have upper version caps
  (yt-dlp stays uncapped so extractor fixes can land), and
  caption-track downloads are https-only with a 16 MB size
  cap instead of an unbounded read of a metadata URL.
- The yt-dlp update popup no longer repeats on every launch in
  the installed app. The bundled yt-dlp cannot be updated on
  its own, so the quiet launch check no longer pops that dialog
  there at all — the quiet Cut2Clip check still pops when a
  newer release (carrying the new yt-dlp) exists, and a manual
  yt-dlp check still shows the dialog. When running from
  source, choosing "Later" is now remembered for that yt-dlp
  version, so the same version is not offered again on launch;
  a newer yt-dlp, or a manual check, offers it again.
- Keyboard focus is now visible on buttons and lists (2px plum
  focus ring), and disabled/placeholder text contrast was raised
  from 2.85:1 to at least 4.5:1.
- Closing the window now waits for every background worker
  (silent yt-dlp/app update checks, probe and clip jobs), not
  just device detection, so closing mid-check can no longer abort
  with "QThread: Destroyed while thread is still running". If a
  job outlasts the 30-second wait, the window stays open with a
  status message instead of crashing.
- Installer download integrity (ECC audit): update downloads
  are https-only and restricted to GitHub hosts (including the
  redirect target), capped at 1 GiB, and verified against the
  SHA-256 digest and size reported by the GitHub release API
  when available. An empty, oversized, or digest-mismatched
  download is deleted and never launched. The yt-dlp wheel
  download is likewise restricted to PyPI hosts with a size cap.
- MediaPipe face-model download can no longer leave a corrupt
  model behind: it downloads to a temp file with a timeout,
  validates the TFLite header and size, then atomically renames
  into place; a corrupt model from an older interrupted
  download is detected and re-downloaded instead of silently
  breaking face detection.
- Every ffmpeg run now has a generous timeout scaled to the
  clip length (music mix, caption burn, audio extract, section
  cut, live clip cut, audio-energy decode, and the main encode),
  so a hung ffmpeg reports an error with its last output
  instead of hanging the clip job forever.
- Removed the inaccurate `PERFORMANCE_AUDIT_SUMMARY.md` from the
  project root; it claimed a list-virtualisation API was applied
  that does not exist in PySide6 and would have crashed the app.


## v1.0.5 — 2026-12-12

### Added
- Pre-Recorded tab: a "Save to…" button next to "Process Selected" /
  "Auto-Clip Top 3" lets you choose where the next run's clips are
  saved. The folder is remembered as the output folder, so it
  sticks for later runs; cancelling the dialog changes nothing.
- yt-dlp update check: the settings panel shows the installed
  yt-dlp version with "Check" and "Update" buttons. Checking runs
  in the background; when a newer version is found, a popup offers
  to update it, and the app also checks once quietly after launch,
  popping up only when an update exists. In the installed app the
  bundled yt-dlp cannot be updated on its own, so the popup points
  at the next Cut2Clip release instead.
- Cut2Clip self-update: a "Check for updates" button (plus one
  quiet check after launch) compares the app version with the
  latest GitHub release. When a newer release exists, a popup
  shows the version and release notes with "Download & Install",
  which downloads the installer to the Downloads folder and
  launches it, then asks you to close Cut2Clip so the installer
  can upgrade.
- Local file upload (v2): an "Upload file" button next to the URL
  field, and drag-and-drop of a video file onto the window, let
  you cut clips from a file on your PC instead of a link. Local
  files (mp4/mov/mkv/webm/avi/m4v) are probed with ffprobe for
  duration and then flow through the same Detect → windows →
  process path as a URL, with the audio/transcript highlight
  fallback (no heatmap for a local file).
- Aspect ratio choice (v2): the settings panel has an Aspect
  dropdown — Vertical 9:16 (1080×1920, the default), Square 1:1
  (1080×1080), or Landscape 16:9 (1920×1080). The framing crop
  still tracks the speaker in every shape, and the choice is
  remembered.
- Caption language choice (v2): a Language dropdown (Auto plus
  English, Bangla, Hindi, Spanish, French, German, Portuguese,
  Arabic, Japanese) passes the language to Whisper; Auto keeps
  the old auto-detect behaviour.
- Review step (v2): selecting a finished clip shows it in a
  Review panel with a real in-app preview — play/pause, a seek
  bar and a time readout (QMediaPlayer) — plus Shift and Zoom
  sliders and a "Re-render" button that cuts that one clip again
  with the adjusted framing, saved next to the original with
  "-reframed" in its name. Live clips can be previewed but not
  re-rendered (their raw segment is gone). Double-click to open
  externally still works. If a clip cannot be played, the panel
  falls back to an extracted-frame strip instead of crashing.
- Cinematic effects (v2): an Effects dropdown in the settings
  panel — None, Vignette, Warm grade, Film grain, Letterbox,
  Cinematic (grade + vignette + grain) and Glow — applied with
  FFmpeg filters inside the existing single encode pass, off by
  default.
- Background music (v2): a Music picker in the settings panel
  (Browse / Clear, plus a volume control, default 0.25) mixes a
  chosen audio file under the voice in the same single encode
  pass, ducking the music while someone speaks (FFmpeg
  sidechaincompress). No tracks are bundled — you pick your own
  file.
- Manual reframing keyframes (Review): drag the preview video
  left or right to set a framing keyframe at the playhead, or use
  "Add keyframe" to set one from the Shift/Zoom sliders. Keyframes
  show as ticks on the seek bar; "Clear keyframes" drops them.
  Re-render interpolates the crop between keyframes (anchored at
  the Shift/Zoom values at the start), still in the same single
  encode — the sliders keep working as the whole-clip framing.
- Full caption customisation (Style): a "Custom" caption style
  opens controls for the font (from the fonts installed on the
  machine), size, text colour, highlight colour, outline colour,
  outline width, and glow (ASS blur). The four presets are
  unchanged, and custom values are remembered like the other
  settings. A per-word colour gradient is not offered: ASS gives
  each word one colour, so it cannot be done without a second
  encode pass.
- Pressing Enter in the URL field now starts Detect, matching the
  Detect button. Detect ignores a second trigger while a probe is
  already running, so Enter (or a dropped file) mid-probe cannot
  start a second ProbeWorker.
- Device & GPU visibility (Settings tab): a new "Device & GPU"
  group shows the detected CPU (name + cores), GPU (name + memory,
  or "No GPU detected") and CUDA ("Available x.y" / "Not
  available"), with a Refresh button to re-detect. A warning
  appears only when the picked Device mode cannot be honoured
  (CUDA picked but no CUDA GPU found — falling back to CPU). An
  "Active backend" line shows what the last run actually used
  ("CUDA — <GPU name>" or "CPU — no GPU in use"), updated after
  Detect and after each finished clip; before any run it reads
  "Not run yet". The Device combo itself is unchanged.
- Download progress for every download: the first caption run now
  shows the Whisper model downloading live in the progress bar
  ("Downloading Whisper model… 24.5 / 78.5 MB") instead of the bar
  freezing; when the model is already cached nothing is downloaded
  and nothing changes. The yt-dlp update (Settings tab) now
  downloads the new wheel first and shows "Downloading yt-dlp
  update — 68% (12.4 / 18.2 MB)", then "Installing…" while pip
  installs it; the installed app still cannot update its bundled
  yt-dlp on its own, so that path is unchanged.

### Changed
- The window title now reads "40-second clips" instead of
  "40-second vertical clips", since clips can be square or
  landscape too.
- The main window is now one scrollable flow page: four numbered
  sections in order (1 Source, 2 Style, 3 Review, 4 Finished
  clips) under a "Make Clips" page. Navigation is a sidebar down
  the left edge — Make Clips, Live Monitor, Settings listed
  vertically with horizontal labels (the old vertical tabs
  rendered the text rotated) — switching a stacked page; live
  detection still jumps to Live Monitor. All options, buttons and
  settings are unchanged, only grouped; the scroll bar matches
  the Liquid Glass theme.
- Removed the unused `QSpinBox` import from the main window.

### Fixed
- Detect now shows feedback instantly: the old results clear, the
  progress bar appears at 0% and the status bar says the video is
  being analyzed, instead of the window sitting unchanged until
  the probe returns.
- The highlight, live-clip and finished-clip lists now use
  uniform item sizes, so long lists stay smooth. (An earlier
  attempt used `setViewportUpdateMode`, which does not exist in
  the project's PySide6 and crashed the window on launch — it
  was replaced with the working Qt6 API.)
- Device & GPU: picking CUDA no longer trusts a detected GPU
  alone — the choice is now verified through ctranslate2, the
  same check Whisper itself uses, so a machine with a GPU
  present but a broken CUDA runtime falls back to CPU with a
  warning instead of failing the transcription. The CUDA line
  also no longer claims "Available" when a GPU was found but no
  CUDA version could be read: it reads "GPU found, CUDA version
  unknown".
- The window now opens faster: Device & GPU detection runs in
  the background instead of stalling window construction (on a
  PC with torch installed the import alone could hold the
  window back for seconds), and the labels fill in once it
  finishes — they read "Detecting…" meanwhile. The blurred
  background artwork is also computed at half resolution and
  cached, which is visually identical for the soft glass wash
  and roughly halves the remaining construction time.
- A failed Cut2Clip installer download no longer leaves a
  partial file in the Downloads folder: downloads go to a temp
  file and are renamed into place only when complete.
- The "Active backend" line now updates when a clip fails after
  transcription, instead of only when one finishes.
- The yt-dlp updater now refuses to run pip in the installed
  (frozen) app, instead of relying only on the Settings button
  being hidden: in the installed app it reports that yt-dlp
  updates ship with the next Cut2Clip release.
- The automated tests no longer need the demo video file: the
  five tests that used `demo/rick-vertical-15s.mp4` now skip
  when that file is absent (it is not shipped in the repo), so
  the Windows build no longer fails on a fresh checkout.
- The Custom caption font picker is never empty: on machines
  where the system font database reports no fonts (the Windows
  build runner), it offers a fixed list of common font names
  instead of an empty dropdown.
- A failed download no longer leaves a temp file behind on
  Windows: the temp file is now closed before it is deleted
  on failure (on Windows an open file cannot be deleted).
- The installed app no longer crashes on exit right after
  launch: closing the window (and the smoke test, which exits
  right after building it) now waits for the Device & GPU
  detection thread to finish, instead of destroying a QThread
  that is still running — that abort is what failed the
  Windows build's smoke test with exit code 0xC0000409.

## v1.0.4 — 2026-11-24

### Fixed
- Live chat works in the installed app now: the installer ships
  chat-downloader's `formatting/custom_formats.json` (via
  `collect_all("chat_downloader")` in the spec). Without it, live
  monitoring reported "Could not open live chat ... No such file
  or directory: .../custom_formats.json" and no spikes were ever
  detected (found on a real Windows test, 2026-11-24).
- When the live recorder dies, the Live log now shows ffmpeg's
  own error text, not just its exit code: the ring buffer drains
  the recorder's stderr into a short tail, and the reconnect
  message includes it. A bare "ffmpeg exit 4294967295" with no
  reason is no longer the whole story.
- The Pre-Recorded progress bar now moves during the download:
  yt-dlp's progress hook reports the downloaded megabytes, mapped
  to the first 8% of the bar. Before, the bar sat frozen at the
  download's start for the whole download, which read as a dead
  app on a slow connection.
- The status bar now says so on the first run when the Whisper
  caption model (~75 MB) is being downloaded, instead of the bar
  freezing at the transcribe step with no explanation.
- The ring-buffer stderr test now also accepts Windows ffmpeg's
  refusal wording ("Error number -138 occurred") alongside
  Linux/macOS "Connection refused", so the offline test suite
  passes on the Windows runner.

### Changed
- The header now shows the Cut2Clip logo (`src/gui/logo.png`,
  corners rounded) instead of the "Cut2Clip" text title. The logo
  is shipped in the installer via the spec's datas. The
  outlined-text hero (`src/gui/outlined_label.py`) is removed.
- The header logo blends into the background artwork: its dark
  background is transparent and its edges feather out, so no
  tile edge shows against the artwork.
- The header logo is now text-only: the scissors, lens, film reel
  and other icons are removed, keeping just the "Cut2Clip" wordmark
  and the "CREATE. EDIT. SHARE." tagline in the same 3D style.
- The header logo is a sharp cutout now: the background is removed
  by flood-fill (so the letters' own dark shading stays solid),
  with crisp edges and no feathering, for a clean look on the
  artwork.
- The colour filled in the letters' empty spaces is removed too:
  the "p" bowl and the tagline A/R/D counters are clear now, so
  the artwork shows through them like the rest of the background.
- The header logo is a little smaller now (45px tall), so the
  header feels less dominant.
- The "CREATE. EDIT. SHARE." tagline is real text below the logo
  now (11px, bold, light cyan #9eecf4, wide tracking), instead of
  part of the logo image — it was only ~5px tall inside the image
  before. The logo image itself is the wordmark only. The tagline
  sits tight under the logo in its own header block, pulled up
  with a negative top margin so it hugs the wordmark.

## v1.0.3 — 2026-11-24

### Added
- Per-clip processing progress in percent: the Pre-Recorded tab
  now shows the current clip's real progress (transcription 0–30%,
  subject tracking and the single encode 30–100%, reported
  frame-by-frame from the encoder), with the stage name and the
  clip number ("Clip 1 of 3 — 47% Reframing & encoding…") in the
  status bar. The Live monitor tab shows the same percent bar
  while a live clip is being processed.
- Aesthetic layout pass: a calm classic look — white theme:
  white background, black text, solid colors only (no
  gradients); every button now has one of four looks (black
  primary, muted-green accent, muted-red danger, quiet outline
  secondary for Browse); the progress bar got its own
  full-width row with a solid steel-blue chunk; the settings
  moved into two tidy rows (output folder on its own row,
  model/performance/captions/device on the second).
- Input boxes (URL, output folder, model/performance/captions/
  device pickers, spike threshold) are white with black text;
  the clip lists and the live log are white too. The spinbox
  up/down buttons and the combo drop-down arrow areas are
  white as well, so no part of an option box shows the default
  grey.
- The Live tab's spike threshold now shows its level next to
  the number (Low below 2.0, Medium 2.0–3.0, High above 3.0),
  updating as the number changes.
- Every dropdown (Whisper model, performance, captions, device)
  now shows a visible down chevron on its right side, so it is
  clear it opens a list (new `src/gui/down-arrow.png` asset,
  shipped in the installer via the spec's datas). The chevron
  sits inside its own light-grey arrow zone with a divider
  line, like a native dropdown.
- Background artwork: the main window now paints the space
  artwork (`src/gui/background.jpg`, shipped in the installer
  via the spec's datas) as its background, cover-scaled, with
  a slight darkening; every panel is frosted white glass over
  it so all text stays black-on-white and readable. The
  settings rows live in one frosted panel, the "Finished
  Clips" label is a frosted chip, and the checkboxes are black
  boxes with a white check (new `src/gui/check.png` asset).
- Liquid Glass panels (Apple-style): each big panel now shows
  the artwork genuinely blurred behind it (Gaussian-blurred
  copy painted in the main window, plus a light white tint),
  a bright rim around the edge, a specular highlight along
  the top edge, and a soft shadow underneath. The clip lists
  float directly on the tab pane's glass. True refraction
  (bending the artwork at the panel edges) is not possible
  in Qt, so the edges bend nothing — the blur, rim and
  shadow carry the look.
- The Spike threshold number now has a visible up/down arrow
  box next to it (new `src/gui/up-arrow.png` asset; the down
  arrow reuses the combo chevron), in its own light box with
  a divider, like the dropdown chevrons.
- The top "Cut2Clip" title lost its glass box: it is now
  plain text on the artwork, bigger (36px) and pastel green
  (#b5e7a0), with a bold dark edge around the letters (new
  `src/gui/outlined_label.py`: the glyph path is stroked,
  then filled) and a translucent blended fill so the artwork
  shows through the letters.
- Standard-library-only `src.doctor` diagnostics for Python
  modules, FFmpeg/ffprobe, NVIDIA driver visibility, RAM-based
  performance recommendation, and cached Whisper models.
  Supports readable and JSON reports (`python -m src.doctor`,
  `--json`).
- One-click Windows setup script (`scripts/setup_windows.bat`)
  for Python 3.12 virtual environment creation, dependency
  installation, and system diagnostics.
- Windows build script (`scripts/build_windows.bat`) that runs
  diagnostics and tests, creates the portable EXE, smoke-tests
  the packaged GUI, and optionally builds the Inno Setup
  installer.
- Expanded documentation for the YouTube pre-recorded workflow:
  heatmap/comment ranking, audio/transcript fallback, per-section
  download, Whisper transcription, vertical reframing, and MP4
  export.
- The GitHub Actions Windows workflow now runs the offline test
  suite and the doctor before packaging, and the packaged-GUI
  smoke test waits for the windowed exe and checks its exit
  code; before, it could not fail.
- Regression tests for each fix below
  (`tests/test_regressions_v105.py`).

### Changed
- The Pre-Recorded progress bar used to count finished clips
  (0 of 3, 1 of 3…); it now shows the current clip's percent,
  and the clip count moved to the status bar text.
- The Live tab's "Z threshold" setting is now called
  "Spike threshold" (same numbers, same behavior, plus a tooltip
  explaining it); the internal setting name is unchanged, so
  saved values carry over.
- The header bar now shows only "Cut2Clip" on the left.
- Capitalization is now consistent: buttons, tabs, section
  headers and dialog titles use Title Case ("Process
  Selected", "Auto-Clip Top 3", "Start Monitoring",
  "Pre-Recorded Clips", "Live Monitor", "Finished Clips",
  "Nothing Selected", "No Windows", "Clip Failed"); form
  labels stay in sentence case ("Output folder:",
  "Spike threshold:"). The bottom option dropdowns show a
  capital first letter ("Tiny", "Auto", "Hormozi", "TikTok",
  "CPU", "CUDA") while the stored values stay lowercase, so
  the pipeline and saved settings are unchanged.
- The bottom option labels and values are bold (same font and
  size): "Output folder:", the folder path, "Whisper model:",
  "Performance:", "Captions:", "Device:" and their values.
- The white boxes are now 70% transparent (30% white), so the
  space artwork shows through them strongly; the muted text
  was darkened and the info line and status bar made bold so
  the text stays readable on the artwork.
- The GUI now reports how many queued clips were saved versus
  failed instead of implying every clip succeeded, and no
  longer displays a duplicate failure dialog for one failed
  clip.
- Pre-recorded clip exports no longer silently overwrite files
  from earlier runs; the next available filename is selected.
- Pass-through processing (reframing and captions both
  disabled) now copies the original video instead of moving
  it into the output folder; same-path no-op is safe and
  same-path processing is rejected to protect the original.
- YouTube-backed test helpers invoke `yt_dlp` through the
  active Python interpreter instead of assuming a Linux-only
  `.venv/bin` path.
- The Inno Setup script now has a UTF-8 BOM, so the Bengali
  installer text renders correctly.

### Fixed
- **Pre-recorded clips came out empty.** The GUI created an
  empty temp `.mp4` before downloading, and yt-dlp treats an
  existing file as "already downloaded", so no section was
  fetched and the pipeline got a 0-byte file. The worker now
  downloads into a fresh folder, `download_section` forces
  `overwrites`, and a 0-byte result is reported as an error.
- **Live recorder failures were silent.** If ffmpeg died
  (network drop, expired URL, stream ended) monitoring carried
  on with an empty buffer. The monitor now detects it,
  reconnects up to 3 times with growing delays, reports
  progress in the log, and stops with a clear message if the
  stream is gone.
- **One bad clip could end all later clips.** Only
  `RingBufferError` was caught in the clip worker; any other
  error killed the thread. All errors are now caught, reported,
  and monitoring continues.
- **Busy chats fell behind.** The spike test scanned the whole
  5-minute baseline for every chat message. It now runs twice
  per second; every message is still counted.
- **Live chat ending was invisible.** The GUI log now says when
  chat stops, since spikes can no longer be detected.
- **Muxed streamlink streams crashed URL resolution**
  (`AttributeError: ... has no attribute 'url'`) instead of
  falling back to yt-dlp. A `.m3u8` URL with a query string is
  also recognised.
- Ring-buffer clip cutting no longer breaks on folder names
  containing an apostrophe.
- **Captions:** a time such as 59.996 s was written as the
  invalid `0:00:60.00`; words overlapping the next word caused
  caption flicker; `{`, `}` and `\` in a transcript could be
  parsed as ASS override tags.
- **Framing:** the crop path drifted ahead of the subject when
  `fps / sample_fps` was not a whole number (e.g. 25 fps), by
  about a second over a 40 s clip. Sources narrower than 9:16
  (tall phone video) were stretched; they are now cropped
  vertically. MediaPipe's detector is closed at exit, which
  removes a shutdown traceback.
- **Highlights:** a peak dropped for overlapping its neighbour
  near the start or end of a video was not replaced, so fewer
  than N clips were offered. Invalid timestamps such as `3:75`
  in comments are ignored.
- The installer spec listed `down-arrow.png` twice.
- Fixed: the Windows build's offline tests failed — the
  synthetic-video helper's drawbox slide could leave the frame on
  the Windows runner's ffmpeg (now clamped inside the frame), and
  the colon-in-path caption test cannot create its folder on
  Windows (it now uses the drive-letter colon already present in
  every Windows path).

### Verification
- Full suite: **99 passed, 0 failed** (7 deselected — tests
  needing live YouTube access, Whisper model downloads, or
  real-time playback). The 17 new regression tests fail 16 of
  17 against the previous code, confirming the fixes address
  real defects.
- Real 15s end-to-end render (Rick Astley 18–33s, tiny,
  Hormozi): 1080x1920 H.264 + AAC, exactly 15.000s, 25 words
  transcribed, subject reframed, Hormozi captions burned in —
  25.0s total.
- Still untested on a real PC: live-stream run, CUDA caption
  speed, Windows installer build, macOS build.

## v1.0.2 — 2026-11-20

### Performance
- Added Auto, Lite, Balanced and Fast profiles. Auto selects a profile using physical RAM and CPU core count; Lite reduces frame sampling and detector input resolution for low-end PCs.
- Reworked reframing to stream frames directly to FFmpeg instead of writing an intermediate MPEG-4 file and re-encoding it.
- When captions and reframing are both enabled, ASS subtitles are burned during the same final encode.
- Added one-time probes for NVIDIA NVENC, Intel Quick Sync and AMD AMF; falls back to tuned x264 when no hardware encoder passes the probe.
- Cached the active faster-whisper model between clips, enabled greedy decoding for faster short-clip transcription, and used CTranslate2 for CUDA availability detection without requiring PyTorch. (VAD was tried here and removed: it drops sung vocals on real song audio, returning zero words.)
- Scaled detector input frames and bounded ONNX Runtime CPU threads; prefer CUDAExecutionProvider when available.
- Put temporary processing files on the output volume to avoid cross-volume copies.
- Connected performance and device settings through the GUI, live processing and CLI.
- Updated package version metadata to 1.0.2.

### Fixed
- Certificate errors no longer silently disable TLS verification: yt-dlp now retries against the OS certificate store (`compat_opts={'no-certifi'}`), which holds a corporate/MITM proxy CA that certifi's bundled store lacks. Disabling verification now needs the explicit opt-in `CUT2CLIP_ALLOW_INSECURE_YTDLP=1`.
- Installer version was 1.0.1 while the code said 1.0.2; all version metadata (code, pyproject, installer, changelog) now says 1.0.2.

### Verification
- Full suite: 74 tests. First full run: 73 passed, 1 failed — the
  failure was a real regression: `vad_filter=True` dropped all words
  on real song audio (0 words on Rick Astley 30–45s, where the old
  settings return 42). VAD was removed (greedy decoding kept);
  the caption + pipeline tests (16) then re-ran green, so all 74
  tests pass. Two stale test fakes were also fixed (GUI worker now
  accepts `device`/`performance_mode`; live-monitor fake accepts
  `performance_mode`/`device`).
- Real 15s end-to-end render (Rick Astley 18–33s, tiny, Hormozi,
  performance auto → lite on this VM): 1080x1920 h264 + AAC,
  exactly 15.000s, 25 words transcribed, subject reframed,
  Hormozi captions burned in — 26.1s total (transcribe 5.3s +
  single-encode reframe 20.7s), about 10x faster than the old
  two-pass pipeline (~259s for the same 15s).
- TLS: real download retried against the OS certificate store
  after the certifi bundle failed (verification stays on).
- Still untested on a real PC: live-stream run, CUDA caption
  speed, macOS build.

## v1.0.1 — 2026-11-20

### Added
- Modern dark UI: gradient hero header, violet-to-pink gradient
  buttons, styled tabs, lists and log. The live Start button turns
  red while monitoring is running.
- GUI theme tests that build the main window offscreen and verify
  the theme and a realistic pre-recorded state render.
- C2C app icon: bold white C2C letters with a violet-to-pink-to-orange glow on a dark navy tile, matching the GUI theme. The Windows installer and the exe now carry it.
- Three new caption styles alongside Hormozi (still the default): **TikTok** — words cycle through bright pink, yellow, cyan and green, the current word pops bigger; **karaoke** — the current word is bright white and pops, un-sung words are dimmed grey; **neon** — bold white words with a thick cyan outline glow, the current word in magenta. Picked in the GUI settings (remembered between runs) or with the CLI `--caption-style` flag (`process` and `live`).
- **Auto-clip top 3**: after Detect on a pre-recorded video, one button processes the top 3 highlight windows automatically — no ticking needed.
- **Comment spikes** for pre-recorded ranking: comments that mention a timestamp ("1:23", "1:02:03") vote for that moment, so a scene viewers kept commenting on can outrank a slightly stronger replay peak nobody mentioned (60% heatmap + 40% comment density). Fetched with plain yt-dlp, no API key, capped at 100 comments; when comments are disabled or unavailable the heatmap alone is used.

### Changed
- Renamed the app from Shorts App to Cut2Clip: GitHub repo `khan-rayhan/shorts-app` → `khan-rayhan/cut2clip`, installer `Cut2Clip-Setup-*.exe`, exe `cut2clip.exe`, window title and hero text, CLI program name, and package name. Saved settings are kept (the settings location is unchanged).
- Pre-recorded section downloads now allow up to 1080p instead of 720p, preferring H.264 (`avc1`) with a fallback chain: `bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba[ext=m4a]/b[height<=1080][ext=mp4]`. A 40-second 1080p section is about 30–60 MB, so the download size is not a concern; the H.264 preference still avoids the VP9/webm downloads that stall on some proxies. Audio stays `m4a` on purpose — plain best-audio picks Opus/Vorbis, which cannot go into an MP4, so yt-dlp would switch the output to MKV instead.
- The mode formerly called "VOD" is now **Pre-Recorded** everywhere the user sees it: GUI tab and labels, CLI messages, README. Internal names (e.g. `VodClipWorker`) are unchanged.

### Fixed
- Windows: captions failed to burn because the `.ass` path (`C:\...`) was passed to the ffmpeg filter unquoted. The path is now quoted and escaped.
- Split-screen layout stretched the picture (a round object came out 1.74x too tall on top and 0.80x too squat below). Panels now keep the source aspect ratio; the top panel sits on a blurred copy instead of being stretched.
- Live mode saved raw 16:9 cuts. Every live clip now goes through reframe and captions. Cutting and processing run in separate workers so a slow render never lets the 80s buffer expire. A failed or interrupted clip keeps its raw cut as `<name>-raw.mp4`.
- The audio fallback downloaded the whole audio track to disk. It is now streamed through ffmpeg and scored in memory (`ingestion.download_audio` is replaced by `ingestion.audio_stream_source`; the CLI `--keep-audio` option is removed).
- `download_section` now checks the result with ffprobe and deletes it with an error if the file is far longer than requested.
- `process_clip` and `Framer.reframe_video` used fixed temp file names, so two clips processed at once overwrote each other.
- Closing the GUI or stopping the monitor no longer destroys a running worker thread, and the live buffer folder is deleted when monitoring stops.
- **Live monitor could not resolve any live stream** ("Could not resolve stream" with an empty cause) on the installed app. Root cause: streamlink 8.x loads its 138 built-in plugins lazily from `plugins/_plugins.json` and the `streamlink/plugins/*.py` modules, and the PyInstaller spec only listed `streamlink` as a hidden import — the bundle shipped streamlink with no plugins at all, so every URL failed with an empty `NoPluginError` (reproduced locally with the plugin files stripped). The spec now uses `collect_all("streamlink")` (it has no PyInstaller hook, so this is safe) plus the streamlink dist-info so the lazy-load checksum can run.
- Same class of bug, found by audit: `ctranslate2` has no hook either, and on Windows it glob-loads `*.dll` files out of its own package directory with `ctypes` — invisible to static analysis. The spec now uses `collect_all("ctranslate2")` too.
- As a backup for live resolving, `resolve_stream_url` now falls back to yt-dlp when streamlink fails or finds no stream, and the error names both causes instead of an empty message. The GUI live log now shows the full traceback for a monitor failure, so a future failure is diagnosable from the log alone.

## v1.0.0 — 2026-11-18

First release. A desktop app (Windows first, macOS second) that
turns video and live stream URLs into 40-second vertical
Shorts/Reels (9:16, 1080x1920, H.264/AAC, MP4).

### Added
- URL input with automatic VOD vs live detection (yt-dlp).
- Mode A (VOD): Most Replayed heatmap extraction, with an audio
  energy plus transcript hook-density fallback; non-overlapping
  40-second windows around the peaks.
- Mode B (live): chat velocity monitoring (Z-score > 2.5),
  80-second rolling ring buffer, 40-second clip per spike
  (t-20s to t+20s).
- Auto-framing: MediaPipe face detection with EMA smoothing,
  YOLOv8n (ONNX Runtime) fallback, split-screen for multiple
  speakers.
- Auto-captions: faster-whisper word timestamps, Hormozi-style
  pop-up subtitles burned in with FFmpeg.
- PySide6 GUI: detect, VOD clip list, live monitor, job queue,
  progress, finished-clip list, persistent settings.
- PyInstaller one-file build (Windows guide in
  `packaging/build-windows.md`).

### Fixed during final verification
- `download_section` downloaded the whole video instead of the
  40-second window: the Python API has no `download_sections`
  option — the CLI strings map to a `download_ranges` callback.
  Also capped formats to 720p MP4 (uncapped picked a 229 MB 4K
  AV1 file; generic `bv*+ba` picked webm that stalls on some
  proxies).
- `process` failed at the last step when the output folder was
  on a different filesystem from /tmp (`os.replace` cannot
  rename across filesystems). The final move now uses
  `shutil.move`.
- The bundle spec now also collects libEGL/libGLESv2 from the
  durable `~/mediapipe-libs` copies, so a VM replacement no
  longer produces a bundle that fails at startup with
  "ImportError: libEGL.so.1".

### Known issues
- The real live-stream run could not be completed on the build
  VM (streamlink cannot reach YouTube through the VM's proxy);
  monitor logic is proven by synthetic burst tests. First live
  run on a real PC is a manual check.
- The macOS build is untested (no Mac was available).
- First launch of the one-file bundle is slow (it unpacks
  itself); Whisper models download on first use (~75 MB for
  tiny).
- MediaPipe prints a harmless `TypeError: 'NoneType' object is
  not callable` warning from its FaceDetector teardown at
  shutdown. It does not affect the output.
- Facebook live chat is not supported in v1 (needs login/API
  approval). YouTube and Twitch first.
