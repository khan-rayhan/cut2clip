; Inno Setup script for Cut2Clip (Windows installer).
; Built by the GitHub Actions workflow (.github/workflows/
; build-windows.yml) — it runs: iscc packaging\installer.iss
; from the repo root, after PyInstaller has produced
; dist\cut2clip.exe. FFmpeg is already bundled inside that
; exe by cut2clip.spec, so the installer only copies files.
; Per-user install: no admin rights needed.

#define AppVersion "1.0.10"

[Setup]
; Stable AppId: keeps upgrades/uninstall identity consistent
; across versions. Never change it.
AppId={{26075027-82E1-5FF1-A9B5-7C0FAF1F025D}
AppName=Cut2Clip
AppVersion={#AppVersion}
AppVerName=Cut2Clip {#AppVersion}
AppPublisher=Rayhan Khan
AppPublisherURL=https://github.com/khan-rayhan/cut2clip
AppSupportURL=https://github.com/khan-rayhan/cut2clip/issues
AppUpdatesURL=https://github.com/khan-rayhan/cut2clip/releases
AppCopyright=Copyright (c) 2026 Rayhan Khan
; Version resource on the Setup exe itself, so Explorer and
; SmartScreen can show who made it instead of a blank publisher.
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany=Rayhan Khan
VersionInfoDescription=Cut2Clip Setup
VersionInfoProductName=Cut2Clip
VersionInfoProductVersion={#AppVersion}.0
VersionInfoCopyright=Copyright (c) 2026 Rayhan Khan
VersionInfoOriginalFileName=Cut2Clip-Setup-{#AppVersion}.exe
DefaultDirName={autopf}\Cut2Clip
DefaultGroupName=Cut2Clip
OutputDir=..\installer
OutputBaseFilename=Cut2Clip-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
LanguageDetectionMethod=none
ShowLanguageDialog=no
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\cut2clip.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\cut2clip.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Cut2Clip"; Filename: "{app}\cut2clip.exe"
Name: "{autodesktop}\Cut2Clip"; Filename: "{app}\cut2clip.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Run]
Filename: "{app}\cut2clip.exe"; Description: "{cm:LaunchProgram,Cut2Clip}"; Flags: nowait postinstall skipifsilent
