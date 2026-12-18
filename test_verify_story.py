"""Exercise the post-deploy check without waiting or using the network."""
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_story as build
from verify_story import AB_FILES, LEGACY_FILES, LIMITS, fingerprints, verify


class VerifyTests(unittest.TestCase):
    url = "https://example.org/story/"

    def setUp(self):
        self.site = Path(self.enterContext(tempfile.TemporaryDirectory()))
        download = self.site / "download"
        download.mkdir()
        for name in LIMITS:
            if not name.startswith("download/"):
                (self.site / name).write_bytes(b"abc")
        raw = b"{}"
        record = {"Crc": 0, "Size": len(raw), "Hash": build.digest(raw)}
        manifest = {"Files": {build.PREFIX + "test.json": record}}
        (download / build.MANIFEST).write_bytes(build.serialize(manifest))
        with ZipFile(download / build.ARCHIVE, "w") as archive:
            archive.writestr(build.ROOT + "test.json", raw)
        self.expected = fingerprints(self.site)
        self.requested = []
        self.sleep = self.enterContext(patch("verify_story.time.sleep"))
        self.open = self.enterContext(patch("verify_story.urlopen", side_effect=self.read))

    def read(self, request, timeout):
        self.assertTrue(0 < timeout <= 60)
        self.assertTrue(request.full_url.startswith(self.url))
        name = request.full_url.removeprefix(self.url)
        self.requested.append(name)
        return BytesIO((self.site / name).read_bytes())

    def test_success(self):
        self.assertEqual(verify(self.url.rstrip("/"), self.expected), 1)
        self.assertEqual(self.requested, list(LIMITS))
        self.sleep.assert_not_called()

    def test_legacy_readback_and_reject_partial_module_migration(self):
        legacy = {name: self.expected[name] for name in LEGACY_FILES}
        profiles = self.expected.keys() - legacy.keys()
        self.assertEqual(profiles, {"LimbusStory-Direct-Apple.module", "LimbusStory-Direct-Native.module",
                                    "LimbusStory-Direct-Compat.module"})
        for name in profiles:
            with self.assertRaises(ValueError):
                verify(self.url, {**legacy, name: self.expected[name]})
        self.open.assert_not_called()
        self.assertEqual(verify(self.url, legacy), 1)
        self.assertEqual(self.requested, list(LEGACY_FILES))
        self.requested.clear()
        self.assertEqual(verify(self.url, {k: self.expected[k] for k in AB_FILES}), 1)
        self.assertEqual(self.requested, list(AB_FILES))
        path = self.site / "LimbusStory-Direct-Apple.module"
        path.write_bytes(b"bad")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            verify(self.url, self.expected, delays=())

    def test_cache_mismatch_then_connection_loss_then_success(self):
        def intermittently_stale(request, timeout):
            stream = self.read(request, timeout)
            if self.requested[-1].endswith(".zip"):
                if self.requested.count("index.html") == 1:
                    stream.getbuffer()[0] ^= 1
                elif self.requested.count("index.html") == 2:
                    stream.close()
                    raise IncompleteRead(b"abc")
            return stream

        self.open.side_effect = intermittently_stale
        self.assertEqual(verify(self.url, self.expected), 3)
        self.assertEqual(self.requested, list(LIMITS) * 3)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [30, 90])

    def test_truncated_download_stops_after_four_attempts(self):
        (self.site / "download" / build.ARCHIVE).write_bytes(b"PK")
        with self.assertRaisesRegex(RuntimeError, "连续 4 次.*大小不符"):
            verify(self.url, self.expected)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [30, 90, 180])

    def test_matching_download_hashes_but_wrong_pair(self):
        path = self.site / "download" / build.MANIFEST
        path.write_text(path.read_text().replace(build.digest(b"{}"), "0" * 32))
        with self.assertRaisesRegex(RuntimeError, "Hash mismatch"):
            verify(self.url, fingerprints(self.site), delays=())

    def test_invalid_expectations_fail_before_network(self):
        self.expected.pop("index.html")
        with self.assertRaises(ValueError):
            verify(self.url, self.expected)
        self.open.assert_not_called()

    def test_slow_response_aborts(self):
        with patch("verify_story.time.monotonic", side_effect=(0, 61)):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                verify(self.url, self.expected, delays=())


if __name__ == "__main__":
    unittest.main()
