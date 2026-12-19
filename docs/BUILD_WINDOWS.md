YT DOWNLOADER 4.4.4 - WINDOWS SELF-CONTAINED BUILD
==================================================

This package builds an onedir Windows application and an Inno Setup installer.
The resulting installer includes Python application dependencies plus FFmpeg and
FFprobe. End users do not need to install Python or FFmpeg separately.

IMPORTANT: FFmpeg is a separate third-party project. You are responsible for
retaining its exact license notices and corresponding source/provenance material
for the precise binary build you redistribute. This README is not legal advice.

1. GET A WINDOWS X64 LGPL STATIC BUILD OF FFMPEG
------------------------------------------------
Start from the official FFmpeg download page:
https://www.ffmpeg.org/download.html

The official page links Windows builds, including BtbN builds. In the BtbN
release assets, select the Windows x64 STATIC LGPL archive (not GPL, GPL-shared,
nonfree, or an ARM64 archive). The archive name typically contains:
  win64-lgpl

The BtbN build project explains the difference between LGPL and GPL variants:
https://github.com/FFmpeg-Builds/FFmpeg-Builds

Do not assume the word "LGPL" in an archive name alone proves compliance. Check
the actual ffmpeg -buildconf output and keep the exact release/source reference.

2. PLACE THE EXECUTABLES
------------------------
Extract the archive. Locate ffmpeg.exe and ffprobe.exe (usually in a bin folder)
and copy both into:
  vendor\ffmpeg\bin\ffmpeg.exe
  vendor\ffmpeg\bin\ffprobe.exe

3. PRESERVE LICENSE AND PROVENANCE
----------------------------------
Create vendor\ffmpeg\licenses\COPYING.LGPLv2.1 using the LGPLv2.1 license
text supplied with the FFmpeg source/build. Do not substitute an unrelated copy.

Create vendor\ffmpeg\NOTICE.txt with at least:
  FFmpeg project: https://ffmpeg.org/
  Build provider: BtbN / FFmpeg-Builds
  Exact release/tag or commit:
  Archive filename:
  Variant: Windows x64 static LGPL
  Build configuration: paste the complete output of ffmpeg.exe -buildconf

Create vendor\ffmpeg\SOURCE_URL.txt containing the exact URL for the matching
FFmpeg source code and build scripts for the binary release you selected. Retain
a copy of that matching source archive and all applicable third-party notices.
If the build provider's license terms require additional source or notices, include
them too. Review FFmpeg's official legal guidance before public redistribution:
https://www.ffmpeg.org/legal.html

4. BUILD
--------
Install Python 3 (with the Python launcher) and Inno Setup 6.
Run build_windows.bat. It validates that both FFmpeg executables and the required
provenance files exist, then builds dist\YTDownloader.

5. BRANDING INCLUDED
--------------------
The build includes the YT Downloader logo, Windows .ico application icon,
window title-bar icon, in-app header branding, and branded Inno Setup wizard.
The executable embeds product/version metadata (4.4.4).

6. CREATE THE INSTALLER
-----------------------
Open YTDownloader.iss in Inno Setup 6 and click Compile (Ctrl+F9).
The installer is written to installer_output\YTDownloader-Setup-4.4.4.exe.

7. TEST ON A CLEAN WINDOWS MACHINE
----------------------------------
Install without Python or FFmpeg installed. Test MP3 conversion, MP4 merging,
ffprobe detection, queue persistence, settings, logs, upgrade, and uninstall.
Confirm user data in %LOCALAPPDATA%\YTDownloader is preserved.

The application build is not considered release-ready until the exact bundled
FFmpeg build, license notices, matching source availability, and clean-machine
tests have all been verified.


8. YOUTUBE COOKIES (OPTIONAL)
-----------------------------
The application can use cookies from a locally signed-in browser profile or a
user-selected cookies.txt file. Configure this under Ajustes > Acceso a YouTube.
Cookies are authentication credentials: never include them in the installer,
public repository, diagnostic report, or shared ZIP. Each end user must configure
their own browser session or local cookies file. Browser cookie access may require
closing the browser first. Cookies can expire and do not guarantee access.
