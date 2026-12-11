"""Detect this machine's CPU and GPU so the Settings tab can show
what device clips will actually run on.

Stdlib only, plus optional imports (torch, ctranslate2,
onnxruntime) that are skipped when absent. Detection never
raises and never makes network calls: a machine with no torch
and no GPU just reports "no GPU". Results are cached after the
first detection; call :func:`refresh` to re-detect (the Refresh
button in the Settings tab).
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field

_NVIDIA_SMI_TIMEOUT = 5.0  # seconds; detection must never hang the UI


@dataclass
class DeviceInfo:
    """What this machine has. ``gpus`` is a list of
    {"name": str, "memory_mb": int | None}; empty means no GPU
    was found. ``cuda_version`` is None when CUDA is not
    available; ``onnx_providers`` is None when onnxruntime is
    not installed."""
    cpu_name: str = "Unknown CPU"
    cpu_cores: int = 1
    gpus: list = field(default_factory=list)
    cuda_available: bool = False
    cuda_version: str | None = None
    onnx_providers: list | None = None

    @property
    def gpu_name(self) -> str | None:
        """First GPU's name, or None when there is no GPU."""
        return self.gpus[0]["name"] if self.gpus else None

    @property
    def gpu_display(self) -> str:
        """One line for the Settings tab, e.g.
        "NVIDIA GeForce RTX 4060 (8.0 GB)"."""
        if not self.gpus:
            return "No GPU detected"
        gpu = self.gpus[0]
        memory = gpu.get("memory_mb")
        if memory:
            return f"{gpu['name']} ({memory / 1024:.1f} GB)"
        return gpu["name"]

    @property
    def cpu_display(self) -> str:
        """One line for the Settings tab, e.g.
        "Intel Core i7-12700H (14 cores)"."""
        return f"{self.cpu_name} ({self.cpu_cores} cores)"

    @property
    def cuda_display(self) -> str:
        """One line for the Settings tab. A GPU with no CUDA
        version is NOT "Available": the driver answered but no
        CUDA version could be read, so say so instead of
        claiming CUDA works."""
        if self.cuda_version:
            return f"Available {self.cuda_version}"
        if not self.gpus:
            return "Not available"
        return "GPU found, CUDA version unknown"


def _cpu_name() -> str:
    """Best-effort CPU model name; never raises."""
    try:
        # Linux: "model name : Intel(R) Core(TM) ..." in /proc/cpuinfo.
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    name = line.split(":", 1)[1].strip()
                    if name:
                        return name
    except Exception:
        pass
    try:
        name = platform.processor()
        if name:
            return name
    except Exception:
        pass
    try:
        return platform.machine() or "Unknown CPU"
    except Exception:
        return "Unknown CPU"


def _gpus_from_torch() -> list | None:
    """GPUs via torch, or None when torch is absent / has no CUDA."""
    try:
        import torch
    except Exception:
        return None
    try:
        if not torch.cuda.is_available():
            return None
        gpus = []
        for i in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(i)
            memory_mb = None
            try:
                memory_mb = int(props.total_memory // (1024 * 1024))
            except Exception:
                pass
            gpus.append({"name": torch.cuda.get_device_name(i),
                         "memory_mb": memory_mb})
        return gpus or None
    except Exception:
        return None


def _run_nvidia_smi(args: list[str]) -> str | None:
    """One nvidia-smi call with a short timeout; None on any failure."""
    if shutil.which("nvidia-smi") is None:
        return None
    try:
        result = subprocess.run(
            ["nvidia-smi"] + args, capture_output=True, text=True,
            timeout=_NVIDIA_SMI_TIMEOUT)
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _gpus_from_nvidia_smi() -> list | None:
    """GPUs via ``nvidia-smi --query-gpu=name,memory.total``; None
    when nvidia-smi is absent or finds no GPU."""
    out = _run_nvidia_smi(["--query-gpu=name,memory.total",
                           "--format=csv,noheader"])
    if not out:
        return None
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if not parts or not parts[0]:
            continue
        memory_mb = None
        if len(parts) > 1:
            match = re.match(r"(\d+)", parts[1])
            if match:
                memory_mb = int(match.group(1))
        gpus.append({"name": parts[0], "memory_mb": memory_mb})
    return gpus or None


def _cuda_version_from_nvidia_smi() -> str | None:
    """The "CUDA Version: 12.4" line of plain ``nvidia-smi`` output."""
    out = _run_nvidia_smi([])
    if not out:
        return None
    match = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", out)
    return match.group(1) if match else None


def _onnx_providers() -> list | None:
    """onnxruntime execution providers, or None when it is not
    installed."""
    try:
        import onnxruntime as ort
    except Exception:
        return None
    try:
        return list(ort.get_available_providers())
    except Exception:
        return None


def detect() -> DeviceInfo:
    """Detect CPU/GPU/CUDA/onnxruntime. Never raises; on any
    failure the field just stays at its "not found" default."""
    info = DeviceInfo()
    try:
        info.cpu_name = _cpu_name()
    except Exception:
        pass
    try:
        info.cpu_cores = os.cpu_count() or 1
    except Exception:
        pass
    # torch first (it also tells us CUDA works); nvidia-smi as the
    # fallback for machines without torch.
    gpus = _gpus_from_torch()
    cuda_version = None
    if gpus is not None:
        try:
            import torch
            cuda_version = getattr(torch.version, "cuda", None) or None
        except Exception:
            cuda_version = None
    if gpus is None:
        gpus = _gpus_from_nvidia_smi()
    if gpus is not None:
        info.gpus = gpus
    if cuda_version is None and gpus:
        cuda_version = _cuda_version_from_nvidia_smi()
    info.cuda_version = cuda_version
    # ``cuda_available`` means a GPU answered through torch or
    # nvidia-smi — not that CUDA actually works for Whisper. A
    # GPU can be present while the CUDA runtime ctranslate2
    # needs is broken or missing, so resolve_device() below
    # re-checks with ctranslate2 before ever claiming CUDA is
    # usable; that check is the final word.
    info.cuda_available = bool(gpus)
    info.onnx_providers = _onnx_providers()
    return info


_CACHED: DeviceInfo | None = None


def is_cached() -> bool:
    """True when a detection result is already cached (so
    get_info() returns instantly without detecting). The GUI
    uses this to avoid triggering a slow synchronous detection
    from a signal fired before the worker has finished."""
    return _CACHED is not None


def get_info(force: bool = False) -> DeviceInfo:
    """Cached detection: detect once, re-detect only when
    ``force`` is set (the Settings tab's Refresh button)."""
    global _CACHED
    if _CACHED is None or force:
        _CACHED = detect()
    return _CACHED


def refresh() -> DeviceInfo:
    """Re-run detection and return the fresh result."""
    return get_info(force=True)


def _ctranslate2_cuda_count() -> int | None:
    """ctranslate2's CUDA device count, or None when ctranslate2
    cannot be imported or queried. This is the check Whisper
    itself uses (captions.transcribe_words, auto mode), so it is
    the only check that can say whether device="cuda" will
    actually work for transcription."""
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return None


def resolve_device(mode: str) -> tuple[str, str]:
    """Resolve a Device setting ("auto" / "cpu" / "cuda") to the
    backend actually used, plus a human-readable reason.

    Both "auto" and "cuda" go through ctranslate2, exactly as
    captions.py's transcribe_words() does for "auto": a GPU
    being present is not enough — ctranslate2 must report a
    CUDA device, or the explicit "cuda" choice falls back to
    CPU with a reason instead of handing WhisperModel a
    device="cuda" it cannot use."""
    mode = (mode or "auto").lower()
    if mode == "cpu":
        return "cpu", "CPU selected"
    if mode == "cuda":
        if not get_info().cuda_available:
            return ("cpu",
                    "CUDA selected but no CUDA GPU found — falling back to CPU")
        count = _ctranslate2_cuda_count()
        if count is None:
            return ("cpu",
                    "CUDA selected but the CUDA check is unavailable — "
                    "falling back to CPU")
        if count <= 0:
            return ("cpu",
                    "CUDA selected but ctranslate2 reports no CUDA "
                    "device — falling back to CPU")
        return "cuda", "CUDA selected and a CUDA GPU was found"
    # auto: exactly the transcribe_words() logic in captions.py.
    count = _ctranslate2_cuda_count()
    if count is None:
        return "cpu", "Auto: CUDA check unavailable — using CPU"
    if count > 0:
        return "cuda", "Auto: CUDA GPU found"
    return "cpu", "Auto: no CUDA GPU found — using CPU"


def active_backend_text(backend: str, info: DeviceInfo | None = None
                        ) -> str:
    """One line for the "Active backend" row, e.g.
    "CUDA — NVIDIA GeForce RTX 4060" or "CPU — no GPU in use"."""
    info = info or get_info()
    if backend == "cuda":
        name = info.gpu_name
        return f"CUDA — {name}" if name else "CUDA"
    return "CPU — no GPU in use"
