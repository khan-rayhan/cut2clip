"""Memory-conscious, single-encode clip processing pipeline."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time

from . import captions, framing, ingestion
from .effects import video_filter as _effects_filter
from .framing import aspect_size
from .performance import ffmpeg_timeout, get_profile, run_ffmpeg


def _mix_music_only(input_path: str, music_path: str, music_volume: float,
                    music_has_voice: bool, output_path: str,
                    cancel_cb=None) -> str:
    """Mix a music track under the clip's voice, video stream-copied.

    Used when neither reframing nor captions are requested, so the
    music still lands in the same single pass as everything else."""
    from .effects import music_audio_chain
    graph = music_audio_chain(music_volume, music_has_voice,
                              voice="[0:a]", music="[1:a]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", input_path,
           "-stream_loop", "-1", "-i", music_path,
           "-filter_complex", graph,
           "-map", "0:v:0", "-map", "[aout]",
           "-c:v", "copy", "-c:a", "aac", "-shortest",
           "-movflags", "+faststart", output_path]
    result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(),
                          label="ffmpeg music mix", cancel_cb=cancel_cb)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg music mix failed: {result.stderr[-300:]}")
    return output_path


def _video_size(path: str) -> tuple[int, int] | None:
    """(width, height) of the first video stream via ffprobe, or
    None when it cannot be read. Used to size effects filters for
    the no-reframe paths, where the frame keeps the source size
    instead of the aspect output size."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30)
        w, h = result.stdout.strip().splitlines()[0].split(",")
        return int(w), int(h)
    except Exception:
        return None


def _render_effects_only(input_path: str, output_path: str,
                         video_filters: str,
                         music_path: str | None = None,
                         music_volume: float = 0.25,
                         music_has_voice: bool = True,
                         performance_mode: str = "auto", cancel_cb=None) -> str:
    """Apply effects (and optional music) without reframing or
    captions, in one encode at the source frame size. Previously
    this combination silently dropped the effects: the no-reframe
    branch only mixed music or copied the input."""
    from .effects import music_audio_chain
    from .performance import ffmpeg_video_args
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", input_path]
    if music_path:
        cmd += ["-stream_loop", "-1", "-i", music_path,
                "-filter_complex",
                f"[0:v]{video_filters}[v];" + music_audio_chain(
                    music_volume, music_has_voice,
                    voice="[0:a]", music="[1:a]"),
                "-map", "[v]", "-map", "[aout]",
                *ffmpeg_video_args(performance_mode),
                "-c:a", "aac", "-shortest"]
    else:
        cmd += ["-vf", video_filters,
                *ffmpeg_video_args(performance_mode),
                "-c:a", "copy"]
    cmd += ["-movflags", "+faststart", output_path]
    result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(),
                        label="ffmpeg effects", cancel_cb=cancel_cb)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg effects failed: {result.stderr[-300:]}")
    return output_path


def _render_manual_layout(input_path: str, output_path: str,
                          layout_dict: dict, out_w: int, out_h: int,
                          ass_path: str | None = None,
                          video_filters: str | None = None,
                          music_path: str | None = None,
                          music_volume: float = 0.25,
                          music_has_voice: bool = True,
                          performance_mode: str = "auto",
                          cancel_cb=None) -> str:
    """Compose a manual video+webcam layout in one ffmpeg encode:
    split the source, crop/scale each frame, overlay them on the
    output canvas, then effects and caption burn-in, with the
    original (or music-mixed) audio muxed in the same pass."""
    from .effects import music_audio_chain
    from .framing import _escape_filter_path
    from .manual_frames import ManualLayout, ffmpeg_filter_graph
    from .performance import ffmpeg_video_args
    layout = ManualLayout.from_dict(layout_dict)
    graph = ffmpeg_filter_graph(layout, out_w, out_h)
    vf_parts = []
    if video_filters:
        vf_parts.append(video_filters)
    if ass_path:
        vf_parts.append(f"ass={_escape_filter_path(ass_path)}")
    if vf_parts:
        graph += f";[vout]{','.join(vf_parts)}[vfinal]"
        video_label = "[vfinal]"
    else:
        video_label = "[vout]"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", input_path]
    if music_path:
        cmd += ["-stream_loop", "-1", "-i", music_path]
        graph += ";" + music_audio_chain(
            music_volume, music_has_voice,
            voice="[0:a]", music="[1:a]")
        audio_label = "[aout]"
    else:
        audio_label = "0:a:0?"
    cmd += ["-filter_complex", graph,
            "-map", video_label, "-map", audio_label,
            *ffmpeg_video_args(performance_mode),
            "-c:a", "aac", "-shortest", "-movflags", "+faststart",
            output_path]
    result = run_ffmpeg(cmd, timeout=ffmpeg_timeout(),
                        label="ffmpeg manual layout", cancel_cb=cancel_cb)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg manual layout failed: {result.stderr[-500:]}")
    return output_path


def process_clip(input_path: str, output_path: str,
                 model: str = "tiny",
                 do_reframe: bool = True,
                 do_captions: bool = True,
                 caption_style: str = "hormozi",
                 log=print,
                 device: str = "auto",
                 performance_mode: str = "auto",
                 progress_cb=None,
                 aspect: str = "vertical",
                 caption_language: str | None = None,
                 effects=None,
                 music_path: str | None = None,
                 music_volume: float = 0.25,
                 framing_offset: float = 0.0,
                 framing_zoom: float = 1.0,
                 framing_keyframes=None,
                 caption_custom: dict | None = None,
                 manual_layout: dict | None = None,
                 cancel_cb=None) -> str:
    """Process a clip with bounded-memory intermediates and one video encode.

    Transcription is performed on the source before re-framing. When both
    re-framing and captions are enabled, FFmpeg burns the ASS subtitles in the
    same encode that writes the vertical video, avoiding a second lossy pass.
    ``progress_cb`` (optional) is called as ``progress_cb(frac, label)``
    with ``frac`` 0..1 across the whole clip: transcription 0-0.30,
    subject tracking and the encode 0.30-1.0 (the encode reports real
    frame-by-frame progress; without captions the encode spans 0-1.0).

    v2 options (all default to the old behaviour): ``aspect`` is
    "vertical" (1080x1920), "square" (1080x1080) or "landscape"
    (1920x1080); ``caption_language`` is a Whisper language code or
    None for auto-detect; ``effects`` is a preset name or a list of
    effect names (see effects.EFFECT_PRESETS), composed into the
    same encode; ``music_path`` mixes a music file under the voice
    (ducked while someone speaks); ``framing_offset`` (-1..1) and
    ``framing_zoom`` (>=1) shift/zoom the tracked crop for the
    review re-render; ``framing_keyframes`` is a list of (time_s,
    offset, zoom) points that vary the framing over the clip
    (anchored at the offset/zoom values at t=0). ``caption_custom``
    is a dict of custom caption values (font, size, colours,
    outline, blur) used when ``caption_style`` is "custom"; the
    four presets ignore it. ``manual_layout`` is a
    src.manual_frames.ManualLayout dict: when enabled, the main
    video frame and webcam frame are placed by hand and composed
    with one ffmpeg split/crop/overlay graph instead of
    auto-framing (shift/zoom/keyframes are ignored for that
    render); effects, captions and music still apply in the
    same encode.
    """
    started = time.time()
    input_abs = os.path.normcase(os.path.realpath(os.path.abspath(input_path)))
    output_abs = os.path.normcase(os.path.realpath(os.path.abspath(output_path)))
    same_path = input_abs == output_abs
    effects_requested = effects not in (None, "none", [])
    if same_path and (do_reframe or do_captions or effects_requested
                      or music_path):
        raise ValueError("Input and output paths must be different; the original video is protected.")
    if same_path:
        log("No processing requested; source file left unchanged.")
        if progress_cb is not None:
            progress_cb(1.0, "Done (no changes)")
        return input_path
    out_w, out_h = aspect_size(aspect)  # raises on an unknown aspect
    # Effects filters that bake in frame dimensions (zoom punch
    # crop, shake scale, letterbox bars) must match the frame they
    # run on: the aspect output size when reframing, the source
    # size when not.
    if do_reframe:
        vf = _effects_filter(effects, out_w, out_h)
    else:
        src_w, src_h = _video_size(input_path) or (out_w, out_h)
        vf = _effects_filter(effects, src_w, src_h)
    if music_path and not os.path.isfile(music_path):
        raise ValueError(f"Music file not found: {music_path!r}")
    music_has_voice = (ingestion.has_audio_stream(input_path)
                       if music_path else True)

    profile = get_profile(performance_mode)
    selected_model = model or profile.whisper_model
    log(f"Performance profile: {profile.name}")
    output_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(output_dir, exist_ok=True)
    # Keep temporary files on the destination volume so final promotion is
    # an atomic rename rather than a potentially expensive cross-drive copy.
    work = tempfile.mkdtemp(prefix="cut2clip-", dir=output_dir)
    # Transcription takes the first 30% of the bar when captions are on;
    # otherwise the encode spans the whole bar.
    base = 0.30 if do_captions else 0.0
    span = 1.0 - base

    def _emit(frac: float, label: str) -> None:
        if cancel_cb is not None:
            cancel_cb()
        if progress_cb is not None:
            progress_cb(max(0.0, min(1.0, frac)), label)

    try:
        ass_path = None
        if do_captions:
            step = time.time()
            _emit(0.02, "Transcribing…")
            # First run downloads the Whisper model (~75 MB for tiny).
            # It used to download silently inside transcribe_words, so
            # the bar froze at the transcribe step on Rayhan's PC
            # (2026-11-24). The download now reports real MB progress
            # through model_progress_cb, mapped into the transcribe
            # 0–30% span below; the "bar will pause" note survives
            # only as a fallback, when a download happened but
            # reported nothing.
            from .doctor import _whisper_cache_status
            _cached, _ = _whisper_cache_status()
            _download_reported: list[bool] = []

            def _model_progress(downloaded: int,
                                total: int | None) -> None:
                _download_reported.append(True)
                if total:
                    frac = 0.02 + (base - 0.02) * downloaded / total
                    label = (f"Downloading Whisper model… "
                             f"{downloaded / 1e6:.1f} / {total / 1e6:.1f} MB")
                else:
                    frac = 0.02
                    label = (f"Downloading Whisper model… "
                             f"{downloaded / 1e6:.1f} MB")
                _emit(frac, label)

            words = captions.transcribe_words(input_path, model=selected_model,
                                               device=device,
                                               cpu_threads=profile.ffmpeg_threads,
                                               language=caption_language,
                                               model_progress_cb=_model_progress)
            if not _cached and not _download_reported:
                log("First run: downloaded the Whisper caption model "
                    "— no download progress was reported.")
            log(f"Transcribed {len(words)} words with {selected_model} in {time.time() - step:.1f}s")
            _emit(base, f"Transcribed {len(words)} words")
            ass_path = os.path.join(work, "captions.ass")
            captions.words_to_ass(words, ass_path, style=caption_style,
                                  play_res=(out_w, out_h),
                                  custom_style=caption_custom)

        manual = None
        if manual_layout:
            from .manual_frames import ManualLayout
            candidate = ManualLayout.from_dict(manual_layout)
            if candidate.enabled:
                manual = candidate.to_dict()
        if do_reframe and manual is not None:
            step = time.time()
            _emit(base, "Composing manual frames…")
            staged_output = os.path.join(work, "final.mp4")
            _render_manual_layout(
                input_path, staged_output, manual, out_w, out_h,
                ass_path=ass_path, video_filters=vf,
                music_path=music_path, music_volume=music_volume,
                music_has_voice=music_has_voice,
                performance_mode=performance_mode,
                cancel_cb=cancel_cb)
            _emit(base + span, "Manual frames composed")
            log(f"Manual layout ({manual.get('preset')}) encoded "
                f"in {time.time() - step:.1f}s")
            current = staged_output
        elif do_reframe:
            step = time.time()
            _emit(base, "Finding subject…")
            framer = framing.Framer(input_path, performance_mode=performance_mode,
                                    aspect=aspect,
                                    offset_frac=framing_offset,
                                    zoom=framing_zoom,
                                    keyframes=framing_keyframes)
            layout = framer.compute_trajectory()
            staged_output = os.path.join(work, "final.mp4")
            framer.reframe_video(
                staged_output, ass_path=ass_path,
                video_filters=vf,
                music_path=music_path, music_volume=music_volume,
                music_has_voice=music_has_voice,
                progress_cb=lambda f: _emit(base + span * f,
                                            "Reframing & encoding…"))
            log(f"Reframed ({layout}) and encoded in {time.time() - step:.1f}s")
            current = staged_output
        elif ass_path:
            step = time.time()
            current = os.path.join(work, "captioned.mp4")
            captions.burn_captions(input_path, ass_path, current,
                                   performance_mode=performance_mode,
                                   music_path=music_path,
                                   music_volume=music_volume,
                                   music_has_voice=music_has_voice,
                                   video_filters=vf,
                                   cancel_cb=cancel_cb,
                                   progress_cb=lambda f: _emit(
                                       base + span * f, "Burning captions…"))
            log(f"Captions burned in {time.time() - step:.1f}s")
        else:
            if vf:
                # Effects (with or without music), no reframe, no
                # captions: one encode at the source frame size.
                step = time.time()
                current = os.path.join(work, "effects.mp4")
                _render_effects_only(
                    input_path, current, vf,
                    music_path=music_path, music_volume=music_volume,
                    music_has_voice=music_has_voice,
                    performance_mode=performance_mode,
                    cancel_cb=cancel_cb)
                log(f"Effects applied in {time.time() - step:.1f}s")
            elif music_path:
                # Music only: no reframe, no captions — mix the track
                # under the voice in one pass, video stream-copied.
                current = os.path.join(work, "music.mp4")
                _mix_music_only(input_path, music_path, music_volume,
                                music_has_voice, current,
                                cancel_cb=cancel_cb)
            else:
                current = input_path

        if cancel_cb is not None:
            cancel_cb()
        if os.path.abspath(current) != os.path.abspath(output_path):
            if os.path.abspath(current) == os.path.abspath(input_path):
                # Pass-through mode must never move the user's original file.
                # copy2 preserves metadata and leaves the source available.
                shutil.copy2(input_path, output_path)
            else:
                # The work folder is on the output volume, so promotion is atomic.
                os.replace(current, output_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    _emit(1.0, "Done")
    log(f"Done in {time.time() - started:.1f}s -> {output_path}")
    return output_path
