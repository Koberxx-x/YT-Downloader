
"""Create and sign a YT Downloader update manifest.

The encrypted private key stays on the developer's computer.
The script never uploads or copies the private key.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

from pathlib import Path
from urllib.parse import urlparse

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from updater.secure_manifest import APP_ID
from updater.signature import sign_manifest_file


def validate_github_url(value: str) -> str:
    parsed = urlparse(value)

    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError("La URL debe pertenecer a https://github.com.")

    return value


def calculate_sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera y firma el manifiesto de actualización."
    )

    parser.add_argument("--version", required=True)
    parser.add_argument("--installer", required=True)
    parser.add_argument("--installer-url", required=True)
    parser.add_argument("--release-url", required=True)
    parser.add_argument(
        "--private-key",
        default=str(
            Path.home()
            / "Documents"
            / "YTDownloaderSigning"
            / "update_private_key.pem"
        ),
    )
    parser.add_argument(
        "--output",
        default="release-manifest",
    )

    args = parser.parse_args()

    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("La versión debe tener formato X.Y.Z.")

    installer = Path(args.installer).resolve()

    if not installer.is_file():
        parser.error(f"No existe el instalador: {installer}")

    try:
        installer_url = validate_github_url(args.installer_url)
        release_url = validate_github_url(args.release_url)
    except ValueError as exc:
        parser.error(str(exc))

    size = installer.stat().st_size

    if size < 1 or size > 1_500_000_000:
        parser.error("El tamaño del instalador está fuera del límite permitido.")

    manifest = {
        "schema_version": 1,
        "app_id": APP_ID,
        "version": args.version,
        "channel": "stable",
        "release_url": release_url,
        "installer": {
            "name": installer.name,
            "url": installer_url,
            "size": size,
            "sha256": calculate_sha256(installer),
        },
    }

    output_dir = Path(args.output).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = output_dir / "update-manifest.json"

    if manifest_path.exists() or Path(str(manifest_path) + ".sig").exists():
        parser.error(
            "Ya existe un manifiesto o una firma en el destino. "
            "Utiliza otra carpeta para evitar sobrescribirlos."
        )

    manifest_bytes = (
        json.dumps(
            manifest,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ) + "\n"
    ).encode("utf-8")

    manifest_path.write_bytes(manifest_bytes)

    try:
        signature_path = sign_manifest_file(
            manifest_path=manifest_path,
            private_key_path=args.private_key,
        )
    except Exception:
        manifest_path.unlink(missing_ok=True)
        raise

    print("\nMANIFIESTO GENERADO Y FIRMADO")
    print(f"Versión:       {args.version}")
    print(f"Instalador:    {installer.name}")
    print(f"Tamaño:        {size:,} bytes")
    print(f"SHA-256:       {manifest['installer']['sha256']}")
    print(f"Manifiesto:    {manifest_path}")
    print(f"Firma:         {signature_path}")
    print("\nNo publiques ningún archivo de clave privada.")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
