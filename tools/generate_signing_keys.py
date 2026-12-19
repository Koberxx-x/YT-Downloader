
from __future__ import annotations

import base64
import getpass
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main():
    print("=" * 55)
    print(" YT DOWNLOADER - GENERADOR DE CLAVES ED25519")
    print("=" * 55)

    default_dir = (
        Path.home()
        / "Documents"
        / "YTDownloaderSigning"
    )

    print("\nLas claves se guardarán fuera del repositorio.")
    print(f"Directorio recomendado: {default_dir}")

    custom = input(
        "\nDirectorio alternativo (Enter para usar el recomendado): "
    ).strip()

    output_dir = Path(custom).expanduser() if custom else default_dir
    output_dir = output_dir.resolve()

    output_dir.mkdir(parents=True, exist_ok=True)

    private_path = output_dir / "update_private_key.pem"
    public_path = output_dir / "update_public_key.py"

    if private_path.exists() or public_path.exists():
        print("\nERROR: Ya existen archivos de claves en ese directorio.")
        print("No se sobrescribirá ninguna clave.")
        return

    password = getpass.getpass("\nIntroduce una contraseña robusta: ")

    if len(password) < 16:
        print("ERROR: Utiliza una contraseña de al menos 16 caracteres.")
        return

    confirmation = getpass.getpass("Repite la contraseña: ")

    if password != confirmation:
        print("ERROR: Las contraseñas no coinciden.")
        return

    print("\nGenerando par de claves...")

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(
            password.encode("utf-8")
        ),
    )

    public_raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    public_b64 = base64.b64encode(public_raw).decode("ascii")

    # Verify that both keys belong to the same pair.
    challenge = b"YT Downloader Ed25519 key-pair verification"
    signature = private_key.sign(challenge)
    public_key.verify(signature, challenge)

    private_path.write_bytes(private_pem)

    public_module = (
        '"""Public Ed25519 key for YT Downloader update verification."""\n\n'
        f'PUBLIC_KEY_B64 = "{public_b64}"\n'
    )

    public_path.write_text(
        public_module,
        encoding="utf-8",
    )

    print("\n" + "=" * 55)
    print(" CLAVES GENERADAS Y VERIFICADAS")
    print("=" * 55)

    print(f"\nClave privada cifrada:\n{private_path}")
    print(f"\nClave pública:\n{public_path}")

    print("\nIMPORTANTE:")
    print("- No subas nunca la clave privada a GitHub.")
    print("- No incluyas la clave privada en el instalador.")
    print("- Guarda una copia de seguridad cifrada y desconectada.")
    print("- No pierdas la contraseña.")
    print("- La clave pública sí puede incorporarse al proyecto.")

    print("\nLa clave privada está cifrada con contraseña.")
    print("La pareja de claves ha superado la prueba de verificación.")


if __name__ == "__main__":
    main()
