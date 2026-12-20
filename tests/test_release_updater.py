import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from updater.release_updater import (
    ReleaseUpdateError,
    fetch_verified_latest_release,
    download_verified_installer,
    _get_release_payload,
    _read_url,
    MANIFEST_NAME,
    SIGNATURE_NAME,
)


class ReleaseUpdaterTests(unittest.TestCase):
    def setUp(self):
        self.release_url = "https://github.com/Koberxx-x/YT-Downloader/releases/tag/v4.6.0"
        self.installer_url = "https://github.com/Koberxx-x/YT-Downloader/releases/download/v4.6.0/setup.exe"
        self.manifest = {
            "version": "4.6.0",
            "release_url": self.release_url,
            "installer": {
                "name": "setup.exe",
                "url": self.installer_url,
                "size": 12,
                "sha256": hashlib.sha256(b"hello world!").hexdigest(),
            },
        }
        self.payload = {
            "tag_name": "v4.6.0",
            "draft": False,
            "prerelease": False,
            "html_url": self.release_url,
            "body": "Release notes",
            "assets": [
                {"name": MANIFEST_NAME, "browser_download_url": "https://github.com/a/manifest", "size": 100},
                {"name": SIGNATURE_NAME, "browser_download_url": "https://github.com/a/signature", "size": 88},
                {"name": "setup.exe", "browser_download_url": self.installer_url, "size": 12},
            ],
        }

    @patch("updater.release_updater._read_url", side_effect=[b"signed manifest", b"signature"])
    @patch("updater.release_updater.verify_manifest_bytes")
    @patch("updater.release_updater._get_release_payload")
    def test_valid_release_is_authenticated(self, get_payload, verify, read_url):
        get_payload.return_value = self.payload
        verify.return_value = self.manifest
        result = fetch_verified_latest_release("4.5.0")
        self.assertTrue(result["is_newer"])
        self.assertEqual(result["version"], "4.6.0")
        self.assertEqual(result["installer"]["name"], "setup.exe")
        verify.assert_called_once_with(b"signed manifest", b"signature")

    @patch("updater.release_updater._read_url", side_effect=[b"manifest", b"signature"])
    @patch("updater.release_updater.verify_manifest_bytes")
    @patch("updater.release_updater._get_release_payload")
    def test_manifest_version_mismatch_rejected(self, get_payload, verify, _read):
        get_payload.return_value = self.payload
        verify.return_value = dict(self.manifest, version="4.6.1")
        with self.assertRaises(ReleaseUpdateError):
            fetch_verified_latest_release("4.5.0")

    @patch("updater.release_updater._read_url", side_effect=[b"manifest", b"signature"])
    @patch("updater.release_updater.verify_manifest_bytes")
    @patch("updater.release_updater._get_release_payload")
    def test_manifest_release_url_mismatch_rejected(self, get_payload, verify, _read):
        get_payload.return_value = self.payload
        verify.return_value = dict(self.manifest, release_url="https://github.com/attacker/release")
        with self.assertRaises(ReleaseUpdateError):
            fetch_verified_latest_release("4.5.0")

    @patch("updater.release_updater._read_url", side_effect=[b"manifest", b"signature"])
    @patch("updater.release_updater.verify_manifest_bytes")
    @patch("updater.release_updater._get_release_payload")
    def test_installer_asset_size_mismatch_rejected(self, get_payload, verify, _read):
        get_payload.return_value = self.payload
        verify.return_value = self.manifest
        payload = dict(self.payload)
        payload["assets"] = [dict(a) for a in self.payload["assets"]]
        payload["assets"][2]["size"] = 999
        get_payload.return_value = payload
        with self.assertRaises(ReleaseUpdateError):
            fetch_verified_latest_release("4.5.0")

    def test_get_release_payload_passes_ssl_context(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self, _size=-1):
                return json.dumps({
                    "tag_name": "v4.6.0",
                    "draft": False,
                    "prerelease": False,
                }).encode("utf-8")

        sentinel_context = object()
        with patch("updater.release_updater._create_ssl_context", return_value=sentinel_context), \
             patch("updater.release_updater.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            result = _get_release_payload()
        self.assertEqual(result["tag_name"], "v4.6.0")
        self.assertIs(urlopen.call_args.kwargs["context"], sentinel_context)

    def test_read_url_passes_ssl_context(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def geturl(self):
                return "https://github.com/a/manifest"
            def read(self, _size=-1):
                return b"manifest"

        sentinel_context = object()
        with patch("updater.release_updater._create_ssl_context", return_value=sentinel_context), \
             patch("updater.release_updater.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            result = _read_url("https://github.com/a/manifest", limit=1024)
        self.assertEqual(result, b"manifest")
        self.assertIs(urlopen.call_args.kwargs["context"], sentinel_context)

    def test_download_and_verify_installer(self):
        class FakeResponse:
            def __init__(self):
                self.data = b"hello world!"
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def geturl(self):
                return "https://objects.githubusercontent.com/download"
            def read(self, size=-1):
                if not self.data:
                    return b""
                chunk, self.data = self.data[:size], self.data[size:]
                return chunk

        sentinel_context = object()
        with tempfile.TemporaryDirectory() as tmp, \
             patch("updater.release_updater._create_ssl_context", return_value=sentinel_context), \
             patch("updater.release_updater.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            path = download_verified_installer(self.manifest["installer"], tmp)
            self.assertEqual(Path(path).read_bytes(), b"hello world!")
            self.assertEqual(Path(path).name, "setup.exe")
        self.assertIs(urlopen.call_args.kwargs["context"], sentinel_context)

    def test_download_hash_mismatch_rejected(self):
        class FakeResponse:
            def __init__(self):
                self.data = b"tampered data"
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def geturl(self):
                return "https://objects.githubusercontent.com/download"
            def read(self, size=-1):
                if not self.data:
                    return b""
                chunk, self.data = self.data[:size], self.data[size:]
                return chunk

        with tempfile.TemporaryDirectory() as tmp, patch(
            "updater.release_updater.urllib.request.urlopen", return_value=FakeResponse()
        ):
            with self.assertRaises(ReleaseUpdateError):
                download_verified_installer(self.manifest["installer"], tmp)
            self.assertEqual(list(Path(tmp).glob("*.exe")), [])


if __name__ == "__main__":
    unittest.main()
