
"""Ed25519 signing and verification for YT Downloader update manifests.

The private key must remain outside the repository and installer.
The public key is embedded in updater.update_public_key.
"""

from __future__ import annotations

import base64
import binascii
import getpass
from pathlib import Path
from typing import Optional, Union

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from updater.update_public_key import PUBLIC_KEY_B64


PathLike = Union[str, Path]


class SignatureError(Exception):
    """Base exception for manifest signature operations."""


class PrivateKeyError(SignatureError):
    """Raised when the private key cannot be loaded or used."""


class ManifestSignatureError(SignatureError):
    """Raised when a manifest signature is missing, malformed or invalid."""


def _load_private_key(
    private_key_path: PathLike,
    password: Optional[str] = None,
) -> Ed25519PrivateKey:
    """Load an encrypted Ed25519 private key from a PEM file."""

    path = Path(private_key_path)

    if not path.is_file():
        raise PrivateKeyError(f"No se encuentra la clave privada: {path}")

    if password is None:
        password = getpass.getpass("Contraseña de la clave privada: ")

    if not password:
        raise PrivateKeyError("La contraseña no puede estar vacía.")

    try:
        key_data = path.read_bytes()

        private_key = serialization.load_pem_private_key(
            key_data,
            password=password.encode("utf-8"),
        )

    except (OSError, ValueError, TypeError) as exc:
        raise PrivateKeyError(
            "No se pudo cargar la clave privada. "
            "Comprueba la contraseña y el archivo."
        ) from exc

    if not isinstance(private_key, Ed25519PrivateKey):
        raise PrivateKeyError(
            "La clave privada no es una clave Ed25519."
        )

    return private_key


def _load_public_key() -> Ed25519PublicKey:
    """Load the embedded Ed25519 public key."""

    try:
        raw_key = base64.b64decode(
            PUBLIC_KEY_B64,
            validate=True,
        )

        if len(raw_key) != 32:
            raise ValueError("Longitud de clave pública incorrecta.")

        return Ed25519PublicKey.from_public_bytes(raw_key)

    except (ValueError, binascii.Error, TypeError) as exc:
        raise ManifestSignatureError(
            "La clave pública integrada no es válida."
        ) from exc


def sign_manifest_file(
    manifest_path: PathLike,
    private_key_path: PathLike,
    signature_path: Optional[PathLike] = None,
    password: Optional[str] = None,
) -> Path:
    """Sign the exact bytes of a manifest and write a Base64 .sig file.

    By default, the signature is written to:
        manifest.json.sig

    The manifest is never modified.
    """

    manifest = Path(manifest_path)

    if not manifest.is_file():
        raise SignatureError(
            f"No se encuentra el manifiesto: {manifest}"
        )

    if signature_path is None:
        signature = Path(str(manifest) + ".sig")
    else:
        signature = Path(signature_path)

    try:
        manifest_bytes = manifest.read_bytes()
    except OSError as exc:
        raise SignatureError(
            f"No se pudo leer el manifiesto: {manifest}"
        ) from exc

    if not manifest_bytes:
        raise SignatureError("El manifiesto está vacío.")

    private_key = _load_private_key(
        private_key_path=private_key_path,
        password=password,
    )

    try:
        signature_bytes = private_key.sign(manifest_bytes)
        encoded_signature = (
            base64.b64encode(signature_bytes) + b"\n"
        )

        signature.parent.mkdir(parents=True, exist_ok=True)

        temporary_signature = signature.with_name(
            signature.name + ".tmp"
        )

        temporary_signature.write_bytes(encoded_signature)
        temporary_signature.replace(signature)

    except OSError as exc:
        raise SignatureError(
            f"No se pudo escribir la firma: {signature}"
        ) from exc

    return signature


def verify_manifest_file(
    manifest_path: PathLike,
    signature_path: Optional[PathLike] = None,
) -> bool:
    """Verify a manifest using the embedded public key.

    Returns True only when the signature is valid.
    Raises ManifestSignatureError for missing, malformed or invalid
    signatures. Returns no success for partially verified content.
    """

    manifest = Path(manifest_path)

    if signature_path is None:
        signature = Path(str(manifest) + ".sig")
    else:
        signature = Path(signature_path)

    if not manifest.is_file():
        raise ManifestSignatureError(
            f"No se encuentra el manifiesto: {manifest}"
        )

    if not signature.is_file():
        raise ManifestSignatureError(
            f"No se encuentra la firma: {signature}"
        )

    try:
        manifest_bytes = manifest.read_bytes()
        encoded_signature = signature.read_bytes().strip()
    except OSError as exc:
        raise ManifestSignatureError(
            "No se pudieron leer el manifiesto o su firma."
        ) from exc

    if not manifest_bytes:
        raise ManifestSignatureError("El manifiesto está vacío.")

    if not encoded_signature:
        raise ManifestSignatureError("El archivo de firma está vacío.")

    try:
        signature_bytes = base64.b64decode(
            encoded_signature,
            validate=True,
        )
    except (ValueError, binascii.Error) as exc:
        raise ManifestSignatureError(
            "El archivo de firma no contiene Base64 válido."
        ) from exc

    if len(signature_bytes) != 64:
        raise ManifestSignatureError(
            "La firma Ed25519 tiene una longitud incorrecta."
        )

    public_key = _load_public_key()

    try:
        public_key.verify(signature_bytes, manifest_bytes)
    except InvalidSignature as exc:
        raise ManifestSignatureError(
            "Firma inválida: el manifiesto ha sido modificado "
            "o no ha sido firmado por la clave autorizada."
        ) from exc

    return True
