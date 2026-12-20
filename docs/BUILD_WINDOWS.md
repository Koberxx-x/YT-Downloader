# YT Downloader 4.5.2 - Windows build

## Overview

This project builds a self-contained Windows x64 application using
PyInstaller in onedir mode and an Inno Setup installer.

The distribution includes the Python application dependencies and the
FFmpeg/FFprobe binaries stored under `vendor/ffmpeg/bin`.

End users do not need to install Python or FFmpeg separately.

## FFmpeg license and provenance

FFmpeg is a separate third-party project. Its license and source/provenance
information must be retained when redistributing the binaries.

The current bundled build is identified in:

- `vendor/ffmpeg/NOTICE.txt`
- `vendor/ffmpeg/SOURCE_URL.txt`
- `vendor/ffmpeg/licenses/LICENSE.txt`

The supplied license file identifies GNU LGPL version 3. Do not rename it,
replace it with an LGPL 2.1 notice, or describe the build as LGPL 2.1.

The NOTICE and SOURCE_URL files identify the FFmpeg build and its provenance.
Keep these files and the applicable license notices with the distributed
application.

Before replacing the bundled FFmpeg binaries, verify the exact build
configuration, license, source availability and applicable third-party
notices. Do not assume that an archive name alone proves its license.

Official references:

- https://www.ffmpeg.org/download.html
- https://www.ffmpeg.org/legal.html
- https://github.com/FFmpeg-Builds/FFmpeg-Builds

## Required files

The following files must exist:

- `vendor/ffmpeg/bin/ffmpeg.exe`
- `vendor/ffmpeg/bin/ffprobe.exe`
- `vendor/ffmpeg/NOTICE.txt`
- `vendor/ffmpeg/SOURCE_URL.txt`
- `vendor/ffmpeg/licenses/LICENSE.txt`

The build script checks for the required binaries and license/provenance
files before starting the build.

## Build requirements

- Windows 10/11 x64
- Python with the Python launcher (`py`)
- Inno Setup 6
- Dependencies listed in `requirements-build.txt`

Run:

```powershell
.\build_windows.bat
```

The script creates or updates the local virtual environment and invokes
PyInstaller using `YTDownloader.spec`.

The resulting application directory is:

`dist\YTDownloader`

## Version metadata

The application version is defined in `yt_downloader.py`.

Windows executable version resources are defined in `version_info.txt`.
The installer version and output filename are defined in `YTDownloader.iss`.

Keep these values synchronized when preparing a release.

## Create the installer

After a successful PyInstaller build, compile `YTDownloader.iss` with
Inno Setup 6.

The installer is written to:

`installer_output\YTDownloader-Setup-4.5.2.exe`

## Release validation

Before distributing a release:

- Run the automated test suite.
- Confirm the executable starts on Windows.
- Verify FFmpeg and FFprobe detection.
- Test audio conversion and video merging.
- Test queue persistence, settings and logs.
- Test installation, upgrade and uninstall.
- Confirm user data under `%LOCALAPPDATA%\YTDownloader` is preserved.
- Test the updater and verify the signed installer before execution.
- Retain the applicable FFmpeg license and provenance material.

A successful build alone does not establish that all Windows runtime
and installation scenarios have been tested.

## YouTube cookies

Cookies are authentication credentials. Users must configure their own
browser session or local `cookies.txt` file.

Never include cookies in the installer, public repository, diagnostic
report or shared archive. Cookies may expire and do not guarantee access.
