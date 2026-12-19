"""Simulate direct-route failures without a network or a live Actions summary."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from ipaddress import IPv4Address
import os
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import Mock, patch

import check_direct as direct


PRIMARY = IPv4Address("192.0.2.1")
BACKUP = PRIMARY + 1
DETAIL = "synthetic-private-error-detail"


class PublicMetadataTests(unittest.TestCase):
    def test_public_endpoints_reject_redirects_and_unrelated_json(self):
        for path in (direct.OAUTH, direct.FIREBASE):
            for status, payload in [(302, b""), (200, b'{"keys":[]}'), (200, b"x" * 65537)]:
                with self.subTest(path=path, status=status, size=len(payload)):
                    tls = Mock()
                    tls.makefile.return_value = BytesIO(
                        f"HTTP/1.1 {status} Reply\r\nLocation: https://example.invalid/\r\n"
                        f"Content-Length: {len(payload)}\r\n\r\n".encode() + payload)
                    with self.assertRaises((TypeError, ValueError, AttributeError)):
                        direct.verify_public_keys(tls, path)
                    tls.sendall.assert_called_once()
                    request = tls.sendall.call_args.args[0]
                    self.assertTrue(request.startswith(f"GET {path} HTTP/1.1\r\n".encode()))
                    self.assertNotIn(b"authorization", request.lower())

    def test_corrupted_exclusion_list_fails_closed(self):
        owned = {"prefixes": [{"ipv4Prefix": "192.0.2.0/24"}]}
        broken = {"prefixes": [{"ipv4Prefix": "198.51.100.0/24"}, {"invalid": "192.0.2.0/24"}]}
        with self.assertRaises(ValueError):
            direct.service_address(PRIMARY, owned, broken)


class DirectMonitorTests(unittest.TestCase):
    def setUp(self):
        self.summary = Path(self.enterContext(tempfile.TemporaryDirectory())) / "summary.md"
        self.enterContext(patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(self.summary)))
        self.enterContext(patch.object(direct, "route", return_value=PRIMARY))
        self.enterContext(patch.object(direct, "STANDBY", BACKUP))
        self.sleep = self.enterContext(patch.object(direct.time, "sleep"))
        self.ranges = {"goog": "192.0.2.0/24", "cloud": "198.51.100.0/24"}
        self.lists = self.enterContext(patch.object(direct, "address_list"))
        self.lists.side_effect = lambda ctx, name: {"prefixes": [{"ipv4Prefix": self.ranges[name]}]}
        self.calls = Counter()

    def run_check(self, expected, failures=None):
        def probe(address, ctx):
            self.calls[address] += 1
            errors = (failures or {}).get(address, ())
            if self.calls[address] <= len(errors):
                raise errors[self.calls[address] - 1](DETAIL)

        output = StringIO()
        with patch.object(direct, "probe", probe), redirect_stdout(output), redirect_stderr(output):
            self.assertIs(direct.monitor(), expected)
        summary = self.summary.read_text(encoding="utf-8")
        self.assertTrue(summary.strip())
        self.assertNotIn(DETAIL, output.getvalue() + summary)
        return summary

    def test_primary_recovers_without_rechecking_healthy_backup(self):
        summary = self.run_check(True, {PRIMARY: [TimeoutError, ConnectionResetError]})
        self.assertEqual(self.calls, {PRIMARY: 3, BACKUP: 1})
        self.assertEqual(self.sleep.call_count, 2)
        self.assertIn("主备公开检查通过", summary)
        self.assertNotIn("主地址异常", summary)

    def test_range_timeouts_do_not_spend_primary_retry_budget(self):
        healthy = self.lists.side_effect
        self.lists.side_effect = [TimeoutError(DETAIL), TimeoutError(DETAIL),
                                  healthy(None, "goog"), healthy(None, "cloud")]
        self.run_check(True, {PRIMARY: [TimeoutError, TimeoutError]})
        self.assertEqual(self.calls, {PRIMARY: 3, BACKUP: 1})

    def test_backup_outage_still_alerts(self):
        summary = self.run_check(False, {BACKUP: [TimeoutError] * 3})
        self.assertEqual(self.calls, {PRIMARY: 1, BACKUP: 3})
        self.assertIn("仅备用异常", summary)
        self.assertIn("继续使用", summary)

    def test_invalid_certificate_is_terminal_only_for_affected_route(self):
        summary = self.run_check(False, {PRIMARY: [ssl.SSLCertVerificationError]})
        self.assertEqual(self.calls, {PRIMARY: 1, BACKUP: 1})
        self.sleep.assert_not_called()
        self.assertIn("主地址异常", summary)
        self.assertIn("原机双网验收", summary)

    def test_do_not_suggest_switching_when_both_fail(self):
        summary = self.run_check(False, {PRIMARY: [ValueError], BACKUP: [TimeoutError] * 3})
        self.assertIn("主备均需复核", summary)
        self.assertNotIn("仅备用异常", summary)
        self.assertEqual(self.calls, {PRIMARY: 1, BACKUP: 3})

    def test_customer_owned_address_never_contacted(self):
        self.ranges["cloud"] = f"{BACKUP}/32"
        self.run_check(False)
        self.assertEqual(self.calls, {PRIMARY: 1})
        self.sleep.assert_not_called()

    def test_missing_ranges_prevent_all_probes(self):
        self.lists.side_effect = TimeoutError(DETAIL)
        summary = self.run_check(False)
        self.assertIn("清单未核实", summary)
        self.assertNotIn("主地址异常", summary)
        self.assertFalse(self.calls)

    def test_duplicate_candidate_is_not_redundancy(self):
        with patch.object(direct, "STANDBY", PRIMARY):
            self.run_check(False)
        self.assertFalse(self.calls)
