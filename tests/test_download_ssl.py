"""Download/release SSL context uses verified platform roots plus Requests CA."""

import ssl
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.download_util import create_download_ssl_context


class DownloadSslContextTests(unittest.TestCase):
    def test_context_verifies_against_platform_and_requests_roots(self):
        context = create_download_ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertTrue(context.get_ca_certs())

    def test_context_is_request_local(self):
        self.assertIsNot(create_download_ssl_context(), create_download_ssl_context())


if __name__ == "__main__":
    unittest.main(verbosity=2)
