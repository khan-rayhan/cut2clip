"""Batch processing queue for Cut2Clip.

A sequential queue of clip jobs with pause/stop, per-clip error
isolation (one failure never stops the queue) and JSON
persistence. The queue itself is synchronous: ``run()`` processes
tasks in the calling thread, so the GUI/CLI decides which thread
that is. The default processor is ``pipeline.process_clip``; tests
and the CLI can inject their own.

Fixed from the 100-file zip version (2026-12-16): it deadlocked on
the first ``add_task`` (the lock was held while processing, which
re-acquired it), imported performance helpers that do not exist,
could not save state (missing ``sys`` import, unserializable
callback in the JSON), miscounted completed tasks, and spawned
fire-and-forget threads/timers for every callback.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional


class QueueState(Enum):
    IDLE = "idle"
    PROCESSING = "processing"
    PAUSED = "paused"
    FINISHED = "finished"


@dataclass
class ClipTask:
    """One clip to process in the batch queue."""

    input_path: str
    output_path: str
    performance_mode: str = "auto"
    model: str = "tiny"
    caption_style: str = "hormozi"
    aspect: str = "vertical"
    device: str = "auto"
    do_reframe: bool = True
    do_captions: bool = True
    effects: Any = None
    music_path: str | None = None
    music_volume: float = 0.25
    caption_language: str | None = None
    clip_duration: float = 40.0
    task_id: Optional[str] = None
    # Runtime only; never serialized.
    progress_callback: Optional[Callable[[dict], Any]] = field(
        default=None, repr=False, compare=False)

    def to_dict(self) -> dict:
        data = {k: v for k, v in vars(self).items()
                if k != "progress_callback"}
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ClipTask":
        known = {f for f in cls.__dataclass_fields__} - {"progress_callback"}
        return cls(**{k: v for k, v in (data or {}).items() if k in known})


def _default_processor(task: ClipTask) -> str:
    from .pipeline import process_clip

    def _progress(frac: float, label: str) -> None:
        if task.progress_callback:
            task.progress_callback({
                "type": "progress",
                "pct": int(round(frac * 100)),
                "label": label,
                "clip_path": task.output_path,
            })

    return process_clip(
        task.input_path, task.output_path, model=task.model,
        do_reframe=task.do_reframe, do_captions=task.do_captions,
        caption_style=task.caption_style, device=task.device,
        performance_mode=task.performance_mode, progress_cb=_progress,
        aspect=task.aspect, caption_language=task.caption_language,
        effects=task.effects, music_path=task.music_path,
        music_volume=task.music_volume)


class BatchQueue:
    """Sequential clip queue. ``add_task`` only enqueues; call
    ``run()`` to process (in the current thread). ``stop()`` and
    ``pause()`` are safe to call from another thread: they take
    effect between clips, never mid-encode."""

    def __init__(self, processor: Optional[Callable[[ClipTask], str]] = None,
                 progress_callback: Optional[Callable[[dict], Any]] = None,
                 on_clip_complete: Optional[Callable[[str, Any], Any]] = None,
                 on_queue_complete: Optional[Callable[[], Any]] = None):
        self._processor = processor or _default_processor
        self._progress_callback = progress_callback
        self._on_clip_complete = on_clip_complete
        self._on_queue_complete = on_queue_complete
        self._tasks: list[ClipTask] = []
        self._index = 0
        self._completed = 0
        self._state = QueueState.IDLE
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ queue

    def add_task(self, task: ClipTask) -> None:
        with self._lock:
            self._tasks.append(task)
            if self._state == QueueState.FINISHED:
                self._state = QueueState.IDLE

    def add_task_from_dict(self, data: dict) -> None:
        self.add_task(ClipTask.from_dict(data))

    def remove_task(self, index: int) -> bool:
        with self._lock:
            if self._index <= index < len(self._tasks):
                self._tasks.pop(index)
                return True
            return False

    def clear_queue(self) -> None:
        with self._lock:
            self._tasks = self._tasks[:self._index]
            if self._state != QueueState.PROCESSING:
                self._state = QueueState.IDLE

    @property
    def state(self) -> QueueState:
        return self._state

    @property
    def current_task(self) -> Optional[ClipTask]:
        if self._state == QueueState.PROCESSING and \
                0 <= self._index < len(self._tasks):
            return self._tasks[self._index]
        return None

    @property
    def completed_count(self) -> int:
        return self._completed

    @property
    def total_tasks(self) -> int:
        return len(self._tasks)

    # ------------------------------------------------------------ control

    def pause(self) -> None:
        self._pause.set()
        if self._state == QueueState.PROCESSING:
            self._state = QueueState.PAUSED

    def resume(self) -> None:
        self._pause.clear()
        if self._state == QueueState.PAUSED:
            self._state = QueueState.PROCESSING

    def stop(self) -> None:
        """Stop after the current clip; queued clips do not run."""
        self._stop.set()
        self._pause.clear()

    # ------------------------------------------------------------ run

    def run(self) -> int:
        """Process queued clips one at a time. Returns how many
        completed (successfully or not) in this run."""
        if self._stop.is_set():
            self._state = QueueState.IDLE
            return 0
        self._state = QueueState.PROCESSING
        ran = 0
        while True:
            if self._stop.is_set():
                self._state = QueueState.IDLE
                break
            while self._pause.is_set() and not self._stop.is_set():
                self._state = QueueState.PAUSED
                time.sleep(0.05)  # poll resume()/stop()
            if self._stop.is_set():
                self._state = QueueState.IDLE
                break
            with self._lock:
                if self._index >= len(self._tasks):
                    self._state = QueueState.FINISHED
                    break
                task = self._tasks[self._index]
            self._state = QueueState.PROCESSING
            self._process_single_clip(task)
            with self._lock:
                self._index += 1
                self._completed += 1
            ran += 1
        if self._state == QueueState.FINISHED and self._on_queue_complete:
            self._on_queue_complete()
        return ran

    def _process_single_clip(self, task: ClipTask) -> None:
        try:
            output = self._processor(task) or task.output_path
        except Exception as exc:  # one failure never stops the queue
            if self._on_clip_complete:
                self._on_clip_complete(task.output_path, str(exc))
            if self._progress_callback:
                self._progress_callback({
                    "type": "clip_error", "pct": 0,
                    "label": f"Error: {str(exc)[:80]}",
                    "clip_path": task.output_path,
                })
            return
        if self._on_clip_complete:
            self._on_clip_complete(output, None)
        if self._progress_callback:
            self._progress_callback({
                "type": "clip_done", "pct": 100,
                "label": f"Completed: {os.path.basename(output)}",
                "clip_path": output,
            })

    # ------------------------------------------------------------ persistence

    def save_state(self, path: str) -> bool:
        state = {
            "tasks": [t.to_dict() for t in self._tasks],
            "index": self._index,
            "completed": self._completed,
            "state": self._state.value,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            return True
        except (OSError, TypeError, ValueError) as exc:
            print(f"Warning: Could not save queue state: {exc}",
                  file=sys.stderr)
            return False

    @classmethod
    def load_state(cls, path: str, processor=None,
                   progress_callback=None, on_clip_complete=None,
                   on_queue_complete=None) -> "BatchQueue":
        queue = cls(processor=processor,
                    progress_callback=progress_callback,
                    on_clip_complete=on_clip_complete,
                    on_queue_complete=on_queue_complete)
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
            queue._tasks = [ClipTask.from_dict(t)
                            for t in state.get("tasks", [])]
            queue._index = max(0, min(int(state.get("index", 0)),
                                      len(queue._tasks)))
            queue._completed = int(state.get("completed", queue._index))
            # A loaded queue never auto-starts; run() is explicit.
            queue._state = QueueState.IDLE
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            print(f"Warning: Could not load queue state: {exc}",
                  file=sys.stderr)
        return queue


def create_default_queue() -> BatchQueue:
    return BatchQueue()
