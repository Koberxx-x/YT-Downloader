@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo   YT Downloader - Self-contained Windows Build
echo ============================================
where py >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python launcher "py" not found.
  pause
  exit /b 1
)
if not exist "yt_downloader.py" (
  echo ERROR: yt_downloader.py is missing.
  pause
  exit /b 1
)
if not exist "assets\yt_downloader_icon.ico" (
  echo ERROR: assets\yt_downloader_icon.ico is missing.
  pause
  exit /b 1
)
if not exist "assets\yt_downloader_logo.png" (
  echo ERROR: assets\yt_downloader_logo.png is missing.
  pause
  exit /b 1
)
if not exist "version_info.txt" (
  echo ERROR: version_info.txt is missing.
  pause
  exit /b 1
)
if not exist "vendor\ffmpeg\bin\ffmpeg.exe" (
  echo ERROR: vendor\ffmpeg\bin\ffmpeg.exe is missing.
  echo Extract the Windows x64 LGPL static FFmpeg build as described in README_BUILD.txt.
  pause
  exit /b 1
)
if not exist "vendor\ffmpeg\bin\ffprobe.exe" (
  echo ERROR: vendor\ffmpeg\bin\ffprobe.exe is missing.
  pause
  exit /b 1
)
if not exist "vendor\ffmpeg\NOTICE.txt" (
  echo ERROR: vendor\ffmpeg\NOTICE.txt is missing.
  pause
  exit /b 1
)
if not exist "vendor\ffmpeg\SOURCE_URL.txt" (
  echo ERROR: vendor\ffmpeg\SOURCE_URL.txt is missing.
  pause
  exit /b 1
)
if not exist "vendor\ffmpeg\licenses\COPYING.LGPLv2.1.txt" (
  echo ERROR: LGPL license text is missing from vendor\ffmpeg\licenses.
  pause
  exit /b 1
)

"vendor\ffmpeg\bin\ffmpeg.exe" -version > "%TEMP%\ytd_ffmpeg_version.txt" 2>&1
if errorlevel 1 (
  echo ERROR: Bundled FFmpeg could not be executed.
  type "%TEMP%\ytd_ffmpeg_version.txt"
  pause
  exit /b 1
)
"vendor\ffmpeg\bin\ffmpeg.exe" -buildconf > "%TEMP%\ytd_ffmpeg_buildconf.txt" 2>&1
findstr /i /c:"--enable-gpl" /c:"--enable-nonfree" "%TEMP%\ytd_ffmpeg_buildconf.txt" >nul
if not errorlevel 1 (
  echo ERROR: This package appears to enable GPL or nonfree components.
  echo Use the LGPL build selected in README_BUILD.txt and verify its build configuration.
  pause
  exit /b 1
)

echo FFmpeg version:
type "%TEMP%\ytd_ffmpeg_version.txt"
py -3 -m venv .venv
if errorlevel 1 goto :error
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto :error
pip install -r requirements-build.txt
if errorlevel 1 goto :error
pyinstaller --noconfirm --clean YTDownloader.spec
if errorlevel 1 goto :error
echo.
echo Build completed: dist\YTDownloader\YTDownloader.exe (v4.4.4)
echo FFmpeg included: dist\YTDownloader\vendor\ffmpeg\bin\
echo Compile YTDownloader.iss with Inno Setup 6 to create the installer.
echo.
pause
exit /b 0
:error
echo.
echo BUILD FAILED. Review the error above.
pause
exit /b 1
