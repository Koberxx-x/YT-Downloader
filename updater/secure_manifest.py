"""Strict verification and validation of signed update manifests."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from updater.github_client import _version_tuple
from updater.update_public_key import PUBLIC_KEY_B64


APP_ID = "Koberxx-x/YT-Downloader"
MAX_MANIFEST_SIZE = 64 * 1024
MAX_INSTALLER_SIZE = 1_500_000_000


class SecureManifestError(Exception):
    """The signed update manifest is missing, invalid or untrusted."""


def _github_release_url(value: object, *, allow_objects: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        raise SecureManifestError("URL no válida en el manifiesto.")
    parsed = urlparse(value)
    allowed_hosts = {"github.com"}
    if allow_objects:
        allowed_hosts.add("objects.githubusercontent.com")
    if (parsed.scheme != "https" or parsed.hostname not in allowed_hosts
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 443)):
        raise SecureManifestError("El manifiesto contiene una URL no autorizada.")
    return value


def verify_manifest_bytes(manifest_bytes: bytes, signature_b64: bytes) -> dict:
    """Verify Ed25519 over exact manifest bytes, then validate its schema."""
    if not isinstance(manifest_bytes, bytes) or not manifest_bytes:
        raise SecureManifestError("El manifiesto está vacío o no es válido.")
    if len(manifest_bytes) > MAX_MANIFEST_SIZE:
        raise SecureManifestError("El manifiesto supera el tamaño permitido.")
    if not isinstance(signature_b64, bytes) or not signature_b64.strip():
        raise SecureManifestError("Falta la firma del manifiesto.")

    try:
        signature = base64.b64decode(signature_b64.strip(), validate=True)
        public_raw = base64.b64decode(PUBLIC_KEY_B64, validate=True)
        if len(signature) != 64 or len(public_raw) != 32:
            raise ValueError("Longitud criptográfica incorrecta.")
        public_key = Ed25519PublicKey.from_public_bytes(public_raw)
        public_key.verify(signature, manifest_bytes)
    except (ValueError, binascii.Error, InvalidSignature, TypeError) as exc:
        raise SecureManifestError("La firma del manifiesto no es válida.") from exc

    try:
        data = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SecureManifestError("El manifiesto firmado no contiene JSON válido.") from exc

    if not isinstance(data, dict):
        raise SecureManifestError("La estructura del manifiesto no es válida.")
    if data.get("schema_version") != 1:
        raise SecureManifestError("Versión de esquema del manifiesto no compatible.")
    if data.get("app_id") != APP_ID:
        raise SecureManifestError("El manifiesto no pertenece a YT Downloader.")
    if data.get("channel") != "stable":
        raise SecureManifestError("El canal del manifiesto no es estable.")

    version = data.get("version")
    try:
        _version_tuple(version)
    except (TypeError, ValueError) as exc:
        raise SecureManifestError("Versión de aplicación no válida.") from exc

    release_url = _github_release_url(data.get("release_url"))
    installer = data.get("installer")
    if not isinstance(installer, dict):
        raise SecureManifestError("Faltan los datos del instalador.")

    name = installer.get("name")
    if not isinstance(name, str) or not name.lower().endswith(".exe") or len(name) > 180:
        raise SecureManifestError("Nombre de instalador no válido.")
    if "/" in name or "\\" in name or name in {".", ".."}:
        raise SecureManifestError("Nombre de instalador no válido.")

    url = _github_release_url(installer.get("url"), allow_objects=True)
    digest = installer.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise SecureManifestError("SHA-256 del instalador no válido.")
    size = installer.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or not (1 <= size <= MAX_INSTALLER_SIZE):
        raise SecureManifestError("Tamaño del instalador no válido.")

    return {
        "schema_version": 1,
        "app_id": APP_ID,
        "version": str(version).strip().lstrip("vV"),
        "channel": "stable",
        "release_url": release_url,
        "installer": {
            "name": name,
            "url": url,
            "size": size,
            "sha256": digest.lower(),
        },
    }


def verify_installer_file(installer_path: str, expected_sha256: str, expected_size: int) -> bool:
    """Verify downloaded installer size and SHA-256 before execution."""
    from pathlib import Path

    path = Path(installer_path)
    if not path.is_file():
        raise SecureManifestError("No se encuentra el instalador descargado.")
    if path.stat().st_size != expected_size:
        raise SecureManifestError("El tamaño del instalador no coincide con el manifiesto.")
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise SecureManifestError("No se pudo leer el instalador descargado.") from exc
    if digest.hexdigest() != expected_sha256.lower():
        raise SecureManifestError("La comprobación SHA-256 del instalador ha fallado.")
    return True
