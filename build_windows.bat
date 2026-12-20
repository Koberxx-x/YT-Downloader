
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
  echo ERROR: Application icon is missing.
  pause
  exit /b 1
)

if not exist "assets\yt_downloader_logo.png" (
  echo ERROR: Application logo is missing.
  pause
  exit /b 1
)

if not exist "version_info.txt" (
  echo ERROR: version_info.txt is missing.
  pause
  exit /b 1
)

if not exist "vendor\ffmpeg\bin\ffmpeg.exe" (
  echo ERROR: Bundled FFmpeg is missing.
  pause
  exit /b 1
)

if not exist "vendor\ffmpeg\bin\ffprobe.exe" (
  echo ERROR: Bundled FFprobe is missing.
  pause
  exit /b 1
)

if not exist "vendor\ffmpeg\NOTICE.txt" (
  echo ERROR: FFmpeg NOTICE.txt is missing.
  pause
  exit /b 1
)

if not exist "vendor\ffmpeg\SOURCE_URL.txt" (
  echo ERROR: FFmpeg SOURCE_URL.txt is missing.
  pause
  exit /b 1
)

if not exist "vendor\ffmpeg\licenses\LICENSE.txt" (
  echo ERROR: FFmpeg license file is missing.
  pause
  exit /b 1
)

echo.
echo Checking bundled FFmpeg...

"vendor\ffmpeg\bin\ffmpeg.exe" -version > "%TEMP%\ytd_ffmpeg_version.txt" 2>&1
if errorlevel 1 (
  echo ERROR: Bundled FFmpeg could not be executed.
  type "%TEMP%\ytd_ffmpeg_version.txt"
  pause
  exit /b 1
)

"vendor\ffmpeg\bin\ffmpeg.exe" -buildconf > "%TEMP%\ytd_ffmpeg_buildconf.txt" 2>&1
if errorlevel 1 (
  echo ERROR: Could not inspect FFmpeg build configuration.
  pause
  exit /b 1
)

findstr /i /c:"--enable-gpl" /c:"--enable-nonfree" "%TEMP%\ytd_ffmpeg_buildconf.txt" >nul
if not errorlevel 1 (
  echo ERROR: FFmpeg appears to enable GPL or nonfree components.
  pause
  exit /b 1
)

echo.
echo FFmpeg version:
type "%TEMP%\ytd_ffmpeg_version.txt"

echo.
echo Creating build environment...

py -3 -m venv .venv
if errorlevel 1 goto :error

call .venv\Scripts\activate.bat
if errorlevel 1 goto :error

python -m pip install --upgrade pip
if errorlevel 1 goto :error

pip install -r requirements-build.txt
if errorlevel 1 goto :error

echo.
echo Building YT Downloader...

pyinstaller --noconfirm --clean YTDownloader.spec
if errorlevel 1 goto :error

echo.
echo ============================================
echo BUILD COMPLETED SUCCESSFULLY
echo Version: 4.5.2
echo Output: dist\YTDownloader\YTDownloader.exe
echo ============================================
echo.
echo FFmpeg included:
echo dist\YTDownloader\vendor\ffmpeg\bin\
echo.
echo Compile YTDownloader.iss with Inno Setup 6.
echo.

pause
exit /b 0

:error
echo.
echo BUILD FAILED. Review the error above.
pause
exit /b 1
