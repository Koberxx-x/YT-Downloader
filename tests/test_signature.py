
import base64
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from updater.signature import (
    ManifestSignatureError,
    PrivateKeyError,
    SignatureError,
    sign_manifest_file,
    verify_manifest_file,
)


class TestManifestSignatures(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        self.manifest = self.root / "manifest.json"
        self.signature = Path(str(self.manifest) + ".sig")
        self.private_key_path = self.root / "private.pem"

        self.manifest.write_text(
            '{"version":"4.5.1","channel":"stable"}',
            encoding="utf-8",
        )

        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key()

        private_data = self.private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.BestAvailableEncryption(
                b"test-password-123456"
            ),
        )

        self.private_key_path.write_bytes(private_data)

        public_data = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

        self.public_key_b64 = base64.b64encode(
            public_data
        ).decode("ascii")

        self.public_key_patch = patch(
            "updater.signature.PUBLIC_KEY_B64",
            self.public_key_b64,
        )
        self.public_key_patch.start()

    def tearDown(self):
        self.public_key_patch.stop()
        self.temp_dir.cleanup()

    def test_sign_and_verify_manifest(self):
        sign_manifest_file(
            self.manifest,
            self.private_key_path,
            password="test-password-123456",
        )

        self.assertTrue(self.signature.is_file())
        self.assertTrue(verify_manifest_file(self.manifest))

    def test_modified_manifest_is_rejected(self):
        sign_manifest_file(
            self.manifest,
            self.private_key_path,
            password="test-password-123456",
        )

        self.manifest.write_text(
            '{"version":"9.9.9","channel":"stable"}',
            encoding="utf-8",
        )

        with self.assertRaises(ManifestSignatureError):
            verify_manifest_file(self.manifest)

    def test_invalid_signature_is_rejected(self):
        sign_manifest_file(
            self.manifest,
            self.private_key_path,
            password="test-password-123456",
        )

        self.signature.write_text(
            base64.b64encode(b"x" * 64).decode("ascii"),
            encoding="ascii",
        )

        with self.assertRaises(ManifestSignatureError):
            verify_manifest_file(self.manifest)

    def test_missing_signature_is_rejected(self):
        with self.assertRaises(ManifestSignatureError):
            verify_manifest_file(self.manifest)

    def test_missing_manifest_is_rejected(self):
        missing = self.root / "missing.json"

        with self.assertRaises(ManifestSignatureError):
            verify_manifest_file(missing)

    def test_wrong_password_is_rejected(self):
        with self.assertRaises(PrivateKeyError):
            sign_manifest_file(
                self.manifest,
                self.private_key_path,
                password="incorrect-password",
            )

    def test_missing_private_key_is_rejected(self):
        with self.assertRaises(PrivateKeyError):
            sign_manifest_file(
                self.manifest,
                self.root / "missing.pem",
                password="test-password-123456",
            )

    def test_empty_manifest_is_rejected(self):
        self.manifest.write_bytes(b"")

        with self.assertRaises(SignatureError):
            sign_manifest_file(
                self.manifest,
                self.private_key_path,
                password="test-password-123456",
            )


if __name__ == "__main__":
    unittest.main()
