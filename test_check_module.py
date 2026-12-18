"""Offline checks for the original author's Shadowrocket rule monitor."""
from contextlib import redirect_stdout
from ipaddress import IPv4Address
from io import StringIO
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import check_direct
import check_module as monitor
import pipeline


RULES = b"""#!arguments=ip:1.1.1.1
[Host]
a.example = {{{ip}}}
[Rule]
DOMAIN,a.example,DIRECT
DOMAIN-SUFFIX,example,PROXY
[URL Rewrite]
^https://a.example/ https://b.example/ 302
[MITM]
hostname = %APPEND% a.example
"""


class DirectChecks(unittest.TestCase):
    @patch("check_direct.socket.create_connection")
    @patch("check_direct.http.client.HTTPSConnection")
    def test_address_list_redirect_or_invalid_certificate_stops_before_service_probe(self, connection, probe):
        stream = connection.return_value.getresponse
        stream.return_value.__enter__.return_value.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            check_direct.main()
        connection.assert_called_once()
        self.assertEqual(connection.call_args.args[0], "www.gstatic.com")
        self.assertEqual(len(connection.call_args.kwargs["context"].get_ca_certs()), 4)
        connection.reset_mock()
        stream.side_effect = ssl.SSLCertVerificationError("untrusted")
        with self.assertRaises(ssl.SSLCertVerificationError):
            check_direct.main()
        connection.assert_called_once()
        probe.assert_not_called()

    def test_public_route_rejects_wildcards_split_destinations_and_customer_ranges(self):
        address = IPv4Address("74.125.140.95")
        raw = Path(check_direct.__file__).with_name(check_direct.COMPAT_PROFILE).read_bytes()
        self.assertEqual(check_direct.route(raw), address)
        for bad in (raw.replace(b"www.googleapis.com =", b"*.googleapis.com ="),
                    raw.replace(str(address).encode(), b"127.0.0.1"),
                    raw.replace(str(address).encode(), b"1.1.1.1", 1)):
            with self.assertRaises(ValueError):
                check_direct.route(bad)
        owned = {"prefixes": [{"ipv4Prefix": "74.125.0.0/16"}]}
        other = {"prefixes": [{"ipv4Prefix": "192.0.2.0/24"}]}
        rental = {"prefixes": [{"ipv4Prefix": "74.125.140.0/24"}]}
        self.assertTrue(check_direct.service_address(address, owned, other))
        self.assertFalse(check_direct.service_address(address, owned, rental))
        self.assertFalse(check_direct.service_address(address, other, other))
        with self.assertRaises(ValueError):
            check_direct.service_address(address, owned, {"prefixes": []})

    def test_confirmation_uses_only_reviewed_public_roots_and_checks_hostnames(self):
        ctx = check_direct.google_context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(len(ctx.get_ca_certs()), 4)
        with patch("check_direct.GTS", check_direct.GTS | {"unreviewed"}), self.assertRaises(ValueError):
            check_direct.google_context()


class ModuleChecks(unittest.TestCase):
    def test_ignore_formatting_and_display_metadata(self):
        header = b"\xef\xbb\xbf# source\r\n#!name=New\r\n#!desc=New\r\n#!arguments-desc=Tip\r\n"
        noisy = header + b"\r\n\r\n".join(b"  " + line + b"  " for line in RULES.splitlines())
        self.assertEqual(monitor.compare(RULES, noisy)[0], "same")

    def test_detect_operational_changes_and_show_differences(self):
        first, second = RULES.split(b"[Rule]\n")[1].splitlines()[:2]
        for before, after in [
            (b"ip:1.1.1.1", b"ip:2.2.2.2"),
            (b"{{{ip}}}", b"3.3.3.3"),
            (first + b"\n" + second, second + b"\n" + first),
            (b"b.example/", b"c.example/"),
            (b"%APPEND% a.example", b"%APPEND% d.example"),
            (b"[MITM]\nhostname = %APPEND% a.example", b""),
            (b"302", b"302\n[Script]\nhttp-request https://script.example/"),
        ]:
            with self.subTest(before=before):
                status, summary = monitor.compare(RULES, RULES.replace(before, after))
                self.assertEqual(status, "changed")
                self.assertIn((after or before).splitlines()[-1].decode(), summary)

    def test_invalid_responses_are_not_rule_updates(self):
        for raw in (b"", b"<!doctype html><title>error</title>", b"\xff" + RULES):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                monitor.compare(RULES, raw)

    def run_monitor(self, **response):
        summary = Path(self.enterContext(tempfile.TemporaryDirectory())) / "summary.md"
        output = StringIO()
        with patch.dict("os.environ", GITHUB_STEP_SUMMARY=str(summary)), redirect_stdout(output):
            with patch.object(monitor, "fetch", **response):
                monitor.main()
        return output.getvalue(), summary.read_text(encoding="utf-8")

    def test_reviewed_original_is_quiet(self):
        output, summary = self.run_monitor(return_value=monitor.BASELINE.read_bytes())
        self.assertNotIn("::warning", output)
        self.assertIn("一致", summary)

    def test_untrusted_rules_only_appear_as_escaped_summary_text(self):
        extra = b"\n[Script]\n::error::injected\nrule = </pre><img src=x>\n"
        output, summary = self.run_monitor(return_value=monitor.BASELINE.read_bytes() + extra)
        self.assertIn("::warning", output)
        self.assertNotIn("injected", output)
        self.assertIn("injected", summary)
        self.assertNotIn("<img", summary)

    def test_network_failure_warns_without_disrupting_release(self):
        output, summary = self.run_monitor(side_effect=TimeoutError("offline"))
        self.assertIn("::warning", output)
        self.assertIn("未能核实", summary)
        self.assertNotIn("规则有变化", summary)

    @patch("pipeline.main")
    @patch("pipeline.subprocess.Popen")
    @patch.dict("os.environ", GH_TOKEN="test-token", GITHUB_STEP_SUMMARY="summary")
    def test_no_release_credentials_or_duplicate_check_in_publish(self, popen, main):
        popen.return_value.wait.return_value = 0
        with patch("sys.argv", ["pipeline.py"]):
            pipeline.run()
        with patch("sys.argv", ["pipeline.py", "finish"]):
            pipeline.run()
        self.assertEqual(main.call_count, 2)
        popen.assert_called_once()
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["GITHUB_STEP_SUMMARY"], "summary")
        self.assertNotIn("GH_TOKEN", env)

    @patch("sys.argv", ["pipeline.py"])
    @patch("pipeline.subprocess.Popen")
    def test_stalled_monitor_cannot_mask_release_error_or_block_success(self, popen):
        # Simulated workflow commands must never annotate an actual Actions run.
        output = self.enterContext(redirect_stdout(StringIO()))
        process = popen.return_value
        process.wait.side_effect = [subprocess.TimeoutExpired("monitor", 22), -1]
        with patch("pipeline.main", side_effect=ValueError("release failed")):
            with self.assertRaisesRegex(ValueError, "release failed"):
                pipeline.run()
        process.kill.assert_called_once()
        popen.side_effect = OSError("monitor unavailable")
        with patch("pipeline.main") as prepare:
            pipeline.run()
            prepare.assert_called_once()
        self.assertEqual(output.getvalue().count("::warning::"), 2)
