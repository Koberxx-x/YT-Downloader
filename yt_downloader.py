import os
import sys
import json
import shutil
import threading
import queue
import tempfile
import urllib.request
import hashlib
import subprocess
import platform
import logging
from logging.handlers import RotatingFileHandler
import traceback
import re
from urllib.parse import urlparse
from pathlib import Path
from datetime import datetime

# IMPORTANT: configure the temp directory BEFORE importing yt-dlp,
# CustomTkinter, Pillow, or other third-party modules. Some libraries
# cache the Windows temp path on their first import/use.
APP_NAME = "YT Downloader"
APP_VERSION = "4.5.2"
MAX_URL_LENGTH = 2048
STANDARD_VIDEO_HEIGHTS = [144, 240, 360, 480, 720, 1080, 1440, 2160]
APP_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "YTDownloader"
TEMP_DIR = APP_DIR / "temp"
CACHE_DIR = APP_DIR / "cache"
LOG_DIR = APP_DIR / "logs"
LOG_FILE = LOG_DIR / "yt_downloader.log"
HISTORY_FILE = APP_DIR / "history.json"
QUEUE_FILE = APP_DIR / "queue.json"
SETTINGS_FILE = APP_DIR / "settings.json"

APP_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

for variable in ("TEMP", "TMP", "TMPDIR"):
    os.environ[variable] = str(TEMP_DIR)

tempfile.tempdir = str(TEMP_DIR)

# Validate the selected temporary directory immediately.
_temp_probe = TEMP_DIR / "startup_write_test.tmp"
_temp_probe.write_text("ok", encoding="utf-8")
_temp_probe.unlink()

class URLRedactionFilter(logging.Filter):
    """Redact URL strings from exception text and third-party messages."""
    URL_PATTERN = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)

    def filter(self, record):
        try:
            rendered = record.getMessage()
            rendered = self.URL_PATTERN.sub("[URL REDACTED]", rendered)
            record.msg = rendered
            record.args = ()
        except Exception:
            record.msg = "[LOG MESSAGE REDACTED: formatting error]"
            record.args = ()
        return True

def configure_logging():
    """Configure bounded rotating logs; never record full download URLs."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("yt_downloader")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = RotatingFileHandler(
            LOG_FILE, maxBytes=1_500_000, backupCount=5, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)s | %(threadName)s | %(message)s"
        ))
        handler.addFilter(URLRedactionFilter())
        logger.addHandler(handler)
    return logger

LOGGER = configure_logging()

def install_exception_logging():
    def handle_main_exception(exc_type, exc_value, exc_tb):
        LOGGER.critical(
            "Excepción no controlada",
            exc_info=(exc_type, exc_value, exc_tb)
        )
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = handle_main_exception

    if hasattr(threading, "excepthook"):
        def handle_thread_exception(args):
            LOGGER.critical(
                "Excepción no controlada en hilo %s",
                getattr(args.thread, "name", "desconocido"),
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
            )
        threading.excepthook = handle_thread_exception

install_exception_logging()

import customtkinter as ctk
import yt_dlp
from tkinter import filedialog, messagebox

try:
    from PIL import Image
    from PIL import Image as PILImage
except ImportError:
    Image = None
    PILImage = None


class DownloadCancelled(Exception):
    """Raised by the progress hook when the user cancels a download."""


def prepare_directories():
    """Create writable application folders and direct Python temp files there."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # Some Python/FFmpeg components use the process temp directory instead
    # of yt-dlp's configured temp path. Keep all of them out of System32.
    for variable in ("TEMP", "TMP", "TMPDIR"):
        os.environ[variable] = str(TEMP_DIR)
    tempfile.tempdir = str(TEMP_DIR)


class YouTubeDownloader(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")

        prepare_directories()

        LOGGER.info("%s %s iniciada", APP_NAME, APP_VERSION)
        LOGGER.info("Sistema: %s | Python: %s", platform.platform(), sys.version.split()[0])
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("940x800")
        self._set_application_icon()
        self.minsize(720, 600)
        self.events = queue.Queue()
        self.busy = False
        self.video_info = None
        self.available_video_heights = []
        self.available_codec_heights = {}
        self.preview_image = None
        self.analysis_in_progress = False
        self.last_analyzed_url = None
        self.paste_check_after_id = None
        self.typing_check_after_id = None
        self.video_thumbnail_path = None
        self.queue_thumbnail_images = []
        self.settings = self.load_settings()
        self.history = self.load_history()
        self.pending_jobs = self.load_queue()
        self.queue_running = False
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.cancel_event = threading.Event()
        self.queue_paused = False
        self.current_queue_position = None
        self.close_when_idle = False
        self.queue_tab_name = "Cola"
        self.playlist_mode = ctk.BooleanVar(value=False)

        self.destination = ctk.StringVar(value=self.settings.get("download_folder", str(Path.home() / "Downloads")))
        self.output_format = ctk.StringVar(value=self.settings.get("default_format", "MP4"))
        self.mp3_quality = ctk.StringVar(value=self.settings.get("mp3_quality", "192"))
        self.mp4_quality = ctk.StringVar(value=self.settings.get("mp4_quality", "1080"))
        self.video_codec = ctk.StringVar(value=self.settings.get("video_codec", "H.264"))

        self.configure(fg_color="#111318")
        self.create_interface()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_history()
        if self.pending_jobs:
            self.status_label.configure(
                text=f"Se han recuperado {len(self.pending_jobs)} descargas pendientes.",
                text_color="#22c55e"
            )
            self.details_label.configure(
                text="La cola anterior se ha restaurado. Puedes modificarla o iniciarla."
            )
        self.after(100, self.process_queue)
        # Check the application release asynchronously after the UI is ready.
        self.after(1800, self.check_app_update_automatic)

    def on_close(self):
        if self.queue_running:
            if not messagebox.askyesno(
                "Descarga en curso",
                "Hay una descarga activa. ¿Quieres cancelarla y cerrar la aplicación?\n"
                "Los trabajos pendientes se conservarán para el próximo inicio."
            ):
                return
            self.close_when_idle = True
            self.cancel_event.set()
            self.pause_event.set()
            self.save_queue()
            self.status_label.configure(text="Deteniendo la descarga antes de cerrar...", text_color="#f59e0b")
            return
        self.save_queue()
        self.destroy()

    def _resource_path(self, relative_path):
        """Resolve bundled resources in development and PyInstaller onedir builds."""
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        return base / relative_path

    def _set_application_icon(self):
        """Set the branded Windows title-bar/taskbar icon when available."""
        try:
            icon_path = self._resource_path(Path("assets") / "yt_downloader_icon.ico")
            if icon_path.is_file():
                self.iconbitmap(default=str(icon_path))
        except Exception as exc:
            LOGGER.warning("No se pudo aplicar el icono de ventana: %s", exc)

    def create_interface(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=28, pady=(22, 12))

        branding = ctk.CTkFrame(header, fg_color="transparent")
        branding.pack(anchor="w", fill="x")

        logo_path = self._resource_path(Path("assets") / "yt_downloader_logo.png")
        self.logo_image = None
        if logo_path.is_file() and PILImage is not None:
            try:
                logo_source = PILImage.open(logo_path).convert("RGBA")
                self.logo_image = ctk.CTkImage(
                    light_image=logo_source,
                    dark_image=logo_source,
                    size=(62, 62)
                )
                ctk.CTkLabel(branding, text="", image=self.logo_image).pack(
                    side="left", padx=(0, 14)
                )
            except Exception as exc:
                LOGGER.warning("No se pudo cargar el logotipo: %s", exc)

        heading = ctk.CTkFrame(branding, fg_color="transparent")
        heading.pack(side="left", fill="y", pady=(2, 0))
        ctk.CTkLabel(
            heading, text=f"YT Downloader  v{APP_VERSION}",
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color="#f4f4f5"
        ).pack(anchor="w")

        ctk.CTkLabel(
            heading, text="Descargas de audio y vídeo en una sola aplicación",
            font=ctk.CTkFont(size=13), text_color="#B8C2D1"
        ).pack(anchor="w", pady=(3, 0))

        self.tabs = ctk.CTkTabview(
            self, corner_radius=14,
            segmented_button_selected_color="#b91c1c",
            segmented_button_selected_hover_color="#991b1b"
        )
        self.tabs.pack(fill="both", expand=True, padx=28, pady=(8, 20))

        self.download_tab = self.tabs.add("Descargar")
        self.queue_tab = self.tabs.add("Cola")
        self.history_tab = self.tabs.add("Historial")
        self.settings_tab = self.tabs.add("Ajustes")

        self.create_download_tab()
        self.create_queue_tab()
        self.create_history_tab()
        self.create_settings_tab()

    def load_settings(self):
        defaults = {
            "download_folder": str(Path.home() / "Downloads"),
            "default_format": "MP4",
            "video_codec": "H.264",
            "mp3_quality": "192",
            "mp4_quality": "1080",
            "retries": 3,
            "ffmpeg_path": "",
            "cookies_enabled": False,
            "cookies_source": "Navegador",
            "cookies_browser": "Chrome",
            "cookies_file": "",
            "auto_app_updates": True,
        }
        try:
            if SETTINGS_FILE.exists():
                saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    defaults.update(saved)
        except Exception:
            pass
        if defaults.get("default_format") not in ("MP3", "MP4"):
            defaults["default_format"] = "MP4"
        if defaults.get("video_codec") not in ("H.264", "VP9", "AV1", "Automático"):
            defaults["video_codec"] = "H.264"
        if str(defaults.get("mp3_quality")) not in ("128", "192", "256", "320"):
            defaults["mp3_quality"] = "192"
        if str(defaults.get("mp4_quality")) not in ("360", "720", "1080", "1440", "2160"):
            defaults["mp4_quality"] = "1080"
        try:
            defaults["retries"] = max(0, min(10, int(defaults.get("retries", 3))))
        except (TypeError, ValueError):
            defaults["retries"] = 3
        if defaults.get("cookies_source") not in ("Navegador", "Archivo cookies.txt"):
            defaults["cookies_source"] = "Navegador"
        if defaults.get("cookies_browser") not in ("Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi", "Chromium"):
            defaults["cookies_browser"] = "Chrome"
        defaults["cookies_enabled"] = bool(defaults.get("cookies_enabled", False))
        defaults["cookies_file"] = str(defaults.get("cookies_file", "") or "")
        folder = Path(str(defaults.get("download_folder", ""))).expanduser()
        if not str(folder):
            folder = Path.home() / "Downloads"
        defaults["download_folder"] = str(folder)
        return defaults

    def save_settings_file(self):
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            temporary = SETTINGS_FILE.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(SETTINGS_FILE)
            return True
        except Exception as exc:
            messagebox.showerror("Ajustes", f"No se pudieron guardar los ajustes:\n{exc}")
            return False

    def create_settings_tab(self):
        tab = self.settings_tab
        scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=14, pady=12)

        ctk.CTkLabel(scroll, text="Configuración predeterminada", font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", pady=(2, 12))
        ctk.CTkLabel(scroll, text="Estas preferencias se aplicarán a los vídeos nuevos. Los trabajos que ya están en la cola conservarán sus opciones.", text_color="#B8C2D1", wraplength=680, justify="left").pack(anchor="w", pady=(0, 14))

        ctk.CTkLabel(scroll, text="Carpeta de descarga predeterminada", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(4, 5))
        folder_row = ctk.CTkFrame(scroll, fg_color="transparent")
        folder_row.pack(fill="x", pady=(0, 14))
        self.settings_folder_var = ctk.StringVar(value=self.settings.get("download_folder", str(Path.home() / "Downloads")))
        ctk.CTkEntry(folder_row, textvariable=self.settings_folder_var, height=36).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(folder_row, text="Examinar", width=100, command=self.choose_settings_folder).pack(side="left", padx=(8, 0))

        grid = ctk.CTkFrame(scroll, fg_color="transparent")
        grid.pack(fill="x", pady=(0, 12))
        grid.grid_columnconfigure((0, 1), weight=1)
        self.settings_format_var = ctk.StringVar(value=self.settings.get("default_format", "MP4"))
        self.settings_codec_var = ctk.StringVar(value=self.settings.get("video_codec", "H.264"))
        self.settings_mp3_var = ctk.StringVar(value=str(self.settings.get("mp3_quality", "192")))
        self.settings_mp4_var = ctk.StringVar(value=str(self.settings.get("mp4_quality", "1080")))
        self.settings_retries_var = ctk.StringVar(value=str(self.settings.get("retries", 3)))

        fields = [
            ("Formato predeterminado", self.settings_format_var, ["MP4", "MP3"]),
            ("Códec de vídeo", self.settings_codec_var, ["H.264", "VP9", "AV1", "Automático"]),
            ("Bitrate MP3 (kbps)", self.settings_mp3_var, ["128", "192", "256", "320"]),
            ("Calidad MP4 máxima", self.settings_mp4_var, ["360", "720", "1080", "1440", "2160"]),
            ("Reintentos por descarga", self.settings_retries_var, [str(i) for i in range(0, 11)]),
        ]
        for index, (label, variable, values) in enumerate(fields):
            row, col = divmod(index, 2)
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=row, column=col, sticky="ew", padx=(0, 12) if col == 0 else (12, 0), pady=7)
            ctk.CTkLabel(cell, text=label, font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(0, 5))
            ctk.CTkOptionMenu(cell, values=values, variable=variable, height=36).pack(fill="x")

        # YouTube authentication / cookies settings. Cookie contents are never
        # copied into settings or logs; only the local file path is persisted.
        ctk.CTkLabel(scroll, text="Acceso a YouTube (cookies)", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        ctk.CTkLabel(scroll, text="Actívalo si YouTube muestra «Sign in to confirm you're not a bot». Puedes usar una sesión ya iniciada en tu navegador o seleccionar tu propio archivo cookies.txt. Las cookies son credenciales privadas: no las compartas.", text_color="#B8C2D1", wraplength=680, justify="left").pack(anchor="w", pady=(0, 8))
        self.settings_cookies_enabled_var = ctk.BooleanVar(value=self.settings.get("cookies_enabled", False))
        ctk.CTkCheckBox(scroll, text="Usar cookies para analizar y descargar vídeos", variable=self.settings_cookies_enabled_var).pack(anchor="w", pady=(0, 8))
        cookies_mode_row = ctk.CTkFrame(scroll, fg_color="transparent")
        cookies_mode_row.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(cookies_mode_row, text="Origen de cookies", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 12))
        self.settings_cookies_source_var = ctk.StringVar(value=self.settings.get("cookies_source", "Navegador"))
        ctk.CTkOptionMenu(cookies_mode_row, values=["Navegador", "Archivo cookies.txt"], variable=self.settings_cookies_source_var, width=190).pack(side="left")
        browser_row = ctk.CTkFrame(scroll, fg_color="transparent")
        browser_row.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(browser_row, text="Navegador", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 12))
        self.settings_cookies_browser_var = ctk.StringVar(value=self.settings.get("cookies_browser", "Chrome"))
        ctk.CTkOptionMenu(browser_row, values=["Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi", "Chromium"], variable=self.settings_cookies_browser_var, width=190).pack(side="left")
        cookie_file_row = ctk.CTkFrame(scroll, fg_color="transparent")
        cookie_file_row.pack(fill="x", pady=(0, 4))
        self.settings_cookies_file_var = ctk.StringVar(value=self.settings.get("cookies_file", ""))
        ctk.CTkEntry(cookie_file_row, textvariable=self.settings_cookies_file_var, height=36, placeholder_text="Ruta local de cookies.txt").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(cookie_file_row, text="Examinar", width=100, command=self.choose_cookies_file).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(scroll, text="Consejo: si aparece «Could not copy Chrome cookie database», cierra Chrome por completo (también desde el área de notificación) y vuelve a intentarlo. Si persiste, prueba Edge/Firefox/Brave o selecciona un cookies.txt exportado localmente. No compartas ese archivo: contiene credenciales de sesión.", text_color="#AAB4C3", wraplength=680, justify="left").pack(anchor="w", pady=(0, 14))

        ctk.CTkButton(scroll, text="Guardar configuración", height=42, fg_color="#b91c1c", hover_color="#991b1b", command=self.apply_settings).pack(fill="x", pady=(8, 18))

        ctk.CTkLabel(scroll, text="Archivos temporales y caché", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(2, 8))
        ctk.CTkLabel(scroll, text=f"Temporales: {TEMP_DIR}\nCaché: {CACHE_DIR}", text_color="#B8C2D1", justify="left", wraplength=680).pack(anchor="w", pady=(0, 8))
        maintenance = ctk.CTkFrame(scroll, fg_color="transparent")
        maintenance.pack(fill="x", pady=(0, 16))
        ctk.CTkButton(maintenance, text="Abrir carpeta temporal", command=lambda: self.open_local_folder(TEMP_DIR)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(maintenance, text="Abrir caché", command=lambda: self.open_local_folder(CACHE_DIR)).pack(side="left", padx=8)
        ctk.CTkButton(maintenance, text="Vaciar caché", fg_color="#7f1d1d", hover_color="#991b1b", command=self.clear_cache).pack(side="right")

        ctk.CTkLabel(scroll, text="FFmpeg", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        ctk.CTkLabel(scroll, text="FFmpeg es necesario para combinar vídeo y audio y convertir archivos MP3. Puedes indicar una ubicación personalizada o dejar que la aplicación lo detecte automáticamente.", text_color="#B8C2D1", wraplength=680, justify="left").pack(anchor="w", pady=(0, 8))
        ffmpeg_row = ctk.CTkFrame(scroll, fg_color="transparent")
        ffmpeg_row.pack(fill="x", pady=(0, 5))
        self.settings_ffmpeg_var = ctk.StringVar(value=self.settings.get("ffmpeg_path", ""))
        ctk.CTkEntry(ffmpeg_row, textvariable=self.settings_ffmpeg_var, height=36, placeholder_text="Automático (PATH o carpeta de la aplicación)").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(ffmpeg_row, text="Examinar", width=100, command=self.choose_ffmpeg_path).pack(side="left", padx=(8, 0))
        self.ffmpeg_status_label = ctk.CTkLabel(scroll, text=self.get_ffmpeg_status_text(), text_color="#B8C2D1", justify="left", wraplength=680)
        self.ffmpeg_status_label.pack(anchor="w", pady=(2, 8))
        ctk.CTkButton(scroll, text="Comprobar FFmpeg", command=self.check_ffmpeg).pack(anchor="w", pady=(0, 16))

        ctk.CTkLabel(scroll, text="Diagnóstico", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        ctk.CTkLabel(scroll, text="Genera un informe técnico con las versiones y rutas relevantes para facilitar la resolución de problemas. No incluye las URL de tus descargas.", text_color="#B8C2D1", wraplength=680, justify="left").pack(anchor="w", pady=(0, 8))
        ctk.CTkButton(scroll, text="Exportar informe de diagnóstico", command=self.export_diagnostics).pack(anchor="w", pady=(0, 16))

        ctk.CTkLabel(scroll, text="Registros y diagnóstico", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        ctk.CTkLabel(
            scroll,
            text="Los registros ayudan a investigar errores. Se guardan localmente y se rotan automáticamente para limitar su tamaño. No se registran las URL completas de los vídeos.",
            text_color="#B8C2D1", wraplength=680, justify="left"
        ).pack(anchor="w", pady=(0, 8))
        log_actions = ctk.CTkFrame(scroll, fg_color="transparent")
        log_actions.pack(fill="x", pady=(0, 16))
        ctk.CTkButton(log_actions, text="Abrir carpeta de registros", command=self.open_logs_folder).pack(side="left")
        ctk.CTkButton(log_actions, text="Abrir registro actual", command=self.open_current_log).pack(side="left", padx=8)

        ctk.CTkLabel(scroll, text="Actualizaciones de YT Downloader", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        self.auto_app_updates_var = ctk.BooleanVar(value=bool(self.settings.get("auto_app_updates", True)))
        ctk.CTkCheckBox(
            scroll, text="Comprobar actualizaciones automáticamente al iniciar",
            variable=self.auto_app_updates_var, command=self.save_app_update_preference
        ).pack(anchor="w", pady=(0, 8))
        self.app_update_status_label = ctk.CTkLabel(
            scroll, text=f"Versión instalada: {APP_VERSION} · Canal estable",
            text_color="#B8C2D1", wraplength=680, justify="left"
        )
        self.app_update_status_label.pack(anchor="w", pady=(0, 8))
        self.check_app_update_button = ctk.CTkButton(
            scroll, text="Buscar actualizaciones", command=self.check_app_update_manual
        )
        self.check_app_update_button.pack(anchor="w", pady=(0, 16))

        ctk.CTkLabel(scroll, text="Actualización de yt-dlp", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(4, 8))
        self.ytdlp_version_label = ctk.CTkLabel(scroll, text=f"Versión instalada: {yt_dlp.version.__version__}", text_color="#B8C2D1")
        self.ytdlp_version_label.pack(anchor="w", pady=(0, 8))
        update_row = ctk.CTkFrame(scroll, fg_color="transparent")
        update_row.pack(fill="x", pady=(0, 14))
        self.check_ytdlp_button = ctk.CTkButton(update_row, text="Comprobar actualizaciones", command=self.check_ytdlp_update)
        self.check_ytdlp_button.pack(side="left")
        self.update_ytdlp_button = ctk.CTkButton(update_row, text="Actualizar yt-dlp", fg_color="#1d4ed8", hover_color="#1e40af", command=self.update_ytdlp, state="disabled")
        self.update_ytdlp_button.pack(side="left", padx=8)
        ctk.CTkLabel(scroll, text="Nota: en esta versión, la actualización de yt-dlp se realiza mediante Python/pip. Cuando empaquetemos la aplicación como .exe, adaptaremos este mecanismo al actualizador integrado.", text_color="#AAB4C3", wraplength=680, justify="left").pack(anchor="w", pady=(0, 12))

    def log_info(self, message, *args):
        LOGGER.info(message, *args)

    def log_warning(self, message, *args):
        LOGGER.warning(message, *args)

    def log_error(self, message, exc=None):
        if exc is not None:
            LOGGER.error("%s: %s", message, exc, exc_info=(type(exc), exc, exc.__traceback__))
        else:
            LOGGER.error("%s", message)

    def open_logs_folder(self):
        self.open_local_folder(str(LOG_DIR))

    def open_current_log(self):
        try:
            if not LOG_FILE.exists():
                LOGGER.info("Registro abierto por primera vez.")
            if sys.platform.startswith("win"):
                os.startfile(str(LOG_FILE))
            else:
                self.open_local_folder(str(LOG_DIR))
        except Exception as exc:
            self.log_error("No se pudo abrir el registro", exc)
            messagebox.showerror("Registros", f"No se pudo abrir el archivo de registro:\n{exc}")

    def report_callback_exception(self, exc, val, tb):
        LOGGER.critical(
            "Error en un callback de la interfaz",
            exc_info=(exc, val, tb)
        )
        messagebox.showerror(
            "Error inesperado",
            "Se ha producido un error en la interfaz. El detalle se ha guardado en la carpeta de registros."
        )

    def resolve_ffmpeg(self):
        """Find FFmpeg using the saved path, packaged resources, app folder, or PATH."""
        configured = str(self.settings.get("ffmpeg_path", "") or "").strip()
        candidates = []
        if configured:
            configured_path = Path(configured).expanduser()
            candidates.append(configured_path / "ffmpeg.exe" if configured_path.is_dir() else configured_path)
        if getattr(sys, "frozen", False):
            bundle_dir = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
            candidates.extend([
                bundle_dir / "ffmpeg.exe",
                bundle_dir / "bin" / "ffmpeg.exe",
                bundle_dir / "vendor" / "ffmpeg" / "bin" / "ffmpeg.exe",
                Path(sys.executable).parent / "ffmpeg.exe",
                Path(sys.executable).parent / "bin" / "ffmpeg.exe",
                Path(sys.executable).parent / "vendor" / "ffmpeg" / "bin" / "ffmpeg.exe",
            ])
        candidates.append(Path(shutil.which("ffmpeg") or ""))
        for candidate in candidates:
            try:
                if candidate and candidate.is_file() and candidate.name.lower().startswith("ffmpeg"):
                    return str(candidate)
            except OSError:
                continue
        return None

    def resolve_ffprobe(self):
        ffmpeg = self.resolve_ffmpeg()
        if not ffmpeg:
            return None
        candidate = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        return str(candidate) if candidate.is_file() else shutil.which("ffprobe")

    def choose_ffmpeg_path(self):
        selected = filedialog.askopenfilename(
            title="Seleccionar ffmpeg.exe",
            filetypes=[("FFmpeg", "ffmpeg.exe"), ("Ejecutables", "*.exe"), ("Todos los archivos", "*.*")]
        )
        if selected:
            self.settings_ffmpeg_var.set(selected)

    def get_ffmpeg_status_text(self):
        path = self.resolve_ffmpeg()
        return f"FFmpeg detectado: {path}" if path else "FFmpeg no detectado. Selecciona ffmpeg.exe o instala FFmpeg."

    def check_ffmpeg(self):
        path = self.resolve_ffmpeg()
        if not path:
            self.ffmpeg_status_label.configure(text=self.get_ffmpeg_status_text(), text_color="#f87171")
            messagebox.showerror("FFmpeg", "No se ha encontrado ffmpeg.exe. Selecciona el ejecutable en Ajustes o instala FFmpeg.")
            return
        try:
            result = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=10)
            if result.returncode != 0:
                raise RuntimeError((result.stderr or result.stdout or "FFmpeg devolvió un error.")[:1000])
            first_line = (result.stdout or "").splitlines()[0]
            self.ffmpeg_status_label.configure(text=f"{first_line}\nRuta: {path}", text_color="#22c55e")
            messagebox.showinfo("FFmpeg correcto", f"{first_line}\n\nFFmpeg está disponible.")
        except Exception as exc:
            self.ffmpeg_status_label.configure(text=f"Error al ejecutar FFmpeg: {exc}", text_color="#f87171")
            messagebox.showerror("FFmpeg", str(exc))

    def export_diagnostics(self):
        from tkinter import filedialog
        target = filedialog.asksaveasfilename(
            title="Guardar informe de diagnóstico",
            defaultextension=".txt",
            initialfile="yt_downloader_diagnostics.txt",
            filetypes=[("Informe de texto", "*.txt")]
        )
        if not target:
            return
        ffmpeg = self.resolve_ffmpeg()
        ffmpeg_version = "No detectado"
        if ffmpeg:
            try:
                result = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=10)
                ffmpeg_version = (result.stdout or result.stderr or "Sin información").splitlines()[0]
            except Exception as exc:
                ffmpeg_version = f"Error: {exc}"
        pending = sum(1 for job in self.pending_jobs if job.get("status") == "Pendiente")
        failed = sum(1 for job in self.pending_jobs if job.get("status") == "Error")
        completed = sum(1 for job in self.pending_jobs if job.get("status") == "Completado")
        report = [
            f"{APP_NAME} {APP_VERSION}",
            f"Fecha: {datetime.now().astimezone().isoformat(timespec='seconds')}",
            f"Sistema: {platform.platform()}",
            f"Python: {sys.version.split()[0]}",
            f"Arquitectura: {platform.architecture()[0]}",
            f"Ejecutable empaquetado: {'Sí' if getattr(sys, 'frozen', False) else 'No'}",
            f"yt-dlp: {yt_dlp.version.__version__}",
            f"FFmpeg: {ffmpeg_version}",
            f"Ruta FFmpeg: {ffmpeg or 'No detectado'}",
            f"Directorio de aplicación: {APP_DIR}",
            f"Directorio temporal: {TEMP_DIR}",
            f"Directorio de caché: {CACHE_DIR}",
            f"Trabajos en cola: {len(self.pending_jobs)}",
            f"Pendientes: {pending}",
            f"Fallidos: {failed}",
            f"Completados: {completed}",
        ]
        try:
            Path(target).write_text("\n".join(report) + "\n", encoding="utf-8")
            messagebox.showinfo("Diagnóstico exportado", f"Informe guardado en:\n{target}")
        except Exception as exc:
            messagebox.showerror("Diagnóstico", f"No se pudo guardar el informe:\n{exc}")

    def choose_cookies_file(self):
        selected = filedialog.askopenfilename(
            title="Seleccionar archivo cookies.txt",
            filetypes=[("Archivo de cookies", "cookies.txt"), ("Archivos de texto", "*.txt"), ("Todos los archivos", "*.*")],
        )
        if selected:
            self.settings_cookies_file_var.set(selected)
            self.settings_cookies_source_var.set("Archivo cookies.txt")

    def choose_settings_folder(self):
        folder = filedialog.askdirectory(initialdir=self.settings_folder_var.get() or str(Path.home()))
        if folder:
            self.settings_folder_var.set(folder)

    def apply_settings(self):
        folder = Path(self.settings_folder_var.get()).expanduser()
        if not folder.exists():
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                messagebox.showerror("Carpeta no válida", f"No se pudo crear la carpeta seleccionada:\n{exc}")
                return
        if not folder.is_dir():
            messagebox.showerror("Carpeta no válida", "La ruta de destino no es una carpeta.")
            return
        cookies_enabled = bool(self.settings_cookies_enabled_var.get())
        cookies_source = self.settings_cookies_source_var.get()
        cookies_file = self.settings_cookies_file_var.get().strip()
        if cookies_enabled and cookies_source == "Archivo cookies.txt":
            if not cookies_file or not Path(cookies_file).is_file():
                messagebox.showerror("Cookies", "Selecciona un archivo cookies.txt válido. El archivo debe permanecer en tu equipo.")
                return
        self.settings = {
            "download_folder": str(folder),
            "default_format": self.settings_format_var.get(),
            "video_codec": self.settings_codec_var.get(),
            "mp3_quality": self.settings_mp3_var.get(),
            "mp4_quality": self.settings_mp4_var.get(),
            "retries": int(self.settings_retries_var.get()),
            "ffmpeg_path": self.settings_ffmpeg_var.get().strip(),
            "cookies_enabled": cookies_enabled,
            "cookies_source": cookies_source,
            "cookies_browser": self.settings_cookies_browser_var.get(),
            "cookies_file": cookies_file,
            "auto_app_updates": bool(self.auto_app_updates_var.get()),
        }
        if not self.save_settings_file():
            return
        self.destination.set(str(folder))
        self.output_format.set(self.settings["default_format"])
        self.video_codec.set(self.settings["video_codec"])
        self.mp3_quality.set(self.settings["mp3_quality"])
        self.mp4_quality.set(self.settings["mp4_quality"])
        self.on_format_change()
        self.on_codec_change()
        self.update_size_estimate()
        self.ffmpeg_status_label.configure(text=self.get_ffmpeg_status_text())
        messagebox.showinfo("Configuración guardada", "Las preferencias se han guardado y se aplicarán a las nuevas descargas.")

    @staticmethod
    def open_local_folder(path):
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            messagebox.showerror("No se pudo abrir la carpeta", str(exc))

    def clear_cache(self):
        if not messagebox.askyesno("Vaciar caché", "Se eliminarán los archivos de caché de yt-dlp. La cola, el historial y los archivos descargados no se modificarán. ¿Continuar?"):
            return
        try:
            for item in CACHE_DIR.iterdir():
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            messagebox.showinfo("Caché", "La caché se ha vaciado correctamente.")
        except Exception as exc:
            messagebox.showerror("Caché", f"No se pudo vaciar la caché:\n{exc}")

    def save_app_update_preference(self):
        self.settings["auto_app_updates"] = bool(self.auto_app_updates_var.get())
        self.save_settings_file()

    def check_app_update_automatic(self):
        if bool(self.settings.get("auto_app_updates", True)):
            self.check_app_update(manual=False)

    def check_app_update_manual(self):
        self.check_app_update(manual=True)

    def check_app_update(self, manual=False):
        if getattr(self, "app_update_check_running", False):
            if manual:
                messagebox.showinfo("Actualizaciones", "Ya hay una comprobación en curso.")
            return
        self.app_update_check_running = True
        if manual:
            self.check_app_update_button.configure(state="disabled", text="Comprobando...")
        threading.Thread(
            target=self._check_app_update_worker, args=(manual,), daemon=True,
            name="AppUpdateCheck"
        ).start()

    def _check_app_update_worker(self, manual):
        """Check GitHub and authenticate the signed release manifest."""
        try:
            from updater.release_updater import fetch_verified_latest_release
            release = fetch_verified_latest_release(
                current_version=APP_VERSION,
                timeout=15,
            )
            self.events.put(("app_update_check", release, None, manual))
        except Exception as exc:
            LOGGER.warning("No se pudo verificar actualización de YT Downloader: %s", exc)
            self.events.put(("app_update_check", None, str(exc), manual))

    def _download_app_update(self, release):
        if getattr(self, "app_update_download_running", False):
            return
        self.app_update_download_running = True
        if hasattr(self, "app_update_status_label"):
            self.app_update_status_label.configure(text="Descargando actualización verificada...", text_color="#60a5fa")
        threading.Thread(
            target=self._download_app_update_worker,
            args=(release,),
            daemon=True,
            name="AppUpdateDownload",
        ).start()

    def _download_app_update_worker(self, release):
        try:
            from updater.release_updater import download_verified_installer
            installer_path = download_verified_installer(
                release["installer"],
                APP_DIR / "updates",
                timeout=60,
            )
            self.events.put(("app_update_ready", str(installer_path), release, None))
        except Exception as exc:
            LOGGER.warning("No se pudo descargar/verificar la actualización: %s", exc)
            self.events.put(("app_update_ready", None, release, str(exc)))

    def check_ytdlp_update(self):
        if getattr(self, "ytdlp_check_running", False):
            return
        self.ytdlp_check_running = True
        self.check_ytdlp_button.configure(state="disabled", text="Comprobando...")
        threading.Thread(target=self._check_ytdlp_update_worker, daemon=True).start()

    def _check_ytdlp_update_worker(self):
        try:
            request = urllib.request.Request("https://pypi.org/pypi/yt-dlp/json", headers={"User-Agent": "YTDownloader/4.2"})
            with urllib.request.urlopen(request, timeout=15) as response:
                latest = json.loads(response.read().decode("utf-8"))["info"]["version"]
            current = yt_dlp.version.__version__
            self.events.put(("ytdlp_update_check", current, latest, None))
        except Exception as exc:
            LOGGER.error("No se pudo comprobar actualización de yt-dlp: %s", exc)
            self.events.put(("ytdlp_update_check", yt_dlp.version.__version__, None, str(exc)))

    def update_ytdlp(self):
        if getattr(self, "ytdlp_update_running", False):
            return
        if getattr(sys, "frozen", False):
            messagebox.showinfo("Actualización", "En la versión .exe, yt-dlp se actualizará mediante el actualizador integrado. Esta opción estará disponible tras completar el empaquetado.")
            return
        if not messagebox.askyesno("Actualizar yt-dlp", "Se instalará la versión más reciente de yt-dlp mediante pip. ¿Continuar?"):
            return
        self.ytdlp_update_running = True
        self.update_ytdlp_button.configure(state="disabled", text="Actualizando...")
        threading.Thread(target=self._update_ytdlp_worker, daemon=True).start()

    def _update_ytdlp_worker(self):
        try:
            result = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"], capture_output=True, text=True, timeout=300)
            if result.returncode != 0:
                raise RuntimeError((result.stderr or result.stdout or "pip terminó con error")[-2500:])
            LOGGER.info("yt-dlp actualizado mediante pip")
            self.events.put(("ytdlp_update_done", True, (result.stdout or "Actualización completada.")[-1200:]))
        except Exception as exc:
            LOGGER.error("Error actualizando yt-dlp: %s", exc)
            self.events.put(("ytdlp_update_done", False, str(exc)))

    def create_download_tab(self):
        tab = self.download_tab
        # Keep the entire download form reachable on short screens and when
        # the user resizes the window. The tab itself remains fixed; its
        # content scrolls vertically instead of clipping the lower controls.
        content = ctk.CTkScrollableFrame(
            tab, fg_color="transparent", corner_radius=0
        )
        content.pack(fill="both", expand=True, padx=0, pady=0)

        ctk.CTkLabel(
            content, text="ENLACE DE YOUTUBE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#d1d5db"
        ).pack(anchor="w", padx=18, pady=(18, 7))

        url_row = ctk.CTkFrame(content, fg_color="transparent")
        url_row.pack(fill="x", padx=18)

        self.url_entry = ctk.CTkEntry(
            url_row, height=42,
            placeholder_text="Pega aquí la URL del vídeo..."
        )
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.url_entry.bind("<<Paste>>", self.on_url_pasted)
        self.url_entry.bind("<Shift-Insert>", self.on_url_pasted)
        self.url_entry.bind("<KeyRelease>", self.on_url_typed)
        self.url_entry.bind("<KeyPress>", self.limit_url_input)

        # Video preview
        preview = ctk.CTkFrame(content, corner_radius=12, fg_color="#1b1e25")
        preview.pack(fill="x", padx=18, pady=(18, 14))

        self.thumbnail_label = ctk.CTkLabel(
            preview, text="Miniatura del vídeo",
            width=220, height=124,
            fg_color="#272b34", corner_radius=8,
            text_color="#B8C2D1"
        )
        self.thumbnail_label.pack(side="left", padx=14, pady=14)

        info_frame = ctk.CTkFrame(preview, fg_color="transparent")
        info_frame.pack(side="left", fill="both", expand=True, padx=(0, 14), pady=14)

        self.title_label = ctk.CTkLabel(
            info_frame, text="Analiza un vídeo para ver sus detalles",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w", justify="left", wraplength=480
        )
        self.title_label.pack(anchor="w", fill="x", pady=(4, 8))

        self.duration_label = ctk.CTkLabel(
            info_frame, text="Duración: —",
            text_color="#B8C2D1", anchor="w"
        )
        self.duration_label.pack(anchor="w")

        self.uploader_label = ctk.CTkLabel(
            info_frame, text="Canal: —",
            text_color="#B8C2D1", anchor="w"
        )
        self.uploader_label.pack(anchor="w", pady=(4, 0))

        self.resolutions_label = ctk.CTkLabel(
            info_frame, text="Resoluciones disponibles: —",
            text_color="#B8C2D1", anchor="w", justify="left"
        )
        self.resolutions_label.pack(anchor="w", pady=(5, 0))

        self.size_estimate_label = ctk.CTkLabel(
            info_frame, text="Tamaño estimado: —",
            text_color="#B8C2D1", anchor="w", justify="left"
        )
        self.size_estimate_label.pack(anchor="w", pady=(3, 0))

        # Format and quality
        options = ctk.CTkFrame(content, fg_color="transparent")
        options.pack(fill="x", padx=18, pady=(2, 8))
        options.grid_columnconfigure((0, 1), weight=1)

        left = ctk.CTkFrame(options, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        right = ctk.CTkFrame(options, fg_color="transparent")
        right.grid(row=0, column=1, sticky="ew", padx=(10, 0))

        ctk.CTkLabel(
            left, text="FORMATO",
            font=ctk.CTkFont(size=12, weight="bold")
        ).pack(anchor="w", pady=(4, 7))

        self.format_selector = ctk.CTkSegmentedButton(
            left, values=["MP3", "MP4"],
            variable=self.output_format, height=38,
            command=self.on_format_change
        )
        self.format_selector.pack(fill="x")

        self.quality_title = ctk.CTkLabel(
            right, text="CALIDAD MP4",
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.quality_title.pack(anchor="w", pady=(4, 7))

        self.quality_selector = ctk.CTkOptionMenu(
            right, values=["360", "720", "1080", "1440", "2160"],
            variable=self.mp4_quality, height=38,
            command=lambda _value: self.update_size_estimate()
        )
        self.quality_selector.pack(fill="x")

        extra_options = ctk.CTkFrame(content, fg_color="transparent")
        extra_options.pack(fill="x", padx=18, pady=(8, 0))
        extra_options.grid_columnconfigure((0, 1), weight=1)

        codec_frame = ctk.CTkFrame(extra_options, fg_color="transparent")
        codec_frame.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        ctk.CTkLabel(
            codec_frame, text="CÓDEC DE VÍDEO",
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(anchor="w", pady=(2, 5))
        self.codec_selector = ctk.CTkOptionMenu(
            codec_frame,
            values=["H.264", "VP9", "AV1", "Automático"],
            variable=self.video_codec,
            height=34,
            command=self.on_codec_change
        )
        self.codec_selector.pack(fill="x")

        playlist_frame = ctk.CTkFrame(extra_options, fg_color="transparent")
        playlist_frame.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        ctk.CTkLabel(
            playlist_frame, text="OPCIONES",
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(anchor="w", pady=(2, 5))
        self.playlist_checkbox = ctk.CTkCheckBox(
            playlist_frame,
            text="Descargar lista completa",
            variable=self.playlist_mode,
            onvalue=True, offvalue=False
        )
        self.playlist_checkbox.pack(anchor="w", pady=5)

        # Destination
        ctk.CTkLabel(
            content, text="CARPETA DE DESTINO",
            font=ctk.CTkFont(size=12, weight="bold")
        ).pack(anchor="w", padx=18, pady=(12, 7))

        destination_row = ctk.CTkFrame(content, fg_color="transparent")
        destination_row.pack(fill="x", padx=18)

        self.destination_entry = ctk.CTkEntry(
            destination_row, textvariable=self.destination, height=38
        )
        self.destination_entry.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            destination_row, text="Examinar", width=105, height=38,
            command=self.select_folder
        ).pack(side="right", padx=(8, 0))

        # Download action
        action_row = ctk.CTkFrame(content, fg_color="transparent")
        action_row.pack(fill="x", padx=18, pady=(18, 14))
        action_row.grid_columnconfigure((0, 1), weight=1)

        self.download_button = ctk.CTkButton(
            action_row, text="⬇  DESCARGAR AHORA", height=46,
            fg_color="#b91c1c", hover_color="#991b1b",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.start_download
        )
        self.download_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))

        self.add_queue_button = ctk.CTkButton(
            action_row, text="+ AÑADIR A COLA", height=46,
            fg_color="#374151", hover_color="#4b5563",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.add_current_to_queue
        )
        self.add_queue_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))

        self.progress = ctk.CTkProgressBar(
            content, height=12, progress_color="#dc2626"
        )
        self.progress.pack(fill="x", padx=18)
        self.progress.set(0)

        status_row = ctk.CTkFrame(content, fg_color="transparent")
        status_row.pack(fill="x", padx=18, pady=(6, 0))

        self.status_label = ctk.CTkLabel(
            status_row, text="Esperando...",
            text_color="#B8C2D1", anchor="w"
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.percent_label = ctk.CTkLabel(
            status_row, text="0%",
            font=ctk.CTkFont(weight="bold")
        )
        self.percent_label.pack(side="right")

        self.details_label = ctk.CTkLabel(
            content, text="Velocidad: —    Tiempo restante: —",
            text_color="#B8C2D1", font=ctk.CTkFont(size=11)
        )
        self.details_label.pack(anchor="w", padx=18, pady=(7, 12))

        ctk.CTkLabel(
            content,
            text="Utiliza esta herramienta únicamente con contenido que tengas derecho a descargar.",
            text_color="#AAB4C3", font=ctk.CTkFont(size=10),
            wraplength=700
        ).pack(anchor="w", padx=18, pady=(0, 8))

    def create_queue_tab(self):
        tab = self.queue_tab

        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(16, 8))
        ctk.CTkLabel(
            top, text="Cola de descargas",
            font=ctk.CTkFont(size=19, weight="bold")
        ).pack(side="left")
        self.queue_count_label = ctk.CTkLabel(
            top, text="0 elementos", text_color="#B8C2D1"
        )
        self.queue_count_label.pack(side="right")

        self.queue_scroll = ctk.CTkScrollableFrame(tab, corner_radius=10)
        self.queue_scroll.pack(fill="both", expand=True, padx=16, pady=8)

        actions = ctk.CTkFrame(tab, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(8, 16))
        self.start_queue_button = ctk.CTkButton(
            actions, text="▶  INICIAR COLA", height=40,
            fg_color="#b91c1c", hover_color="#991b1b",
            command=self.start_queue
        )
        self.start_queue_button.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.pause_queue_button = ctk.CTkButton(
            actions, text="Ⅱ Pausar", height=40, width=95,
            fg_color="#92400e", hover_color="#78350f",
            command=self.toggle_queue_pause, state="disabled"
        )
        self.pause_queue_button.pack(side="left", padx=4)
        self.cancel_queue_button = ctk.CTkButton(
            actions, text="✕ Cancelar", height=40, width=100,
            fg_color="#7f1d1d", hover_color="#991b1b",
            command=self.cancel_queue, state="disabled"
        )
        self.cancel_queue_button.pack(side="left", padx=4)
        self.retry_queue_button = ctk.CTkButton(
            actions, text="↻ Reintentar errores", height=40, width=145,
            fg_color="#1d4ed8", hover_color="#1e40af",
            command=self.retry_failed_jobs
        )
        self.retry_queue_button.pack(side="left", padx=4)
        self.clear_queue_button = ctk.CTkButton(
            actions, text="Vaciar", height=40, width=75,
            fg_color="#374151", hover_color="#4b5563",
            command=self.clear_queue
        )
        self.clear_queue_button.pack(side="right", padx=(5, 0))
        self.refresh_queue()

    def add_current_to_queue(self):
        url = self.url_entry.get().strip()
        folder = self.destination.get().strip()

        if not url:
            messagebox.showwarning("Falta la URL", "Introduce un enlace primero.")
            return
        if not self.validate_url_length(url):
            return
        if not folder:
            messagebox.showwarning("Carpeta incorrecta", "Selecciona una carpeta.")
            return

        fmt = self.output_format.get()
        quality = self.mp3_quality.get() if fmt == "MP3" else self.mp4_quality.get()
        if fmt == "MP4" and self.available_video_heights:
            if int(quality) not in self.available_video_heights:
                messagebox.showwarning(
                    "Calidad no disponible",
                    "La resolución seleccionada no está disponible para este vídeo."
                )
                return
        info = self.video_info or {}
        thumbnail_path = self.video_thumbnail_path
        if thumbnail_path and Path(thumbnail_path).exists():
            # Give each queued job its own thumbnail: the preview cache is reused
            # whenever another URL is analyzed.
            try:
                digest = hashlib.sha1(
                    f"{url}-{len(self.pending_jobs)}".encode("utf-8")
                ).hexdigest()[:12]
                saved_thumbnail = CACHE_DIR / f"queue_{digest}.jpg"
                shutil.copy2(thumbnail_path, saved_thumbnail)
                thumbnail_path = str(saved_thumbnail)
            except Exception:
                pass

        self.pending_jobs.append({
            "url": url,
            "folder": folder,
            "format": fmt,
            "quality": quality,
            "codec": self.video_codec.get(),
            "playlist": bool(self.playlist_mode.get()),
            "title": info.get("title") or url,
            "duration": self.format_duration(info.get("duration")),
            "channel": info.get("uploader") or info.get("channel") or "Canal desconocido",
            "thumbnail_path": thumbnail_path,
            "available_heights": self.available_video_heights[:],
            "all_available_heights": self.get_available_heights(info),
            "codec_heights": dict(self.available_codec_heights),
            "status": "Pendiente",
        })

        # Update the queue view and its visible tab counter without navigating away.
        self.refresh_queue()

        # Clear the input and analyzed-video preview so another URL can be added.
        self.url_entry.delete(0, "end")
        self.video_info = None
        self.available_video_heights = []
        self.available_codec_heights = {}
        self.preview_image = None
        self.video_thumbnail_path = None
        self.title_label.configure(text="Título del vídeo")
        self.duration_label.configure(text="Duración: --:--")
        self.resolutions_label.configure(text="Resoluciones disponibles: —")
        self.size_estimate_label.configure(text="Tamaño estimado: —")
        self.uploader_label.configure(text="Canal: --")
        self.thumbnail_label.configure(
            image=None, text="Miniatura del vídeo"
        )

        self.status_label.configure(
            text=f"✓ Añadido a la cola ({len(self.pending_jobs)} pendientes).",
            text_color="#22c55e"
        )
        self.details_label.configure(
            text="Pega otro enlace para seguir añadiendo vídeos."
        )
        self.url_entry.focus_set()

    def refresh_queue(self):
        self.save_queue()
        if not hasattr(self, "queue_scroll"):
            return

        for widget in self.queue_scroll.winfo_children():
            widget.destroy()
        self.queue_thumbnail_images = []

        queue_size = len(self.pending_jobs)
        self.queue_count_label.configure(
            text=f"{queue_size} elementos"
        )

        new_tab_name = f"Cola ({queue_size})"
        if new_tab_name != self.queue_tab_name:
            self.tabs.rename(self.queue_tab_name, new_tab_name)
            self.queue_tab_name = new_tab_name

        if not self.pending_jobs:
            ctk.CTkLabel(
                self.queue_scroll,
                text="La cola está vacía. Añade enlaces desde la pestaña Descargar.",
                text_color="#B8C2D1"
            ).pack(pady=30)
            return

        status_colors = {
            "Pendiente": "#B8C2D1",
            "Descargando": "#60a5fa",
            "Pausado": "#f59e0b",
            "Completado": "#22c55e",
            "Error": "#ef4444",
        }

        for index, job in enumerate(self.pending_jobs):
            row = ctk.CTkFrame(
                self.queue_scroll, corner_radius=10,
                fg_color="#1b1e25", border_width=1,
                border_color="#2b303b"
            )
            row.pack(fill="x", pady=5, padx=3)

            thumb_label = ctk.CTkLabel(
                row, text="YT", width=132, height=74,
                fg_color="#272b34", corner_radius=7,
                text_color="#B8C2D1"
            )
            thumb_label.pack(side="left", padx=10, pady=10)

            thumb_path = job.get("thumbnail_path")
            if thumb_path and Image:
                try:
                    image = PILImage.open(thumb_path).convert("RGB")
                    image.thumbnail((132, 74))
                    thumb = ctk.CTkImage(
                        light_image=image, dark_image=image,
                        size=image.size
                    )
                    self.queue_thumbnail_images.append(thumb)
                    thumb_label.configure(image=thumb, text="")
                except Exception:
                    pass

            details = ctk.CTkFrame(row, fg_color="transparent")
            details.pack(side="left", fill="both", expand=True, padx=(2, 8), pady=9)

            title = job.get("title") or job["url"]
            ctk.CTkLabel(
                details, text=f"{index + 1}. {title}",
                anchor="w", justify="left", wraplength=480,
                font=ctk.CTkFont(size=13, weight="bold")
            ).pack(anchor="w", fill="x")

            metadata = (
                f"{job.get('channel', 'Canal desconocido')}  ·  "
                f"{job.get('duration', 'Duración desconocida')}  ·  "
                f"{job['format']} · {job['quality']}"
            )
            if job["format"] == "MP4":
                metadata += f" · {job['codec']}"
            if job["playlist"]:
                metadata += " · Lista completa"

            ctk.CTkLabel(
                details, text=metadata, text_color="#B8C2D1",
                font=ctk.CTkFont(size=10), anchor="w",
                justify="left", wraplength=480
            ).pack(anchor="w", pady=(3, 2))

            status = job.get("status", "Pendiente")
            ctk.CTkLabel(
                details, text=f"● {status}",
                text_color=status_colors.get(status, "#B8C2D1"),
                font=ctk.CTkFont(size=11, weight="bold"),
                anchor="w"
            ).pack(anchor="w")

            if not self.queue_running:
                controls = ctk.CTkFrame(row, fg_color="transparent")
                controls.pack(side="right", padx=8, pady=8)

                ctk.CTkButton(
                    controls, text="↑", width=32, height=30,
                    fg_color="#374151", hover_color="#4b5563",
                    command=lambda i=index: self.move_queue_item(i, -1)
                ).pack(pady=(0, 3))
                ctk.CTkButton(
                    controls, text="↓", width=32, height=30,
                    fg_color="#374151", hover_color="#4b5563",
                    command=lambda i=index: self.move_queue_item(i, 1)
                ).pack(pady=3)
                ctk.CTkButton(
                    controls, text="Editar", width=68, height=28,
                    fg_color="#1d4ed8", hover_color="#1e40af",
                    command=lambda i=index: self.edit_queue_item(i)
                ).pack(pady=3)
                ctk.CTkButton(
                    controls, text="Quitar", width=68, height=28,
                    fg_color="#4b5563", hover_color="#6b7280",
                    command=lambda i=index: self.remove_queue_item(i)
                ).pack(pady=(3, 0))

    def move_queue_item(self, index, direction):
        if self.queue_running:
            return
        target = index + direction
        if 0 <= index < len(self.pending_jobs) and 0 <= target < len(self.pending_jobs):
            self.pending_jobs[index], self.pending_jobs[target] = (
                self.pending_jobs[target], self.pending_jobs[index]
            )
            self.refresh_queue()

    def edit_queue_item(self, index):
        if self.queue_running or not (0 <= index < len(self.pending_jobs)):
            return

        job = self.pending_jobs[index]
        dialog = ctk.CTkToplevel(self)
        dialog.title("Editar descarga")
        dialog.geometry("440x500")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        ctk.CTkLabel(
            dialog, text="Editar opciones de descarga",
            font=ctk.CTkFont(size=19, weight="bold")
        ).pack(anchor="w", padx=22, pady=(20, 6))

        ctk.CTkLabel(
            dialog, text=job.get("title") or job["url"],
            wraplength=390, justify="left", text_color="#B8C2D1"
        ).pack(anchor="w", padx=22, pady=(0, 16))

        fmt_var = ctk.StringVar(value=job.get("format", "MP4"))
        job_codec_heights = job.get("codec_heights") or {}
        job_heights = sorted({
            int(height) for height in job.get("available_heights", [])
            if str(height).isdigit()
        })
        job_all_heights = sorted({
            int(height) for height in job.get("all_available_heights", job_heights)
            if str(height).isdigit()
        })
        job_quality_options = (
            [str(height) for height in job_heights]
            if job_heights else ["360", "720", "1080"]
        )
        quality_var = ctk.StringVar(value=job.get("quality", "1080"))
        if fmt_var.get() == "MP4" and quality_var.get() not in job_quality_options:
            quality_var.set(job_quality_options[-1])
        codec_var = ctk.StringVar(value=job.get("codec", "H.264"))
        playlist_var = ctk.BooleanVar(value=bool(job.get("playlist", False)))
        folder_var = ctk.StringVar(value=job.get("folder", str(Path.home() / "Downloads")))

        def field_label(text):
            ctk.CTkLabel(
                dialog, text=text, font=ctk.CTkFont(size=12, weight="bold")
            ).pack(anchor="w", padx=22, pady=(8, 4))

        field_label("FORMATO")
        format_menu = ctk.CTkOptionMenu(
            dialog, values=["MP3", "MP4"], variable=fmt_var,
            command=lambda value: (
                quality_menu.configure(
                    values=["128", "192", "256", "320"] if value == "MP3"
                    else job_quality_options
                ),
                quality_var.set(
                    "192" if value == "MP3"
                    else (job_quality_options[-1] if job_quality_options else "1080")
                )
            )
        )
        format_menu.pack(fill="x", padx=22)

        field_label("CALIDAD")
        quality_menu = ctk.CTkOptionMenu(
            dialog,
            values=["128", "192", "256", "320"] if fmt_var.get() == "MP3"
            else job_quality_options,
            variable=quality_var
        )
        quality_menu.pack(fill="x", padx=22)

        field_label("CÓDEC (SOLO MP4)")
        codec_options = [name for name in ("H.264", "VP9", "AV1")
                         if job_codec_heights.get(name)] + ["Automático"]

        def editor_codec_changed(value):
            if fmt_var.get() == "MP3":
                return
            available = job_codec_heights.get(value) if value != "Automático" else job_all_heights
            options = [str(h) for h in sorted(available or job_heights)]
            if not options:
                options = ["360", "720", "1080"]
            quality_menu.configure(values=options)
            if quality_var.get() not in options:
                quality_var.set(options[-1])

        codec_menu = ctk.CTkOptionMenu(
            dialog, values=codec_options,
            variable=codec_var, command=editor_codec_changed
        )
        codec_menu.pack(fill="x", padx=22)

        ctk.CTkCheckBox(
            dialog, text="Descargar la lista de reproducción completa",
            variable=playlist_var
        ).pack(anchor="w", padx=22, pady=(16, 8))

        field_label("CARPETA DE DESTINO")
        folder_row = ctk.CTkFrame(dialog, fg_color="transparent")
        folder_row.pack(fill="x", padx=22)
        ctk.CTkEntry(folder_row, textvariable=folder_var).pack(
            side="left", fill="x", expand=True
        )

        def browse_folder():
            selected = filedialog.askdirectory(initialdir=folder_var.get() or str(Path.home()))
            if selected:
                folder_var.set(selected)

        ctk.CTkButton(
            folder_row, text="...", width=42, command=browse_folder
        ).pack(side="right", padx=(6, 0))

        def save_changes():
            new_folder = folder_var.get().strip()
            if not new_folder:
                messagebox.showwarning(
                    "Carpeta incorrecta", "Selecciona una carpeta de destino.",
                    parent=dialog
                )
                return

            new_format = fmt_var.get()
            valid_qualities = (
                ["128", "192", "256", "320"] if new_format == "MP3"
                else job_quality_options
            )
            new_quality = quality_var.get()
            if new_quality not in valid_qualities:
                new_quality = "192" if new_format == "MP3" else valid_qualities[-1]

            job.update({
                "format": new_format,
                "quality": new_quality,
                "codec": codec_var.get(),
                "playlist": bool(playlist_var.get()),
                "folder": new_folder,
                "available_heights": job_heights,
                "all_available_heights": job_all_heights,
                "codec_heights": job_codec_heights,
            })
            self.refresh_queue()
            dialog.destroy()

        buttons = ctk.CTkFrame(dialog, fg_color="transparent")
        buttons.pack(fill="x", padx=22, pady=20)
        ctk.CTkButton(
            buttons, text="Cancelar", fg_color="#4b5563",
            hover_color="#6b7280", command=dialog.destroy
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            buttons, text="Guardar cambios", command=save_changes
        ).pack(side="right")

    def remove_queue_item(self, index):
        if self.queue_running:
            return
        if 0 <= index < len(self.pending_jobs):
            self.pending_jobs.pop(index)
            self.refresh_queue()

    def clear_queue(self):
        if self.queue_running:
            return
        self.pending_jobs.clear()
        self.refresh_queue()

    def start_queue(self):
        if self.busy:
            return
        runnable = [j for j in self.pending_jobs if j.get("status") != "Completado"]
        if not runnable:
            messagebox.showinfo("Cola vacía", "No hay descargas pendientes ni fallidas.")
            return
        ffmpeg = self.resolve_ffmpeg()
        if not ffmpeg:
            messagebox.showerror(
                "FFmpeg no encontrado",
                "Instala FFmpeg y reinicia la aplicación.\n"
                "Comando: winget install Gyan.FFmpeg"
            )
            return
        for job in runnable:
            Path(job["folder"]).mkdir(parents=True, exist_ok=True)
            if job.get("status") in ("Error", "Pausado"):
                job["status"] = "Pendiente"
        self.cancel_event.clear()
        self.pause_event.set()
        self.queue_paused = False
        self.last_queue_errors = []
        self.cookie_access_blocked = False
        self.busy = True
        self.queue_running = True
        LOGGER.info("Inicio de cola: %s trabajos", len(runnable))
        self.start_queue_button.configure(state="disabled", text="DESCARGANDO...")
        self.pause_queue_button.configure(state="normal", text="Ⅱ Pausar")
        self.cancel_queue_button.configure(state="normal")
        self.clear_queue_button.configure(state="disabled")
        self.retry_queue_button.configure(state="disabled")
        self.download_button.configure(state="disabled")
        self.add_queue_button.configure(state="disabled")
        self.refresh_queue()
        self.tabs.set("Descargar")
        threading.Thread(target=self.queue_worker, args=(ffmpeg,), daemon=True).start()

    def toggle_queue_pause(self):
        if not self.queue_running:
            return
        if self.queue_paused:
            self.queue_paused = False
            self.pause_event.set()
            self.pause_queue_button.configure(text="Ⅱ Pausar")
            self.status_label.configure(text="Reanudando descarga...", text_color="#60a5fa")
            if self.current_queue_position and self.current_queue_position <= len(self.pending_jobs):
                self.pending_jobs[self.current_queue_position - 1]["status"] = "Descargando"
            self.refresh_queue()
        else:
            self.queue_paused = True
            self.pause_event.clear()
            self.pause_queue_button.configure(text="▶ Reanudar")
            self.status_label.configure(text="Descarga pausada.", text_color="#f59e0b")
            if self.current_queue_position and self.current_queue_position <= len(self.pending_jobs):
                self.pending_jobs[self.current_queue_position - 1]["status"] = "Pausado"
            self.refresh_queue()

    def cancel_queue(self):
        if not self.queue_running:
            return
        self.cancel_event.set()
        self.pause_event.set()  # release a paused worker so it can stop
        self.status_label.configure(text="Cancelando... espera a que yt-dlp detenga la tarea.", text_color="#f59e0b")
        self.cancel_queue_button.configure(state="disabled")

    def retry_failed_jobs(self):
        if self.queue_running:
            return
        failed = [j for j in self.pending_jobs if j.get("status") == "Error"]
        if not failed:
            messagebox.showinfo("Sin errores", "No hay descargas fallidas para reintentar.")
            return
        for job in failed:
            job["status"] = "Pendiente"
        self.refresh_queue()
        self.start_queue()

    def queue_worker(self, ffmpeg):
        jobs = list(self.pending_jobs)
        total = len(jobs)
        completed = sum(1 for j in jobs if j.get("status") == "Completado")
        canceled = False
        for position, job in enumerate(jobs, start=1):
            if job.get("status") == "Completado":
                continue
            if self.cancel_event.is_set():
                canceled = True
                break
            self.events.put(("queue_item_start", position, total, job["url"]))
            error = self.perform_download(job, ffmpeg, position, total)
            if error == "__YT_DOWNLOADER_CANCELLED__":
                job["status"] = "Pendiente"
                canceled = True
                break
            if error and self.is_cookie_database_error(error):
                job["status"] = "Pendiente"
                self.events.put(("cookie_access_error", position, job["url"], error))
                canceled = True
                break
            if error:
                self.events.put(("queue_item_error", position, total, job["url"], error))
            else:
                completed += 1
                self.events.put(("queue_item_success", position, total, job))
        self.events.put(("queue_finished", completed, total, canceled))

    @staticmethod
    def is_cookie_database_error(error):
        text = str(error).lower()
        return (
            "could not copy chrome cookie database" in text
            or "could not copy" in text and "cookie database" in text
            or "failed to copy" in text and "cookie" in text and "database" in text
        )

    @staticmethod
    def cookie_database_help():
        return (
            "yt-dlp no ha podido copiar la base de datos de cookies del navegador.\n\n"
            "Prueba lo siguiente:\n"
            "1. Cierra Chrome completamente, incluidas las ventanas en segundo plano.\n"
            "2. Comprueba en el Administrador de tareas que no quede ningún proceso chrome.exe.\n"
            "3. Vuelve a abrir YT Downloader e inténtalo de nuevo.\n\n"
            "Si sigue fallando, selecciona otro navegador en Ajustes o utiliza un archivo "
            "cookies.txt exportado en este mismo equipo. No compartas ese archivo: permite acceder a tu sesión.\n\n"
            "También puedes desactivar las cookies si el vídeo no requiere iniciar sesión."
        )

    def apply_cookie_options(self, options):
        """Apply the user's locally configured YouTube cookies to yt-dlp."""
        if not self.settings.get("cookies_enabled", False):
            return options
        source = self.settings.get("cookies_source", "Navegador")
        if source == "Archivo cookies.txt":
            cookie_path = Path(str(self.settings.get("cookies_file", ""))).expanduser()
            if not cookie_path.is_file():
                raise FileNotFoundError("El archivo cookies.txt configurado no existe. Revisa Ajustes > Acceso a YouTube.")
            options["cookiefile"] = str(cookie_path)
        else:
            browser = str(self.settings.get("cookies_browser", "Chrome")).lower()
            # yt-dlp accepts (browser, profile, keyring, container); omitted
            # optional values let yt-dlp select the default browser profile.
            options["cookiesfrombrowser"] = (browser,)
        return options

    def perform_download(self, job, ffmpeg, position, total_jobs):
        for variable in ("TEMP", "TMP", "TMPDIR"):
            os.environ[variable] = str(TEMP_DIR)
        tempfile.tempdir = str(TEMP_DIR)

        url = job["url"]
        folder = job["folder"]
        fmt = job["format"]
        quality = job["quality"]
        codec = job.get("codec", "H.264")
        playlist = job.get("playlist", False)

        def progress_hook(data):
            if self.cancel_event.is_set():
                raise DownloadCancelled("Descarga cancelada por el usuario.")
            while not self.pause_event.is_set():
                if self.cancel_event.is_set():
                    raise DownloadCancelled("Descarga cancelada por el usuario.")
                self.pause_event.wait(0.25)
            if self.cancel_event.is_set():
                raise DownloadCancelled("Descarga cancelada por el usuario.")
            if data.get("status") == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                downloaded = data.get("downloaded_bytes", 0)
                percent = (downloaded / total * 100) if total else 0
                self.events.put((
                    "progress", percent, data.get("_speed_str", "—"),
                    data.get("_eta_str", "—"),
                    f"Descarga {position}/{total_jobs}: descargando..."
                ))
            elif data.get("status") == "finished":
                self.events.put((
                    "progress", 100, "—", "—",
                    f"Descarga {position}/{total_jobs}: procesando archivo..."
                ))

        options = {
            "outtmpl": str(Path(folder) / "%(title).180B [%(id)s].%(ext)s"),
            "paths": {"home": folder, "temp": str(TEMP_DIR)},
            "cachedir": str(CACHE_DIR),
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not playlist,
            "windowsfilenames": True,
            "overwrites": False,
            "continuedl": True,
            "retries": int(self.settings.get("retries", 3)),
            "fragment_retries": int(self.settings.get("retries", 3)),
            "socket_timeout": 30,
            "ffmpeg_location": ffmpeg,
        }

        self.apply_cookie_options(options)

        if fmt == "MP3":
            options.update({
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": quality,
                }],
            })
        else:
            height = int(quality)
            codec_prefix = {
                "H.264": "avc1",
                "VP9": "vp09",
                "AV1": "av01",
            }.get(codec)

            # yt-dlp evaluates format selectors independently for every video,
            # including each entry of a playlist. Keep the requested codec in
            # every fallback branch so it can never silently switch codecs.
            if codec_prefix:
                video_filter = f"[vcodec^={codec_prefix}]"
                preferred = (
                    f"bestvideo[height<={height}]{video_filter}"
                    f"[ext=mp4]+bestaudio[ext=m4a]"
                )
                fallback = (
                    f"bestvideo[height<={height}]{video_filter}+bestaudio/"
                    f"best[height<={height}]{video_filter}"
                )
                options["format"] = f"{preferred}/{fallback}"
            else:
                options["format"] = (
                    f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={height}]+bestaudio/"
                    f"best[height<={height}]"
                )
            options.update({"merge_output_format": "mp4"})

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
            return None
        except DownloadCancelled:
            return "__YT_DOWNLOADER_CANCELLED__"
        except Exception as exc:
            LOGGER.error("Error en perform_download, elemento %s: %s", position, exc)
            return str(exc)

    def create_history_tab(self):
        tab = self.history_tab

        heading = ctk.CTkFrame(tab, fg_color="transparent")
        heading.pack(fill="x", padx=16, pady=(16, 8))

        ctk.CTkLabel(
            heading, text="Descargas recientes",
            font=ctk.CTkFont(size=19, weight="bold")
        ).pack(side="left")

        ctk.CTkButton(
            heading, text="Limpiar historial", width=130,
            fg_color="#374151", hover_color="#4b5563",
            command=self.clear_history
        ).pack(side="right")

        self.history_scroll = ctk.CTkScrollableFrame(
            tab, corner_radius=10
        )
        self.history_scroll.pack(fill="both", expand=True, padx=16, pady=8)

    def on_format_change(self, _value=None):
        if self.output_format.get() == "MP3":
            self.quality_title.configure(text="CALIDAD MP3")
            options = ["128", "192", "256", "320"]
            self.quality_selector.configure(values=options, variable=self.mp3_quality)
            if self.mp3_quality.get() not in options:
                self.mp3_quality.set("192")
        else:
            self.quality_title.configure(text="CALIDAD MP4")
            self.quality_selector.configure(variable=self.mp4_quality)
            if self.video_info:
                self._apply_codec_quality_options(self.get_available_heights(self.video_info))
            else:
                options = ["360", "720", "1080", "1440", "2160"]
                self.quality_selector.configure(values=options)
                if self.mp4_quality.get() not in options:
                    self.mp4_quality.set("1080")
        self.update_size_estimate()

    def select_folder(self):
        folder = filedialog.askdirectory(title="Carpeta de destino")
        if folder:
            self.destination.set(folder)

    def limit_url_input(self, event=None):
        """Prevent excessively long pasted/typed text from entering the URL field."""
        if event and event.keysym in (
            "BackSpace", "Delete", "Left", "Right", "Home", "End",
            "Tab", "Return", "Escape", "Shift_L", "Shift_R",
            "Control_L", "Control_R", "Alt_L", "Alt_R"
        ):
            return
        if event and (event.state & 0x4):  # Ctrl shortcuts such as Ctrl+A/C/V
            return
        current = self.url_entry.get()
        if len(current) >= MAX_URL_LENGTH:
            self.after(1, self.trim_url_entry)
            return "break"

    def trim_url_entry(self):
        value = self.url_entry.get()
        if len(value) > MAX_URL_LENGTH:
            self.url_entry.delete(MAX_URL_LENGTH, "end")
            self.status_label.configure(
                text=f"El enlace supera el límite de {MAX_URL_LENGTH} caracteres.",
                text_color="#f59e0b"
            )

    def validate_url_length(self, url, show_message=True):
        if len(url) <= MAX_URL_LENGTH:
            return True
        if show_message:
            messagebox.showwarning(
                "Enlace demasiado largo",
                f"El enlace tiene {len(url)} caracteres. "
                f"El máximo permitido es {MAX_URL_LENGTH}."
            )
        return False

    @staticmethod
    def get_codec_prefix(codec):
        return {"H.264": "avc1", "VP9": "vp09", "AV1": "av01"}.get(codec)

    @classmethod
    def get_codec_heights(cls, info):
        """Map each supported codec to the exact heights yt-dlp reports."""
        result = {"H.264": set(), "VP9": set(), "AV1": set()}
        for item in (info.get("formats") or []):
            height = item.get("height")
            vcodec = str(item.get("vcodec") or "")
            if not isinstance(height, int) or height <= 0 or vcodec in ("", "none"):
                continue
            for label, prefix in (("H.264", "avc1"), ("VP9", "vp09"), ("AV1", "av01")):
                if vcodec.startswith(prefix):
                    result[label].add(height)
        return {key: sorted(values) for key, values in result.items() if values}

    @staticmethod
    def get_available_heights(info):
        """Return distinct video heights actually advertised by yt-dlp."""
        heights = {
            item.get("height")
            for item in (info.get("formats") or [])
            if isinstance(item.get("height"), int)
            and item.get("height") > 0
            and item.get("vcodec") not in (None, "none")
        }
        return sorted(heights)

    def apply_video_quality_options(self, info):
        """Populate codec and resolution menus from actual format combinations."""
        self.available_codec_heights = self.get_codec_heights(info)
        all_heights = self.get_available_heights(info)
        codec_options = [name for name in ("H.264", "VP9", "AV1")
                         if name in self.available_codec_heights]
        codec_options.append("Automático")
        self.codec_selector.configure(values=codec_options)

        selected_codec = self.video_codec.get()
        if selected_codec not in codec_options:
            self.video_codec.set("Automático")
        self._apply_codec_quality_options(all_heights)

    def _apply_codec_quality_options(self, all_heights=None):
        codec = self.video_codec.get()
        if codec == "Automático":
            heights = all_heights or self.available_video_heights
        else:
            heights = self.available_codec_heights.get(codec, [])
        if not heights:
            heights = all_heights or self.available_video_heights or [360, 720, 1080]
        self.available_video_heights = sorted(set(heights))
        options = [str(h) for h in STANDARD_VIDEO_HEIGHTS if h in self.available_video_heights]
        options.extend(str(h) for h in self.available_video_heights if h not in STANDARD_VIDEO_HEIGHTS)
        options = sorted(set(options), key=int)
        self.quality_selector.configure(values=options)
        if self.mp4_quality.get() not in options:
            self.mp4_quality.set(options[-1])
        self.resolutions_label.configure(
            text=f"Resoluciones para {codec}: " + ", ".join(f"{h}p" for h in self.available_video_heights)
        )
        self.update_size_estimate()

    def on_codec_change(self, _value=None):
        if self.video_info:
            self._apply_codec_quality_options(self.get_available_heights(self.video_info))
        else:
            self.update_size_estimate()

    def on_url_pasted(self, _event=None):
        """Start metadata analysis after the paste operation updates the entry."""
        if self.paste_check_after_id:
            try:
                self.after_cancel(self.paste_check_after_id)
            except Exception:
                pass
        self.paste_check_after_id = self.after(150, self._check_pasted_url)
        # Do not return "break": Tk must still perform the normal paste action.

    def on_url_typed(self, _event=None):
        """Debounce manual typing and analyze once the URL stops changing."""
        if self.typing_check_after_id:
            try:
                self.after_cancel(self.typing_check_after_id)
            except Exception:
                pass

        # Wait until the user pauses typing; this avoids analyzing partial URLs.
        self.typing_check_after_id = self.after(900, self._check_typed_url)

    @staticmethod
    def is_youtube_url(url):
        """Accept only genuine YouTube hostnames, not lookalike domains."""
        try:
            parsed = urlparse(url.strip())
            host = (parsed.hostname or "").lower().rstrip(".")
            allowed = {
                "youtube.com", "www.youtube.com", "m.youtube.com",
                "music.youtube.com", "youtu.be", "www.youtu.be",
                "youtube-nocookie.com", "www.youtube-nocookie.com",
            }
            return parsed.scheme in ("http", "https") and host in allowed
        except Exception:
            return False

    def _check_typed_url(self):
        self.typing_check_after_id = None
        url = self.url_entry.get().strip()
        if not url or self.analysis_in_progress or self.busy:
            return
        if not self.validate_url_length(url, show_message=False):
            self.status_label.configure(
                text=f"Enlace demasiado largo (máximo {MAX_URL_LENGTH} caracteres).",
                text_color="#f59e0b"
            )
            return

        if not self.is_youtube_url(url):
            return

        if url == self.last_analyzed_url:
            return

        self.analyze_video()

    def _check_pasted_url(self):
        self.paste_check_after_id = None
        url = self.url_entry.get().strip()
        if not url:
            return
        if len(url) > MAX_URL_LENGTH:
            self.url_entry.delete(0, "end")
            self.status_label.configure(
                text=f"Texto rechazado: máximo {MAX_URL_LENGTH} caracteres.",
                text_color="#f59e0b"
            )
            return
        if not self.validate_url_length(url):
            return

        if not self.is_youtube_url(url):
            self.status_label.configure(
                text="Pega un enlace válido de YouTube.",
                text_color="#f59e0b"
            )
            return

        if url == self.last_analyzed_url or self.analysis_in_progress:
            return

        self.analyze_video()

    @staticmethod
    def format_file_size(size_bytes):
        """Format a byte count using readable binary units."""
        if size_bytes is None or size_bytes < 0:
            return "No disponible"
        value = float(size_bytes)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024 or unit == "TB":
                return f"{value:.1f} {unit}"
            value /= 1024
        return "No disponible"

    def estimate_download_size(self, info):
        """Estimate the selected output from yt-dlp format metadata."""
        duration = info.get("duration")
        if not isinstance(duration, (int, float)) or duration <= 0:
            return None, "No se puede estimar: duración no disponible."

        formats = info.get("formats") or []
        fmt = self.output_format.get()

        if fmt == "MP3":
            try:
                bitrate_kbps = int(self.mp3_quality.get())
            except (TypeError, ValueError):
                bitrate_kbps = 192
            estimate = duration * bitrate_kbps * 1000 / 8
            return estimate, "Estimación teórica según el bitrate MP3 seleccionado."

        try:
            target_height = int(self.mp4_quality.get())
        except (TypeError, ValueError):
            target_height = 1080

        video_formats = [
            item for item in formats
            if item.get("height") and item.get("vcodec") not in (None, "none")
            and item.get("height") <= target_height
        ]
        video_formats.sort(
            key=lambda item: (
                item.get("height") or 0,
                item.get("tbr") or 0
            ),
            reverse=True
        )

        selected_video = None
        wanted_codec = {
            "H.264": "avc1",
            "VP9": "vp09",
            "AV1": "av01",
        }.get(self.video_codec.get())

        if wanted_codec:
            selected_video = next(
                (item for item in video_formats
                 if str(item.get("vcodec") or "").startswith(wanted_codec)),
                None
            )
        elif video_formats:
            selected_video = video_formats[0]

        if selected_video:
            video_size = selected_video.get("filesize") or selected_video.get("filesize_approx")
            audio_formats = [
                item for item in formats
                if item.get("vcodec") == "none"
                and item.get("acodec") not in (None, "none")
                and item.get("ext") in ("m4a", "mp4", "webm")
            ]
            audio_formats.sort(
                key=lambda item: item.get("abr") or item.get("tbr") or 0,
                reverse=True
            )
            audio_size = None
            if audio_formats:
                audio_size = (
                    audio_formats[0].get("filesize")
                    or audio_formats[0].get("filesize_approx")
                )
            if video_size is not None and audio_size is not None:
                return video_size + audio_size, (
                    f"Estimación para {selected_video.get('height')}p; "
                    "puede variar según los formatos disponibles."
                )
            if video_size is not None:
                return video_size, (
                    f"Tamaño del vídeo {selected_video.get('height')}p; "
                    "no incluye audio separado."
                )

        progressive = [
            item for item in formats
            if item.get("height") and item.get("height") <= target_height
            and item.get("vcodec") not in (None, "none")
            and item.get("acodec") not in (None, "none")
        ]
        progressive.sort(
            key=lambda item: item.get("height") or 0,
            reverse=True
        )
        if progressive:
            chosen = progressive[0]
            size = chosen.get("filesize") or chosen.get("filesize_approx")
            if size is not None:
                return size, f"Estimación basada en el formato {chosen.get('height')}p."
        return None, "YouTube no ha proporcionado el tamaño de los formatos."

    def update_size_estimate(self):
        """Refresh the estimate when the user changes format or quality."""
        info = self.video_info
        if not info:
            return
        estimate, note = self.estimate_download_size(info)
        if estimate is None:
            text = f"Tamaño estimado: No disponible. {note}"
        else:
            text = f"Tamaño estimado: {self.format_file_size(estimate)}. {note}"
        self.size_estimate_label.configure(text=text)

    def analyze_video(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("Falta la URL", "Pega primero un enlace.")
            return
        if not self.validate_url_length(url):
            return

        self.analysis_in_progress = True
        self.last_analyzed_url = url
        self.status_label.configure(
            text="Enlace detectado. Analizando automáticamente...",
            text_color="#60a5fa"
        )
        threading.Thread(
            target=self.fetch_video_info, args=(url,), daemon=True
        ).start()

    def fetch_video_info(self, url):
        try:
            for variable in ("TEMP", "TMP", "TMPDIR"):
                os.environ[variable] = str(TEMP_DIR)
            tempfile.tempdir = str(TEMP_DIR)

            opts = {
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "skip_download": True,
                "extract_flat": False,
                "socket_timeout": 20,
                "paths": {
                    "home": str(CACHE_DIR),
                    "temp": str(TEMP_DIR),
                },
                "cachedir": str(CACHE_DIR),
            }
            self.apply_cookie_options(opts)
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)

            thumb_path = None
            thumb_url = info.get("thumbnail")
            if thumb_url:
                try:
                    thumb_path = CACHE_DIR / "latest_thumbnail.jpg"
                    request = urllib.request.Request(
                        thumb_url, headers={"User-Agent": "Mozilla/5.0"}
                    )
                    with urllib.request.urlopen(request, timeout=15) as response:
                        thumb_path.write_bytes(response.read())
                except Exception:
                    thumb_path = None

            self.events.put(("metadata", info, str(thumb_path) if thumb_path else None))
        except Exception as exc:
            LOGGER.error("Error analizando metadatos de YouTube: %s", exc)
            self.events.put(("metadata_error", str(exc)))

    def start_download(self):
        if self.busy:
            return

        url = self.url_entry.get().strip()
        folder = self.destination.get().strip()
        if not url:
            messagebox.showwarning("Falta la URL", "Introduce un enlace de YouTube.")
            return
        if not self.validate_url_length(url):
            return
        if not folder:
            messagebox.showwarning("Carpeta incorrecta", "Selecciona una carpeta.")
            return

        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            test_file = Path(folder) / ".yt_downloader_write_test"
            test_file.write_text("test", encoding="utf-8")
            test_file.unlink()
        except Exception as exc:
            messagebox.showerror("Sin permisos", f"No se puede escribir en la carpeta:\\n{exc}")
            return

        fmt = self.output_format.get()
        quality = self.mp3_quality.get() if fmt == "MP3" else self.mp4_quality.get()
        if fmt == "MP4" and self.available_video_heights:
            if int(quality) not in self.available_video_heights:
                messagebox.showwarning(
                    "Calidad no disponible",
                    "La resolución seleccionada no está disponible para este vídeo."
                )
                return
        self.pending_jobs = [{
            "url": url,
            "folder": folder,
            "format": fmt,
            "quality": quality,
            "codec": self.video_codec.get(),
            "playlist": bool(self.playlist_mode.get()),
        }]
        self.refresh_queue()
        self.start_queue()

    def download_worker(self, url, folder, fmt, quality, ffmpeg):
        # Compatibility wrapper retained for older calls.
        job = {
            "url": url, "folder": folder, "format": fmt,
            "quality": quality, "codec": self.video_codec.get(),
            "playlist": bool(self.playlist_mode.get())
        }
        error = self.perform_download(job, ffmpeg, 1, 1)
        self.events.put(("queue_finished", 0 if error else 1, 1, error))

    def process_queue(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "app_update_check":
                    _, release, error, manual = event
                    self.app_update_check_running = False
                    if hasattr(self, "check_app_update_button"):
                        self.check_app_update_button.configure(state="normal", text="Buscar actualizaciones")
                    if error:
                        if hasattr(self, "app_update_status_label"):
                            self.app_update_status_label.configure(
                                text=f"Versión instalada: {APP_VERSION} · No se pudo comprobar",
                                text_color="#f59e0b"
                            )
                        if manual:
                            messagebox.showwarning(
                                "Actualizaciones",
                                "No se pudo consultar GitHub. Comprueba tu conexión y que exista una Release pública.\n\n"
                                + error
                            )
                    else:
                        latest = release["version"]
                        if hasattr(self, "app_update_status_label"):
                            self.app_update_status_label.configure(
                                text=f"Versión instalada: {APP_VERSION} · Última disponible: {latest}",
                                text_color="#22c55e" if release["is_newer"] else "#B8C2D1"
                            )
                        if release["is_newer"]:
                            notes = release.get("body") or "No se han publicado notas para esta versión."
                            if manual or self.settings.get("notify_app_updates", True):
                                accepted = messagebox.askyesno(
                                    "Nueva versión verificada",
                                    f"YT Downloader {latest} está disponible.\n\n{notes[:2000]}\n\n"
                                    "El manifiesto ha superado la verificación Ed25519.\n"
                                    "¿Quieres descargar el instalador y comprobar su SHA-256?"
                                )
                                if accepted:
                                    self._download_app_update(release)
                        elif manual:
                            messagebox.showinfo("Actualizaciones", f"Ya tienes la última versión ({APP_VERSION}).")
                    continue

                if kind == "app_update_ready":
                    _, installer_path, release, error = event
                    self.app_update_download_running = False
                    if error:
                        if hasattr(self, "app_update_status_label"):
                            self.app_update_status_label.configure(
                                text=f"Versión instalada: {APP_VERSION} · Error de descarga/verificación",
                                text_color="#ef4444",
                            )
                        messagebox.showerror(
                            "Actualización bloqueada",
                            "No se ha podido descargar o verificar el instalador.\n\n"
                            f"La actualización no se ejecutará.\n\n{error}",
                        )
                    else:
                        accepted = messagebox.askyesno(
                            "Instalador verificado",
                            f"El instalador de YT Downloader {release['version']} se ha descargado.\n\n"
                            "La firma del manifiesto, el tamaño y el SHA-256 son correctos.\n\n"
                            "¿Quieres abrir el instalador ahora? La aplicación se cerrará si Windows lo solicita.",
                        )
                        if accepted:
                            try:
                                if os.name == "nt":
                                    os.startfile(installer_path)
                                else:
                                    subprocess.Popen([installer_path], shell=False)
                            except Exception as exc:
                                messagebox.showerror(
                                    "No se pudo abrir el instalador",
                                    str(exc),
                                )
                    continue

                if kind == "ytdlp_update_check":
                    _, current, latest, error = event
                    self.ytdlp_check_running = False
                    self.check_ytdlp_button.configure(state="normal", text="Comprobar actualizaciones")
                    if error:
                        self.ytdlp_version_label.configure(text=f"Versión instalada: {current} · No se pudo consultar PyPI")
                        messagebox.showerror("Actualización", f"No se pudo comprobar si hay una versión nueva:\n{error}")
                    elif current == latest:
                        self.ytdlp_version_label.configure(text=f"yt-dlp {current} · Está actualizado")
                        self.update_ytdlp_button.configure(state="disabled")
                        messagebox.showinfo("yt-dlp", f"Ya tienes la última versión ({current}).")
                    else:
                        self.ytdlp_version_label.configure(text=f"Instalada: {current} · Disponible: {latest}")
                        self.update_ytdlp_button.configure(state="normal")
                        messagebox.showinfo("Actualización disponible", f"Hay una versión nueva de yt-dlp: {latest} (actual: {current}).")
                    continue
                elif kind == "ytdlp_update_done":
                    _, success, detail = event
                    self.ytdlp_update_running = False
                    self.update_ytdlp_button.configure(state="normal" if success else "disabled", text="Actualizar yt-dlp")
                    if success:
                        messagebox.showinfo("yt-dlp actualizado", "La instalación terminó. Reinicia YT Downloader para cargar la versión nueva.\n\n" + detail)
                    else:
                        messagebox.showerror("Error al actualizar yt-dlp", detail)
                    continue

                if kind == "metadata":
                    # Always release the analysis lock on success. Without this,
                    # the first successful scan permanently blocks later URLs.
                    self.analysis_in_progress = False
                    info, thumb_path = event[1], event[2]
                    self.video_info = info
                    self.video_thumbnail_path = thumb_path
                    title = info.get("title") or "Título no disponible"
                    duration = self.format_duration(info.get("duration"))
                    uploader = info.get("uploader") or info.get("channel") or "Desconocido"

                    self.title_label.configure(text=title)
                    self.duration_label.configure(text=f"Duración: {duration}")
                    self.uploader_label.configure(text=f"Canal: {uploader}")

                    available_heights = self.get_available_heights(info)
                    if available_heights:
                        resolutions = ", ".join(f"{height}p" for height in available_heights)
                    else:
                        resolutions = "No disponibles"
                    self.resolutions_label.configure(
                        text=f"Resoluciones disponibles: {resolutions}"
                    )
                    self.apply_video_quality_options(info)

                    if thumb_path and Image:
                        try:
                            image = PILImage.open(thumb_path)
                            image.thumbnail((220, 124))
                            self.preview_image = ctk.CTkImage(
                                light_image=image, dark_image=image,
                                size=image.size
                            )
                            self.thumbnail_label.configure(
                                image=self.preview_image, text=""
                            )
                        except Exception:
                            pass

                    self.status_label.configure(text="Información del vídeo cargada.")

                elif kind == "metadata_error":
                    self.analysis_in_progress = False
                    self.last_analyzed_url = None
                    self.status_label.configure(text="No se pudo analizar el vídeo.")
                    diagnostic = (
                        f"{event[1]}\\n\\n"
                        f"Carpeta temporal configurada: {TEMP_DIR}\\n"
                        f"tempfile.gettempdir(): {tempfile.gettempdir()}\\n"
                        f"Directorio de trabajo: {os.getcwd()}"
                    )
                    if self.is_cookie_database_error(event[1]):
                        messagebox.showerror("Problema con las cookies del navegador", self.cookie_database_help())
                    else:
                        messagebox.showerror("Error al analizar", diagnostic)

                elif kind == "queue_item_start":
                    position, total, url = event[1:]
                    self.current_queue_position = position
                    if 0 < position <= len(self.pending_jobs):
                        self.pending_jobs[position - 1]["status"] = "Descargando"
                        self.refresh_queue()
                    self.progress.set(0)
                    self.percent_label.configure(text="0%")
                    self.status_label.configure(
                        text=f"Iniciando elemento {position} de {total}..."
                    )
                    self.details_label.configure(text=url[:110])

                elif kind == "queue_item_success":
                    position, total, job = event[1:]
                    LOGGER.info("Descarga completada (elemento %s de %s)", position, total)
                    if 0 < position <= len(self.pending_jobs):
                        self.pending_jobs[position - 1]["status"] = "Completado"
                        self.refresh_queue()
                    self.add_history(
                        self.video_info.get("title", job["url"])
                        if self.video_info and len(self.pending_jobs) == 1
                        else job["url"],
                        job["format"], job["folder"]
                    )
                    self.status_label.configure(
                        text=f"Elemento {position}/{total} completado.",
                        text_color="#22c55e"
                    )

                elif kind == "queue_item_error":
                    position, total, url, error = event[1:]
                    LOGGER.error("Descarga fallida (elemento %s de %s): %s", position, total, error)
                    if 0 < position <= len(self.pending_jobs):
                        self.pending_jobs[position - 1]["status"] = "Error"
                        self.refresh_queue()
                    self.status_label.configure(
                        text=f"Error en elemento {position}/{total}.",
                        text_color="#ef4444"
                    )
                    self.events.put(("record_queue_error", position, url, error))

                elif kind == "record_queue_error":
                    position, url, error = event[1:]
                    # Keep the queue moving; report errors in the final summary.
                    self.last_queue_errors = getattr(self, "last_queue_errors", [])
                    self.last_queue_errors.append(f"{position}. {url}\\n{error}")

                elif kind == "cookie_access_error":
                    position, url, error = event[1:]
                    self.last_queue_errors = getattr(self, "last_queue_errors", [])
                    self.last_queue_errors.append(
                        f"{position}. No se pudo acceder a las cookies del navegador."
                    )
                    self.cookie_access_blocked = True
                    LOGGER.warning("Acceso a la base de datos de cookies del navegador bloqueado")

                elif kind == "queue_finished":
                    completed, total = event[1:3]
                    canceled = bool(event[3]) if len(event) > 3 else False
                    self.busy = False
                    self.queue_running = False
                    self.queue_paused = False
                    self.current_queue_position = None
                    self.pause_event.set()
                    self.start_queue_button.configure(state="normal", text="▶  INICIAR COLA")
                    self.pause_queue_button.configure(state="disabled", text="Ⅱ Pausar")
                    self.cancel_queue_button.configure(state="disabled")
                    self.clear_queue_button.configure(state="normal")
                    self.retry_queue_button.configure(state="normal")
                    self.download_button.configure(state="normal")
                    self.add_queue_button.configure(state="normal")
                    self.progress.set(0 if canceled else (1 if completed == total else 0))
                    self.percent_label.configure(text=f"{completed}/{total}")
                    errors = getattr(self, "last_queue_errors", [])
                    self.last_queue_errors = []
                    self.refresh_queue()
                    if canceled:
                        message = "Cola detenida. Las tareas no completadas siguen guardadas para reanudarlas."
                        self.status_label.configure(text="Cola cancelada; trabajos conservados.", text_color="#f59e0b")
                    else:
                        remaining = sum(1 for j in self.pending_jobs if j.get("status") in ("Pendiente", "Error"))
                        message = f"Cola finalizada: {completed} descargas completadas. Trabajos pendientes o fallidos: {remaining}."
                        self.status_label.configure(text="Cola finalizada.", text_color="#22c55e" if not errors else "#f59e0b")
                    if getattr(self, "cookie_access_blocked", False):
                        message = (
                            f"La cola se ha detenido tras {completed} descargas completadas. "
                            "Los trabajos restantes se han conservado como pendientes.\n\n"
                            + self.cookie_database_help()
                        )
                    elif errors:
                        message += "\n\nErrores (se han conservado en la cola):\n" + "\n\n".join(errors[:5])
                    try:
                        import winsound
                        winsound.MessageBeep(winsound.MB_ICONASTERISK)
                    except Exception:
                        pass
                    if self.close_when_idle:
                        self.save_queue()
                        self.destroy()
                        return
                    messagebox.showinfo("Cola detenida" if canceled else "Cola finalizada", message)

                elif kind == "progress":
                    percent, speed, eta, status = event[1:]
                    self.progress.set(max(0, min(1, percent / 100)))
                    self.percent_label.configure(text=f"{percent:.1f}%")
                    self.status_label.configure(text=status)
                    self.details_label.configure(
                        text=f"Velocidad: {speed}    Tiempo restante: {eta}"
                    )

                elif kind == "download_success":
                    fmt, folder = event[1], event[2]
                    self.busy = False
                    self.download_button.configure(
                        state="normal", text="⬇  DESCARGAR"
                    )
                    self.progress.set(1)
                    self.percent_label.configure(text="100%")
                    self.status_label.configure(
                        text="Descarga completada correctamente.",
                        text_color="#22c55e"
                    )
                    self.details_label.configure(
                        text=f"Guardado en: {folder}"
                    )
                    self.add_history(
                        self.video_info.get("title", "Descarga")
                        if self.video_info else "Descarga",
                        fmt, folder
                    )
                    self.tabs.set("Descargar")
                    messagebox.showinfo(
                        "Descarga completada",
                        f"El archivo se ha guardado en:\n{folder}"
                    )

                elif kind == "download_error":
                    self.busy = False
                    self.download_button.configure(
                        state="normal", text="⬇  DESCARGAR"
                    )
                    self.status_label.configure(
                        text="Error durante la descarga.",
                        text_color="#ef4444"
                    )
                    if self.is_cookie_database_error(event[1]):
                        messagebox.showerror("Problema con las cookies del navegador", self.cookie_database_help())
                    else:
                        messagebox.showerror("Error de descarga", event[1])

        except queue.Empty:
            pass

        self.after(100, self.process_queue)

    @staticmethod
    def format_duration(seconds):
        if seconds is None:
            return "Desconocida"
        seconds = int(seconds)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02}:{minutes:02}:{secs:02}"
        return f"{minutes:02}:{secs:02}"

    def load_queue(self):
        """Restore unfinished downloads from the previous application session."""
        try:
            if not QUEUE_FILE.exists():
                return []

            saved_jobs = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
            if not isinstance(saved_jobs, list):
                return []

            restored = []
            required = ("url", "folder", "format", "quality")
            for item in saved_jobs:
                if not isinstance(item, dict):
                    continue
                if any(not item.get(key) for key in required):
                    continue

                # Completed items are not restored, preventing routine
                # re-downloads after a restart. Interrupted items are retried.
                if item.get("status") == "Completado":
                    continue

                job = dict(item)
                if job.get("status") not in ("Error", "Pendiente"):
                    job["status"] = "Pendiente"
                job["codec"] = job.get("codec", "H.264")
                job["codec_heights"] = job.get("codec_heights") or {}
                job["all_available_heights"] = job.get("all_available_heights") or job.get("available_heights", [])
                job["playlist"] = bool(job.get("playlist", False))
                job["title"] = job.get("title") or job["url"]
                job["duration"] = job.get("duration") or "Desconocida"
                job["channel"] = job.get("channel") or "Canal desconocido"

                thumbnail = job.get("thumbnail_path")
                if thumbnail and not Path(thumbnail).is_file():
                    job["thumbnail_path"] = None

                restored.append(job)

            return restored
        except Exception as exc:
            LOGGER.exception("No se pudo restaurar la cola: %s", exc)
            return []

    def save_queue(self):
        """Atomically persist the queue so a crash cannot leave half-written JSON."""
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            temporary_file = QUEUE_FILE.with_suffix(".json.tmp")
            temporary_file.write_text(
                json.dumps(self.pending_jobs, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
            temporary_file.replace(QUEUE_FILE)
        except Exception as exc:
            # Persistence must not interrupt downloads or normal UI actions.
            self.last_queue_save_error = str(exc)
            LOGGER.error("No se pudo guardar la cola: %s", exc)

    def load_history(self):
        try:
            if HISTORY_FILE.exists():
                return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception as exc:
            LOGGER.exception("No se pudo cargar el historial: %s", exc)
        return []

    def save_history(self):
        try:
            HISTORY_FILE.write_text(
                json.dumps(self.history[:100], ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
        except Exception as exc:
            LOGGER.error("No se pudo guardar el historial: %s", exc)

    def add_history(self, title, fmt, folder):
        self.history.insert(0, {
            "title": title,
            "format": fmt,
            "folder": folder,
            "date": datetime.now().strftime("%d/%m/%Y %H:%M")
        })
        self.history = self.history[:100]
        self.save_history()
        self.refresh_history()

    def refresh_history(self):
        for widget in self.history_scroll.winfo_children():
            widget.destroy()

        if not self.history:
            ctk.CTkLabel(
                self.history_scroll,
                text="Todavía no hay descargas registradas.",
                text_color="#B8C2D1"
            ).pack(pady=30)
            return

        for item in self.history:
            row = ctk.CTkFrame(self.history_scroll, corner_radius=9)
            row.pack(fill="x", pady=5, padx=3)

            details = ctk.CTkFrame(row, fg_color="transparent")
            details.pack(side="left", fill="x", expand=True, padx=12, pady=10)

            ctk.CTkLabel(
                details, text=item.get("title", "Descarga"),
                font=ctk.CTkFont(weight="bold"),
                anchor="w", justify="left", wraplength=490
            ).pack(anchor="w")

            ctk.CTkLabel(
                details,
                text=f"{item.get('format', '')}  •  {item.get('date', '')}",
                text_color="#B8C2D1", font=ctk.CTkFont(size=11)
            ).pack(anchor="w", pady=(3, 0))

            ctk.CTkButton(
                row, text="Abrir carpeta", width=105,
                command=lambda p=item.get("folder", ""): self.open_folder(p)
            ).pack(side="right", padx=10, pady=10)

    @staticmethod
    def open_folder(folder):
        if os.path.isdir(folder):
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                messagebox.showinfo("Carpeta", folder)
        else:
            messagebox.showwarning("Carpeta no encontrada", folder)

    def clear_history(self):
        if messagebox.askyesno("Limpiar historial", "¿Quieres borrar todo el historial?"):
            self.history = []
            self.save_history()
            self.refresh_history()


if __name__ == "__main__":
    app = YouTubeDownloader()
    app.mainloop()
