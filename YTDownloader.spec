# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)
datas = []
binaries = []
hiddenimports = []

for package in ("customtkinter", "yt_dlp", "PIL", "cryptography", "certifi"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# Branded application assets (window icon and in-app logo).
asset_dir = ROOT / "assets"
for filename in ("yt_downloader_logo.png", "yt_downloader_icon.ico"):
    candidate = asset_dir / filename
    if not candidate.is_file():
        raise SystemExit(f"Missing branding asset: {candidate}")
    datas.append((str(candidate), "assets"))

# Required self-contained FFmpeg bundle for distributable Windows builds.
ffmpeg_dir = ROOT / "vendor" / "ffmpeg" / "bin"
for filename in ("ffmpeg.exe", "ffprobe.exe"):
    candidate = ffmpeg_dir / filename
    if not candidate.is_file():
        raise SystemExit(f"Missing required bundled dependency: {candidate}")
    binaries.append((str(candidate), "vendor/ffmpeg/bin"))

# Preserve third-party license and provenance notices in the installed app.
license_dir = ROOT / "vendor" / "ffmpeg" / "licenses"
for candidate in license_dir.glob("*"):
    if candidate.is_file():
        datas.append((str(candidate), "vendor/ffmpeg/licenses"))
for filename in ("NOTICE.txt", "SOURCE_URL.txt"):
    candidate = ROOT / "vendor" / "ffmpeg" / filename
    if not candidate.is_file():
        raise SystemExit(f"Missing FFmpeg provenance file: {candidate}")
    datas.append((str(candidate), "vendor/ffmpeg"))

a = Analysis(
    [str(ROOT / "yt_downloader.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test", "unittest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="YTDownloader",
    icon=str(ROOT / "assets" / "yt_downloader_icon.ico"),
    version=str(ROOT / "version_info.txt"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="YTDownloader",
)
