import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from updater.secure_manifest import (
    APP_ID,
    SecureManifestError,
    verify_installer_file,
    verify_manifest_bytes,
)


class SecureManifestTests(unittest.TestCase):
    def setUp(self):
        self.private_key = Ed25519PrivateKey.generate()
        public_raw = self.private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self.public_b64 = base64.b64encode(public_raw).decode("ascii")
        self.patch = patch("updater.secure_manifest.PUBLIC_KEY_B64", self.public_b64)
        self.patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.installer_bytes = b"test installer bytes"
        self.manifest = {
            "schema_version": 1,
            "app_id": APP_ID,
            "version": "4.6.0",
            "channel": "stable",
            "release_url": "https://github.com/Koberxx-x/YT-Downloader/releases/tag/v4.6.0",
            "installer": {
                "name": "YTDownloader-Setup-4.6.0.exe",
                "url": "https://github.com/Koberxx-x/YT-Downloader/releases/download/v4.6.0/YTDownloader-Setup-4.6.0.exe",
                "size": len(self.installer_bytes),
                "sha256": hashlib.sha256(self.installer_bytes).hexdigest(),
            },
        }

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def signed(self, data=None):
        raw = json.dumps(data or self.manifest, separators=(",", ":")).encode("utf-8")
        sig = base64.b64encode(self.private_key.sign(raw))
        return raw, sig

    def test_valid_signed_manifest(self):
        raw, sig = self.signed()
        result = verify_manifest_bytes(raw, sig)
        self.assertEqual(result["version"], "4.6.0")
        self.assertEqual(result["installer"]["sha256"], self.manifest["installer"]["sha256"])

    def test_tampered_manifest_rejected(self):
        raw, sig = self.signed()
        with self.assertRaises(SecureManifestError):
            verify_manifest_bytes(raw + b" ", sig)

    def test_wrong_signature_rejected(self):
        raw, _ = self.signed()
        other = Ed25519PrivateKey.generate()
        sig = base64.b64encode(other.sign(raw))
        with self.assertRaises(SecureManifestError):
            verify_manifest_bytes(raw, sig)

    def test_wrong_app_rejected(self):
        data = dict(self.manifest, app_id="Other/App")
        raw, sig = self.signed(data)
        with self.assertRaises(SecureManifestError):
            verify_manifest_bytes(raw, sig)

    def test_non_github_installer_url_rejected(self):
        data = json.loads(json.dumps(self.manifest))
        data["installer"]["url"] = "https://evil.example/installer.exe"
        raw, sig = self.signed(data)
        with self.assertRaises(SecureManifestError):
            verify_manifest_bytes(raw, sig)

    def test_invalid_sha256_rejected(self):
        data = json.loads(json.dumps(self.manifest))
        data["installer"]["sha256"] = "not-a-hash"
        raw, sig = self.signed(data)
        with self.assertRaises(SecureManifestError):
            verify_manifest_bytes(raw, sig)

    def test_valid_installer_hash(self):
        path = self.root / "setup.exe"
        path.write_bytes(self.installer_bytes)
        digest = hashlib.sha256(self.installer_bytes).hexdigest()
        self.assertTrue(verify_installer_file(str(path), digest, len(self.installer_bytes)))

    def test_installer_hash_mismatch_rejected(self):
        path = self.root / "setup.exe"
        path.write_bytes(self.installer_bytes + b"tampered")
        digest = hashlib.sha256(self.installer_bytes).hexdigest()
        with self.assertRaises(SecureManifestError):
            verify_installer_file(str(path), digest, len(self.installer_bytes))

    def test_installer_size_mismatch_rejected(self):
        path = self.root / "setup.exe"
        path.write_bytes(self.installer_bytes)
        digest = hashlib.sha256(self.installer_bytes).hexdigest()
        with self.assertRaises(SecureManifestError):
            verify_installer_file(str(path), digest, len(self.installer_bytes) + 1)


if __name__ == "__main__":
    unittest.main()
