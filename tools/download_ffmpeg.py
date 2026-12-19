
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

VENDOR_DIR = ROOT / "vendor" / "ffmpeg"
BIN_DIR = VENDOR_DIR / "bin"
LICENSE_DIR = VENDOR_DIR / "licenses"

ARCHIVE_NAME = "ffmpeg-n9.1-55-g7b14643730-win64-lgpl-9.1.zip"

DOWNLOAD_URL = (
    "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
    "autobuild-2026-12-18-12-47/"
    + ARCHIVE_NAME
)

EXPECTED_ARCHIVE_SHA256 = (
    "42D667DF10405763DC32557D10DE7BE33FD04681EB531946474C0EDDFBCE3B55"
)

PACKAGE_ROOT = "ffmpeg-n9.1-55-g7b14643730-win64-lgpl-9.1"

EXPECTED_FILES = {
    f"{PACKAGE_ROOT}/bin/ffmpeg.exe": BIN_DIR / "ffmpeg.exe",
    f"{PACKAGE_ROOT}/bin/ffprobe.exe": BIN_DIR / "ffprobe.exe",
    f"{PACKAGE_ROOT}/LICENSE.txt": LICENSE_DIR / "LICENSE.txt",
}

EXPECTED_EXECUTABLE_VERSIONS = (
    "n9.1-55-g7b14643730-20261218",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def download_archive() -> bytes:
    print("Descargando FFmpeg verificado...")

    request = urllib.request.Request(
        DOWNLOAD_URL,
        headers={"User-Agent": "YT-Downloader-Build"},
    )

    with urllib.request.urlopen(request, timeout=120) as response:
        archive = response.read()

    actual_hash = sha256(archive)

    print(f"SHA-256 descargado: {actual_hash}")

    if actual_hash != EXPECTED_ARCHIVE_SHA256:
        raise RuntimeError(
            "El SHA-256 del archivo descargado no coincide. "
            "Se cancela la instalación."
        )

    print("Integridad del ZIP verificada.")
    return archive


def extract_verified_files(archive_data: bytes) -> dict[Path, bytes]:
    extracted: dict[Path, bytes] = {}

    with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
        available = set(archive.namelist())

        for archive_path in EXPECTED_FILES:
            if archive_path not in available:
                raise RuntimeError(
                    f"Falta un archivo requerido en el ZIP: {archive_path}"
                )

        for archive_path, destination in EXPECTED_FILES.items():
            data = archive.read(archive_path)

            if not data:
                raise RuntimeError(
                    f"El archivo extraído está vacío: {archive_path}"
                )

            extracted[destination] = data

    return extracted


def verify_executables() -> None:
    for executable in ("ffmpeg.exe", "ffprobe.exe"):
        path = BIN_DIR / executable

        if not path.is_file():
            raise RuntimeError(f"No se encuentra el ejecutable: {path}")

        result = subprocess.run(
            [str(path), "-version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )

        first_line = result.stdout.splitlines()[0]

        if not any(
            version in first_line
            for version in EXPECTED_EXECUTABLE_VERSIONS
        ):
            raise RuntimeError(
                f"Versión inesperada de {executable}: {first_line}"
            )

        print(f"Verificado: {first_line}")


def install_files(files: dict[Path, bytes]) -> None:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    LICENSE_DIR.mkdir(parents=True, exist_ok=True)

    temporary_files: list[tuple[Path, Path]] = []

    try:
        for destination, data in files.items():
            temporary = destination.with_name(
                destination.name + ".download.tmp"
            )

            temporary.write_bytes(data)
            temporary_files.append((temporary, destination))

        for temporary, destination in temporary_files:
            temporary.replace(destination)

    except Exception:
        for temporary, _ in temporary_files:
            temporary.unlink(missing_ok=True)
        raise


def main() -> int:
    try:
        archive = download_archive()
        files = extract_verified_files(archive)

        print("Instalando archivos verificados...")
        install_files(files)

        verify_executables()

        print()
        print("FFmpeg y FFprobe están preparados para PyInstaller.")
        print(f"Directorio: {BIN_DIR}")

        return 0

    except Exception as error:
        print()
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
