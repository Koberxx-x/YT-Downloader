# YT Downloader

Aplicación de escritorio para Windows desarrollada en Python con CustomTkinter y yt-dlp. Permite gestionar descargas de audio y vídeo desde YouTube, con cola de trabajos, ajustes persistentes, historial, diagnóstico y configuración opcional de cookies locales.

> **Uso responsable:** utiliza la aplicación únicamente con contenido propio, de dominio público o para el que tengas autorización y respeta la legislación aplicable y las condiciones de la plataforma.

## Versión

**4.5.2** — versión en preparación.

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

El proyecto utiliza PyInstaller en modo `onedir`. Los binarios FFmpeg/FFprobe, su licencia y su documentación de procedencia se conservan en `vendor/ffmpeg/`. Consulta `docs/BUILD_WINDOWS.md` antes de redistribuir la aplicación.

**Importante:** los ejecutables de FFmpeg incluidos en el proyecto son componentes de terceros. Conserva sus avisos de licencia y la información de procedencia correspondientes a la compilación distribuida.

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
