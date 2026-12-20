
import json
import ssl
import unittest
import urllib.error

from unittest.mock import patch, MagicMock

from updater.github_client import (
    fetch_latest_release,
    _version_tuple,
    _create_ssl_context,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubNetworkError,
    GitHubResponseError,
)


def make_response(payload, status=200):
    response = MagicMock()
    response.status = status
    response.read.return_value = json.dumps(payload).encode("utf-8")
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    return response


def make_release(
    tag="v4.6.0",
    draft=False,
    prerelease=False,
    assets=None,
):
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "body": "Release de prueba",
        "html_url": "https://github.com/Koberxx-x/YT-Downloader/releases/tag/v4.6.0",
        "assets": assets or [],
    }


class VersionTests(unittest.TestCase):

    def test_version_comparison(self):
        self.assertGreater(
            _version_tuple("4.6.0"),
            _version_tuple("4.5.0"),
        )

    def test_equal_versions(self):
        self.assertEqual(
            _version_tuple("4.5"),
            _version_tuple("4.5.0"),
        )

    def test_version_with_v_prefix(self):
        self.assertEqual(
            _version_tuple("v4.5.0"),
            _version_tuple("4.5.0"),
        )

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            _version_tuple("version-invalid")


class SSLContextTests(unittest.TestCase):

    def test_ssl_context_requires_valid_certificates(self):
        context = _create_ssl_context()

        self.assertEqual(
            context.verify_mode,
            ssl.CERT_REQUIRED,
        )

        self.assertTrue(context.check_hostname)

    @patch("updater.github_client.certifi.where")
    @patch("updater.github_client.ssl.create_default_context")
    def test_certifi_bundle_is_added_to_system_context(
        self,
        mock_create_context,
        mock_certifi_where,
    ):
        mock_context = MagicMock()
        mock_certifi_where.return_value = "certifi-ca-bundle.pem"
        mock_create_context.return_value = mock_context

        result = _create_ssl_context()

        mock_create_context.assert_called_once_with()

        mock_context.load_verify_locations.assert_called_once_with(
            cafile="certifi-ca-bundle.pem"
        )

        self.assertIs(result, mock_context)


class GitHubReleaseTests(unittest.TestCase):

    @patch("updater.github_client.urllib.request.urlopen")
    @patch("updater.github_client._create_ssl_context")
    def test_request_uses_ssl_context(
        self,
        mock_ssl_context,
        mock_urlopen,
    ):
        expected_context = MagicMock()
        mock_ssl_context.return_value = expected_context

        mock_urlopen.return_value = make_response(
            make_release()
        )

        result = fetch_latest_release("4.5.0")

        self.assertTrue(result["is_newer"])

        mock_urlopen.assert_called_once()

        _, kwargs = mock_urlopen.call_args

        self.assertIs(
            kwargs.get("context"),
            expected_context,
        )

        self.assertEqual(kwargs.get("timeout"), 12)

    @patch("updater.github_client.urllib.request.urlopen")
    @patch("updater.github_client._create_ssl_context")
    def test_certificate_verification_failure_is_rejected(
        self,
        mock_ssl_context,
        mock_urlopen,
    ):
        mock_ssl_context.return_value = MagicMock()

        certificate_error = ssl.SSLCertVerificationError(
            "certificate verify failed"
        )

        mock_urlopen.side_effect = urllib.error.URLError(
            certificate_error
        )

        with self.assertRaises(GitHubNetworkError):
            fetch_latest_release("4.5.0")

        mock_urlopen.assert_called_once()

        _, kwargs = mock_urlopen.call_args

        self.assertIsNotNone(kwargs.get("context"))

    @patch("updater.github_client.urllib.request.urlopen")
    def test_new_release_available(self, mock_urlopen):
        mock_urlopen.return_value = make_response(
            make_release()
        )

        result = fetch_latest_release("4.5.0")

        self.assertTrue(result["is_newer"])
        self.assertEqual(result["version"], "4.6.0")
        self.assertEqual(result["body"], "Release de prueba")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_no_new_release(self, mock_urlopen):
        mock_urlopen.return_value = make_response(
            make_release(tag="v4.5.0")
        )

        result = fetch_latest_release("4.5.0")

        self.assertFalse(result["is_newer"])

    @patch("updater.github_client.urllib.request.urlopen")
    def test_draft_release_rejected(self, mock_urlopen):
        mock_urlopen.return_value = make_response(
            make_release(draft=True)
        )

        with self.assertRaises(GitHubResponseError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_prerelease_rejected(self, mock_urlopen):
        mock_urlopen.return_value = make_response(
            make_release(prerelease=True)
        )

        with self.assertRaises(GitHubResponseError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_invalid_json_rejected(self, mock_urlopen):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b"invalid json"
        response.__enter__.return_value = response
        response.__exit__.return_value = False

        mock_urlopen.return_value = response

        with self.assertRaises(GitHubResponseError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_invalid_payload_rejected(self, mock_urlopen):
        mock_urlopen.return_value = make_response(["invalid"])

        with self.assertRaises(GitHubResponseError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_missing_tag_rejected(self, mock_urlopen):
        mock_urlopen.return_value = make_response({
            "draft": False,
            "prerelease": False,
            "assets": [],
        })

        with self.assertRaises(GitHubResponseError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_only_valid_exe_assets_are_returned(self, mock_urlopen):
        mock_urlopen.return_value = make_response(
            make_release(
                assets=[
                    {
                        "name": "YTDownloaderSetup.exe",
                        "browser_download_url":
                            "https://github.com/Koberxx-x/YT-Downloader/releases/download/v4.6.0/YTDownloaderSetup.exe",
                        "size": 1000,
                    },
                    {
                        "name": "malicious.exe",
                        "browser_download_url":
                            "https://example.com/malicious.exe",
                        "size": 1000,
                    },
                    {
                        "name": "source.zip",
                        "browser_download_url":
                            "https://github.com/Koberxx-x/YT-Downloader/releases/download/v4.6.0/source.zip",
                        "size": 1000,
                    },
                ]
            )
        )

        result = fetch_latest_release("4.5.0")

        self.assertEqual(len(result["assets"]), 1)
        self.assertEqual(
            result["assets"][0]["name"],
            "YTDownloaderSetup.exe",
        )

    @patch("updater.github_client.urllib.request.urlopen")
    def test_http_404(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.github.com",
            404,
            "Not Found",
            {},
            None,
        )

        with self.assertRaises(GitHubNotFoundError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_http_403(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.github.com",
            403,
            "Forbidden",
            {},
            None,
        )

        with self.assertRaises(GitHubRateLimitError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_http_429(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.github.com",
            429,
            "Too Many Requests",
            {},
            None,
        )

        with self.assertRaises(GitHubRateLimitError):
            fetch_latest_release("4.5.0")

    @patch("updater.github_client.urllib.request.urlopen")
    def test_network_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError(
            "Connection unavailable"
        )

        with self.assertRaises(GitHubNetworkError):
            fetch_latest_release("4.5.0")

    def test_invalid_installed_version(self):
        with self.assertRaises(ValueError):
            fetch_latest_release("invalid")

    def test_invalid_timeout(self):
        with self.assertRaises(ValueError):
            fetch_latest_release("4.5.0", timeout=0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
