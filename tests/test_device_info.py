"""Unit tests for src/device_info.py.

Everything is mocked: no real torch, nvidia-smi, onnxruntime or
ctranslate2 is needed, and detection never touches the network.
"""

import sys
from types import ModuleType, SimpleNamespace
from unittest import mock

import pytest

from src import device_info
from src.device_info import DeviceInfo


@pytest.fixture(autouse=True)
def _reset_cache():
    """Detection is cached module-wide; every test starts fresh."""
    device_info._CACHED = None
    yield
    device_info._CACHED = None


def _make_torch(version_cuda="12.4",
                devices=(("NVIDIA GeForce RTX 4060", 8192),)):
    """A fake torch module with CUDA available and *devices* GPUs."""
    torch_mod = ModuleType("torch")
    torch_mod.cuda = SimpleNamespace(
        is_available=lambda: True,
        device_count=lambda: len(devices),
        get_device_name=lambda i: devices[i][0],
        get_device_properties=lambda i: SimpleNamespace(
            total_memory=devices[i][1] * 1024 * 1024),
    )
    torch_mod.version = SimpleNamespace(cuda=version_cuda)
    return torch_mod


def _make_ctranslate2(count):
    mod = ModuleType("ctranslate2")
    mod.get_cuda_device_count = lambda: count
    return mod


def _make_onnxruntime(providers=("CUDAExecutionProvider",
                                 "CPUExecutionProvider")):
    mod = ModuleType("onnxruntime")
    mod.get_available_providers = lambda: list(providers)
    return mod


def _no_torch_no_smi(monkeypatch):
    """Block every detection path except onnxruntime."""
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: None)


# ------------------------------------------------------------ detect()

def test_detect_torch_gpu(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", _make_torch())
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert info.gpus == [{"name": "NVIDIA GeForce RTX 4060",
                          "memory_mb": 8192}]
    assert info.cuda_available is True
    assert info.cuda_version == "12.4"
    assert info.gpu_name == "NVIDIA GeForce RTX 4060"
    assert info.gpu_display == "NVIDIA GeForce RTX 4060 (8.0 GB)"
    assert info.cuda_display == "Available 12.4"
    assert info.onnx_providers is None
    assert info.cpu_cores >= 1
    assert info.cpu_name


def test_detect_torch_multiple_gpus(monkeypatch):
    devices = (("NVIDIA GeForce RTX 4060", 8192),
               ("NVIDIA GeForce RTX 3060", 12288))
    monkeypatch.setitem(sys.modules, "torch", _make_torch(devices=devices))
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert len(info.gpus) == 2
    assert info.gpus[1]["name"] == "NVIDIA GeForce RTX 3060"
    assert info.gpus[1]["memory_mb"] == 12288
    # The first GPU is the one shown.
    assert info.gpu_name == "NVIDIA GeForce RTX 4060"


def test_detect_no_torch_no_smi(monkeypatch):
    _no_torch_no_smi(monkeypatch)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert info.gpus == []
    assert info.cuda_available is False
    assert info.cuda_version is None
    assert info.gpu_name is None
    assert info.gpu_display == "No GPU detected"
    assert info.cuda_display == "Not available"
    assert info.onnx_providers is None


def test_detect_torch_without_cuda(monkeypatch):
    """torch installed but CUDA unavailable: no GPU, no fallback
    confusion."""
    torch_mod = _make_torch()
    torch_mod.cuda.is_available = lambda: False
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert info.gpus == []
    assert info.cuda_available is False


def test_detect_torch_raising_never_raises(monkeypatch):
    """A broken torch must not take detection down with it."""
    torch_mod = _make_torch()
    torch_mod.cuda.is_available = lambda: 1 / 0
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert info.gpus == []
    assert info.cuda_available is False


def test_detect_nvidia_smi_fallback(monkeypatch):
    """No torch: nvidia-smi supplies the GPU and the CUDA version."""
    query_out = "NVIDIA GeForce RTX 3060, 12288 MiB\n"
    plain_out = (
        "| NVIDIA-SMI 550.00       Driver Version: 550.00       "
        "CUDA Version: 12.4     |\n")
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: "/usr/bin/nvidia-smi")

    def fake_run(cmd, **kwargs):
        # cmd is ["nvidia-smi", "--query-gpu=name,memory.total", ...]
        # for the GPU query and ["nvidia-smi"] for the plain output.
        if any(a.startswith("--query-gpu") for a in cmd):
            return SimpleNamespace(returncode=0, stdout=query_out)
        return SimpleNamespace(returncode=0, stdout=plain_out)

    monkeypatch.setattr(device_info.subprocess, "run", fake_run)
    info = device_info.detect()
    assert info.gpus == [{"name": "NVIDIA GeForce RTX 3060",
                          "memory_mb": 12288}]
    assert info.cuda_available is True
    assert info.cuda_version == "12.4"
    assert info.gpu_display == "NVIDIA GeForce RTX 3060 (12.0 GB)"


def test_detect_nvidia_smi_absent(monkeypatch):
    """nvidia-smi missing (FileNotFoundError): no GPU, no crash."""
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(device_info.subprocess, "run",
                        mock.Mock(side_effect=FileNotFoundError))
    info = device_info.detect()
    assert info.gpus == []
    assert info.cuda_available is False
    assert info.cuda_version is None


def test_detect_nvidia_smi_nonzero_exit(monkeypatch):
    """nvidia-smi failing (non-zero exit): no GPU, no crash."""
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(device_info.subprocess, "run",
                        lambda cmd, **kw: SimpleNamespace(
                            returncode=1, stdout=""))
    info = device_info.detect()
    assert info.gpus == []
    assert info.cuda_available is False


def test_cuda_version_from_torch_not_smi(monkeypatch):
    """torch's CUDA version wins; nvidia-smi is never even run."""
    monkeypatch.setitem(sys.modules, "torch", _make_torch("11.8"))
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    run = mock.Mock()
    monkeypatch.setattr(device_info.subprocess, "run", run)
    info = device_info.detect()
    assert info.cuda_version == "11.8"
    run.assert_not_called()


def test_cuda_version_from_smi_line(monkeypatch):
    """No torch: the "CUDA Version:" line of plain nvidia-smi."""
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: "/usr/bin/nvidia-smi")

    def fake_run(cmd, **kwargs):
        if any(a.startswith("--query-gpu") for a in cmd):
            return SimpleNamespace(
                returncode=0,
                stdout="NVIDIA GeForce GTX 1660, 6144 MiB\n")
        return SimpleNamespace(
            returncode=0,
            stdout="CUDA Version: 12.1\n")

    monkeypatch.setattr(device_info.subprocess, "run", fake_run)
    info = device_info.detect()
    assert info.gpus == [{"name": "NVIDIA GeForce GTX 1660",
                          "memory_mb": 6144}]
    assert info.cuda_version == "12.1"


def test_detect_nvidia_smi_gpu_without_cuda_version(monkeypatch):
    """nvidia-smi finds a GPU but reports no CUDA version: the
    display must not claim CUDA is "Available"."""
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setattr(device_info.shutil, "which",
                        lambda name: "/usr/bin/nvidia-smi")

    def fake_run(cmd, **kwargs):
        if any(a.startswith("--query-gpu") for a in cmd):
            return SimpleNamespace(
                returncode=0,
                stdout="NVIDIA GeForce RTX 4060, 8192 MiB\n")
        # Plain nvidia-smi output with no "CUDA Version:" line.
        return SimpleNamespace(returncode=0, stdout="no version here\n")

    monkeypatch.setattr(device_info.subprocess, "run", fake_run)
    info = device_info.detect()
    assert info.gpus == [{"name": "NVIDIA GeForce RTX 4060",
                          "memory_mb": 8192}]
    assert info.cuda_version is None
    assert info.cuda_display == "GPU found, CUDA version unknown"
    assert "Available" not in info.cuda_display
    _no_torch_no_smi(monkeypatch)
    monkeypatch.setitem(sys.modules, "onnxruntime",
                        _make_onnxruntime())
    info = device_info.detect()
    assert info.onnx_providers == ["CUDAExecutionProvider",
                                   "CPUExecutionProvider"]


def test_onnx_providers_absent(monkeypatch):
    _no_torch_no_smi(monkeypatch)
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    info = device_info.detect()
    assert info.onnx_providers is None


def test_gpu_display_without_memory():
    info = DeviceInfo(gpus=[{"name": "NVIDIA GeForce RTX 4060",
                             "memory_mb": None}])
    assert info.gpu_display == "NVIDIA GeForce RTX 4060"


def test_cuda_display_variants():
    assert DeviceInfo(cuda_available=False).cuda_display == "Not available"
    assert (DeviceInfo(cuda_available=True, cuda_version="12.4")
            .cuda_display == "Available 12.4")
    # A GPU with no CUDA version must not claim "Available".
    assert (DeviceInfo(
        gpus=[{"name": "NVIDIA GeForce RTX 4060", "memory_mb": 8192}],
        cuda_available=True, cuda_version=None)
        .cuda_display == "GPU found, CUDA version unknown")


def test_cpu_display():
    info = DeviceInfo(cpu_name="Intel Core i7-12700H", cpu_cores=14)
    assert info.cpu_display == "Intel Core i7-12700H (14 cores)"


# ------------------------------------------------------------ caching

def test_get_info_caches(monkeypatch):
    """Second call returns the same object; detect runs once."""
    detect = mock.Mock(return_value=DeviceInfo(cpu_name="Cached CPU"))
    monkeypatch.setattr(device_info, "detect", detect)
    first = device_info.get_info()
    second = device_info.get_info()
    assert first is second
    assert first.cpu_name == "Cached CPU"
    detect.assert_called_once()


def test_refresh_redetects(monkeypatch):
    """refresh() re-runs detection and replaces the cached object."""
    calls = []

    def fake_detect():
        calls.append(1)
        return DeviceInfo(cpu_name=f"CPU #{len(calls)}")

    monkeypatch.setattr(device_info, "detect", fake_detect)
    first = device_info.get_info()
    assert first.cpu_name == "CPU #1"
    second = device_info.refresh()
    assert second is not first
    assert second.cpu_name == "CPU #2"
    assert device_info.get_info() is second
    assert len(calls) == 2


# ------------------------------------------------------------ resolve_device()

def _gpu_info():
    return DeviceInfo(
        cpu_name="Intel Core i7-12700H", cpu_cores=14,
        gpus=[{"name": "NVIDIA GeForce RTX 4060", "memory_mb": 8192}],
        cuda_available=True, cuda_version="12.4",
        onnx_providers=["CUDAExecutionProvider", "CPUExecutionProvider"])


def _no_gpu_info():
    return DeviceInfo(cpu_name="Intel Core i5-8250U", cpu_cores=4,
                      gpus=[], cuda_available=False, cuda_version=None,
                      onnx_providers=["CPUExecutionProvider"])


def test_resolve_cpu_always_cpu(monkeypatch):
    """CPU mode is CPU whatever the hardware is."""
    monkeypatch.setattr(device_info, "get_info", lambda force=False: _gpu_info())
    assert device_info.resolve_device("cpu") == ("cpu", "CPU selected")


def test_resolve_cuda_with_gpu(monkeypatch):
    monkeypatch.setattr(device_info, "get_info", lambda force=False: _gpu_info())
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        _make_ctranslate2(1))
    backend, reason = device_info.resolve_device("cuda")
    assert backend == "cuda"
    assert "CUDA" in reason


def test_resolve_cuda_gpu_but_ctranslate2_no_cuda(monkeypatch):
    """GPU present, but ctranslate2 reports no CUDA device:
    explicit CUDA must fall back to CPU with a reason naming
    ctranslate2 — handing WhisperModel device="cuda" here would
    raise."""
    monkeypatch.setattr(device_info, "get_info", lambda force=False: _gpu_info())
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        _make_ctranslate2(0))
    backend, reason = device_info.resolve_device("cuda")
    assert backend == "cpu"
    assert "ctranslate2" in reason
    assert "falling back" in reason


def test_resolve_cuda_gpu_but_ctranslate2_missing(monkeypatch):
    """GPU present, but ctranslate2 cannot be imported: CUDA
    cannot be verified, so fall back to CPU."""
    monkeypatch.setattr(device_info, "get_info", lambda force=False: _gpu_info())
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    backend, reason = device_info.resolve_device("cuda")
    assert backend == "cpu"
    assert "falling back" in reason


def test_resolve_cuda_without_gpu_falls_back(monkeypatch):
    monkeypatch.setattr(device_info, "get_info",
                        lambda force=False: _no_gpu_info())
    backend, reason = device_info.resolve_device("cuda")
    assert backend == "cpu"
    assert "falling back" in reason


def test_resolve_auto_cuda_found(monkeypatch):
    """auto mirrors captions.py: ctranslate2 count > 0 -> cuda."""
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        _make_ctranslate2(1))
    backend, reason = device_info.resolve_device("auto")
    assert backend == "cuda"
    assert "CUDA GPU found" in reason


def test_resolve_auto_no_cuda(monkeypatch):
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        _make_ctranslate2(0))
    backend, reason = device_info.resolve_device("auto")
    assert backend == "cpu"
    assert "no CUDA GPU" in reason


def test_resolve_auto_ctranslate2_missing(monkeypatch):
    """ctranslate2 import failure -> cpu, same as captions.py."""
    monkeypatch.setitem(sys.modules, "ctranslate2", None)
    backend, reason = device_info.resolve_device("auto")
    assert backend == "cpu"
    assert "unavailable" in reason


def test_resolve_unknown_mode_defaults_to_auto(monkeypatch):
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        _make_ctranslate2(0))
    backend, _reason = device_info.resolve_device("bogus")
    assert backend == "cpu"


# ------------------------------------------------------------ active_backend_text()

def test_active_backend_text():
    info = _gpu_info()
    assert (device_info.active_backend_text("cuda", info)
            == "CUDA — NVIDIA GeForce RTX 4060")
    assert (device_info.active_backend_text("cpu", info)
            == "CPU — no GPU in use")
    no_gpu = _no_gpu_info()
    assert device_info.active_backend_text("cuda", no_gpu) == "CUDA"
    assert (device_info.active_backend_text("cpu", no_gpu)
            == "CPU — no GPU in use")


def test_active_backend_text_uses_cached_info(monkeypatch):
    """No info passed: the cached detection supplies the GPU name."""
    monkeypatch.setattr(device_info, "get_info",
                        lambda force=False: _gpu_info())
    assert (device_info.active_backend_text("cuda")
            == "CUDA — NVIDIA GeForce RTX 4060")
