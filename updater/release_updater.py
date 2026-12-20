"""Authenticated GitHub Releases updater for YT Downloader.

The GitHub API is used only to discover release assets. Trust is established
by the embedded Ed25519 public key and the signed manifest, then by the
installer's signed SHA-256 and exact size.
"""
from __future__ import annotations

import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from updater.github_client import (
    API_URL,
    USER_AGENT,
    _create_ssl_context,
    _version_tuple,
)
from updater.secure_manifest import (
    APP_ID,
    MAX_INSTALLER_SIZE,
    SecureManifestError,
    verify_installer_file,
    verify_manifest_bytes,
)

MAX_API_SIZE = 1_000_000
MAX_SIGNATURE_SIZE = 4096
MANIFEST_NAME = "update-manifest.json"
SIGNATURE_NAME = "update-manifest.json.sig"


class ReleaseUpdateError(Exception):
    """An update release could not be authenticated or downloaded."""


def _https_github_url(value: Any) -> str:
    if not isinstance(value, str):
        raise ReleaseUpdateError("GitHub devolvió una URL no válida.")
    parsed = urlparse(value)
    if (parsed.scheme != "https" or parsed.hostname != "github.com"
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ReleaseUpdateError("GitHub devolvió una URL no autorizada.")
    return value


def _read_url(url: str, *, limit: int, timeout: int = 20) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(
            request,
            timeout=timeout,
            context=_create_ssl_context(),
        ) as response:
            final = urlparse(response.geturl())
            if final.scheme != "https" or final.hostname not in {
                "github.com", "api.github.com", "objects.githubusercontent.com",
                "release-assets.githubusercontent.com",
            }:
                raise ReleaseUpdateError("La descarga fue redirigida a un host no autorizado.")
            data = response.read(limit + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReleaseUpdateError(f"No se pudo descargar información de la Release: {exc}") from exc
    if len(data) > limit:
        raise ReleaseUpdateError("Un archivo de la Release supera el tamaño permitido.")
    return data


def _get_release_payload(timeout: int = 15) -> dict:
    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(
            request,
            timeout=timeout,
            context=_create_ssl_context(),
        ) as response:
            raw = response.read(MAX_API_SIZE + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ReleaseUpdateError(
                "No se encontró una Release pública. El repositorio privado no permite consultas anónimas."
            ) from exc
        if exc.code in (403, 429):
            raise ReleaseUpdateError("GitHub ha limitado temporalmente las consultas.") from exc
        raise ReleaseUpdateError(f"GitHub respondió con HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReleaseUpdateError(f"No se pudo conectar con GitHub: {exc}") from exc
    if len(raw) > MAX_API_SIZE:
        raise ReleaseUpdateError("La respuesta de GitHub supera el tamaño permitido.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseUpdateError("La respuesta de GitHub no contiene JSON válido.") from exc
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        raise ReleaseUpdateError("La Release no es válida o no es estable.")
    return payload


def fetch_verified_latest_release(current_version: str, timeout: int = 15) -> dict:
    """Fetch latest stable release and authenticate its signed manifest."""
    try:
        current_tuple = _version_tuple(current_version)
    except (TypeError, ValueError) as exc:
        raise ReleaseUpdateError("La versión instalada no es válida.") from exc

    payload = _get_release_payload(timeout=timeout)
    tag = payload.get("tag_name")
    try:
        release_version_tuple = _version_tuple(tag)
    except (TypeError, ValueError) as exc:
        raise ReleaseUpdateError("La Release tiene una etiqueta de versión inválida.") from exc

    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise ReleaseUpdateError("La Release no contiene una lista de assets válida.")

    indexed = {}
    for asset in assets:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str):
            indexed[asset["name"]] = asset

    try:
        manifest_asset = indexed[MANIFEST_NAME]
        signature_asset = indexed[SIGNATURE_NAME]
    except KeyError as exc:
        raise ReleaseUpdateError("La Release no contiene el manifiesto firmado y su firma.") from exc

    manifest_url = _https_github_url(manifest_asset.get("browser_download_url"))
    signature_url = _https_github_url(signature_asset.get("browser_download_url"))
    manifest_bytes = _read_url(manifest_url, limit=64 * 1024, timeout=timeout)
    signature_bytes = _read_url(signature_url, limit=MAX_SIGNATURE_SIZE, timeout=timeout)

    try:
        manifest = verify_manifest_bytes(manifest_bytes, signature_bytes)
    except SecureManifestError as exc:
        raise ReleaseUpdateError(f"No se pudo autenticar el manifiesto: {exc}") from exc

    release_url = _https_github_url(payload.get("html_url"))
    if manifest["release_url"] != release_url:
        raise ReleaseUpdateError("La URL de Release del manifiesto no coincide con GitHub.")
    if manifest["version"] != str(tag).strip().lstrip("vV"):
        raise ReleaseUpdateError("La versión del manifiesto no coincide con la etiqueta de GitHub.")

    installer = manifest["installer"]
    installer_asset = indexed.get(installer["name"])
    if not isinstance(installer_asset, dict):
        raise ReleaseUpdateError("El instalador firmado no está adjunto a esta Release.")
    asset_url = _https_github_url(installer_asset.get("browser_download_url"))
    try:
        asset_size = int(installer_asset.get("size"))
    except (TypeError, ValueError):
        raise ReleaseUpdateError("GitHub no proporciona un tamaño válido para el instalador.")
    if asset_url != installer["url"] or asset_size != installer["size"]:
        raise ReleaseUpdateError("Los datos del instalador no coinciden con el manifiesto firmado.")
    if not (1 <= installer["size"] <= MAX_INSTALLER_SIZE):
        raise ReleaseUpdateError("El tamaño del instalador está fuera de los límites permitidos.")

    return {
        "version": manifest["version"],
        "release_url": release_url,
        "body": str(payload.get("body") or ""),
        "is_newer": release_version_tuple > current_tuple,
        "installer": installer,
    }


def download_verified_installer(installer: dict, destination_dir: str | os.PathLike,
                                timeout: int = 60) -> Path:
    """Download installer to a temporary file and verify size + SHA-256."""
    if not isinstance(installer, dict):
        raise ReleaseUpdateError("Datos del instalador no válidos.")
    name = installer.get("name")
    url = _https_github_url(installer.get("url"))
    size = installer.get("size")
    digest = installer.get("sha256")
    if (not isinstance(name, str) or Path(name).name != name or not name.lower().endswith(".exe")
            or isinstance(size, bool) or not isinstance(size, int)
            or not (1 <= size <= MAX_INSTALLER_SIZE)):
        raise ReleaseUpdateError("Metadatos del instalador no válidos.")

    destination = Path(destination_dir)
    destination.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".ytdl-update-", suffix=".part", dir=destination)
    os.close(fd)
    temp_path = Path(temp_name)
    final_path = destination / name
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout,
                context=_create_ssl_context(),
            ) as response, temp_path.open("wb") as output:
                final = urlparse(response.geturl())
                if final.scheme != "https" or final.hostname not in {
                    "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"
                }:
                    raise ReleaseUpdateError("La descarga del instalador terminó en un host no autorizado.")
                total = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > size or total > MAX_INSTALLER_SIZE:
                        raise ReleaseUpdateError("El instalador descargado supera el tamaño firmado.")
                    output.write(chunk)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ReleaseUpdateError(f"No se pudo descargar el instalador: {exc}") from exc

        verify_installer_file(str(temp_path), digest, size)
        os.replace(temp_path, final_path)
        return final_path
    except SecureManifestError as exc:
        raise ReleaseUpdateError(str(exc)) from exc
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
