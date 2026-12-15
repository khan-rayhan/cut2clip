"""Packaging tests: the PyInstaller spec must ship every runtime
data file the app opens by path, or the installed app fails where
the source tree works."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "cut2clip.spec"


def test_spec_collects_chat_downloader():
    """Regression: live chat died in the installed v1.0.3 with
    "No such file or directory: .../chat_downloader/formatting/
    custom_formats.json" because the spec never collected it."""
    text = SPEC.read_text(encoding="utf-8")
    match = re.search(r"for package in \(([^)]*)\)", text)
    assert match is not None
    assert "chat_downloader" in match.group(1)


def test_chat_downloader_data_file_is_collectable():
    """The JSON chat-downloader opens at runtime must be among the
    files PyInstaller would collect for the package."""
    pytest.importorskip("PyInstaller",
                        reason="PyInstaller is only needed to build")
    from PyInstaller.utils.hooks import collect_data_files
    files = collect_data_files("chat_downloader")
    assert any(src.endswith("custom_formats.json") for src, _dest in files)


def test_version_consistent_everywhere():
    """Release guard: src/__init__.py, pyproject.toml and the
    Inno Setup installer must all carry the same version, or the
    installer filename and the in-app update check disagree."""
    from src import __version__

    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE)
    assert match is not None and match.group(1) == __version__
    installer = (ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8-sig")
    match = re.search(r'#define AppVersion "([^"]+)"', installer)
    assert match is not None and match.group(1) == __version__


def test_ytdlp_floor_consistent():
    """requirements.txt and pyproject.toml pin the same yt-dlp
    floor, and the installed yt-dlp satisfies it (the bundled
    copy is what the frozen app ships)."""
    from src import updates

    floors = []
    for name in ("requirements.txt", "pyproject.toml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        match = re.search(r"yt-dlp>=([0-9.]+)", text)
        assert match is not None, name
        floors.append(match.group(1))
    assert floors[0] == floors[1]
    installed = updates.installed_ytdlp_version()
    assert installed is not None
    assert updates.compare_versions(installed, floors[0]) >= 0


def test_installer_is_english_only():
    """The installer UI is English: no Bangla strings anywhere in
    the Inno Setup script, and the language is pinned to the
    built-in English messages with no detection/dialog."""
    text = (ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8-sig")
    assert not re.search(r"[ঀ-৿]", text)
    assert 'Name: "english"; MessagesFile: "compiler:Default.isl"' in text
    assert "LanguageDetectionMethod=none" in text
    assert "{cm:CreateDesktopIcon}" in text
    assert "{cm:LaunchProgram,Cut2Clip}" in text


def test_exe_has_version_resource_and_manifest():
    """SmartScreen/Explorer showed "Unknown publisher": the exe
    shipped with no version resource and no manifest. The spec
    must embed both on Windows, with metadata matching the app
    version."""
    from src import __version__

    spec = SPEC.read_text(encoding="utf-8")
    assert "version=EXE_VERSION" in spec
    assert "manifest=EXE_MANIFEST" in spec

    info = (ROOT / "packaging" / "version_info.txt").read_text(
        encoding="utf-8")
    for field in ("CompanyName", "ProductName", "FileDescription",
                  "FileVersion", "ProductVersion"):
        assert field in info, field
    assert "Rayhan Khan" in info and "Cut2Clip" in info
    assert f"'FileVersion', '{__version__}'" in info
    tuple_form = "(" + ", ".join(__version__.split(".")) + ", 0)"
    assert f"filevers={tuple_form}" in info

    manifest = (ROOT / "packaging" / "app.manifest").read_text(
        encoding="utf-8")
    assert 'level="asInvoker"' in manifest
    assert f'version="{__version__}.0"' in manifest


def test_installer_version_info_and_stable_appid():
    """The Setup exe needs its own VersionInfo block and a stable
    AppId, or Windows cannot show a publisher for the installer
    and upgrades lose their identity."""
    text = (ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8-sig")
    assert "AppId={{" in text
    assert "AppPublisher=Rayhan Khan" in text
    for key in ("VersionInfoVersion=", "VersionInfoCompany=",
                "VersionInfoDescription=", "VersionInfoProductName=",
                "VersionInfoProductVersion="):
        assert key in text, key



def test_workflow_publishes_installer_sha256_checksum():
    """The release workflow must publish a .sha256 beside the
    installer so downloads can be verified against the build."""
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
        encoding="utf-8")
    assert "Write installer SHA-256 checksum" in wf
    assert "Get-FileHash" in wf and "SHA256" in wf
    assert wf.count("Cut2Clip-Setup-*.exe.sha256") >= 2


def test_dependabot_and_codeql_configured():
    """Dependabot update PRs (pip + Actions) and CodeQL scanning
    must stay configured so dependency/code vulnerabilities
    surface instead of going unnoticed."""
    dep = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert 'package-ecosystem: "pip"' in dep
    assert 'package-ecosystem: "github-actions"' in dep
    codeql = (ROOT / ".github" / "workflows" / "codeql.yml").read_text(
        encoding="utf-8")
    assert "github/codeql-action/analyze" in codeql
    assert "security-events: write" in codeql


def test_workflow_attests_provenance_and_publishes_sbom():
    """Each release installer gets a SLSA build-provenance
    attestation and an SPDX SBOM beside it."""
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
        encoding="utf-8")
    assert "actions/attest-build-provenance" in wf
    assert "attestations: write" in wf and "id-token: write" in wf
    assert "anchore/sbom-action" in wf
    assert wf.count("Cut2Clip-sbom.spdx.json") >= 2
