# YT Downloader

Aplicación de escritorio para Windows desarrollada en Python con CustomTkinter y yt-dlp. Permite gestionar descargas de audio y vídeo desde YouTube, con cola de trabajos, ajustes persistentes, historial, diagnóstico y configuración opcional de cookies locales.

> **Uso responsable:** utiliza la aplicación únicamente con contenido propio, de dominio público o para el que tengas autorización y respeta la legislación aplicable y las condiciones de la plataforma.

## Versión

**4.4.4** — rama base del proyecto.

## Requisitos para desarrollo

- Windows 10/11 de 64 bits.
- Python 3.
- Inno Setup 6 (solo para generar el instalador).
- FFmpeg y FFprobe para conversión y combinación de audio/vídeo.

Instala las dependencias de compilación:

```powershell
py -3 -m venv .venv
.venv\\Scripts\\activate
python -m pip install --upgrade pip
pip install -r requirements-build.txt
```

## Compilación

El proyecto utiliza PyInstaller en modo `onedir`. Antes de ejecutar `build_windows.bat`, debes colocar una compilación de FFmpeg/FFprobe adecuada en `vendor\\ffmpeg\\bin\\` y completar la documentación de procedencia y licencias exigida por `docs/BUILD_WINDOWS.md`.

**Importante:** los ejecutables de FFmpeg no se versionan en este repositorio. Tampoco se debe incluir una compilación cuya licencia o procedencia no se haya verificado.

Ejecuta `build_windows.bat` y, una vez generado `dist\\YTDownloader`, compila `YTDownloader.iss` con Inno Setup 6.

## Datos locales y privacidad

La aplicación guarda sus ajustes, cola, historial y logs en el directorio de datos de usuario de Windows (`%LOCALAPPDATA%\\YTDownloader`). Las cookies de navegador o los archivos `cookies.txt` son credenciales de sesión: no los subas a GitHub ni los compartas.

## Estructura

- `yt_downloader.py`: aplicación principal.
- `assets/`: identidad visual e imágenes del instalador.
- `YTDownloader.spec`: configuración de PyInstaller.
- `YTDownloader.iss`: configuración del instalador Inno Setup.
- `build_windows.bat`: automatización de compilación.
- `docs/`: instrucciones y requisitos de distribución.
