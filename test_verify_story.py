"""Exercise the post-deploy check without waiting or using the network."""
from http.client import IncompleteRead
from io import BytesIO
from itertools import combinations
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

import build_story as build
from verify_story import (AB_FILES, FILES, LEGACY_FILES, LIMITS, LiveMismatch, PREVIOUS_FILES,
                          RETIRED_MODULES, fingerprints, verify)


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
        self.assertEqual(FILES, ("index.html", "LimbusStory-Direct-Compat.module",
                                 "download/manifest.json", "download/localize_jp.zip"))
        self.assertEqual(tuple(self.expected), FILES)
        self.assertEqual(verify(self.url.rstrip("/"), self.expected), 1)
        self.assertEqual(self.requested, list(FILES))
        self.sleep.assert_not_called()

    def test_historical_readback_preserves_archive_order(self):
        aliases = ("LimbusStory-Direct-v2.module", "LimbusCompanyIOSLocalization-direct.module")
        ab = ("LimbusStory-Direct-Apple.module", "LimbusStory-Direct-Native.module")
        self.assertEqual(RETIRED_MODULES, (*aliases, *ab))
        self.assertEqual(LEGACY_FILES, ("index.html", *aliases, *FILES[2:]))
        self.assertEqual(AB_FILES, ("index.html", *aliases, *ab, *FILES[2:]))
        self.assertEqual(PREVIOUS_FILES, ("index.html", *aliases, *ab, *FILES[1:]))
        for paths in (LEGACY_FILES, AB_FILES, PREVIOUS_FILES):
            with self.subTest(layout=len(paths)):
                self.requested.clear()
                self.assertEqual(verify(self.url, fingerprints(self.site, reversed(paths))), 1)
                self.assertEqual(self.requested, list(paths))

    def test_reject_every_unreleased_module_combination_before_readback(self):
        entries = fingerprints(self.site, PREVIOUS_FILES)
        modules = [name for name in entries if name.endswith(".module")]
        common = entries.keys() - set(modules)
        for count in range(len(modules) + 1):
            for selected in combinations(modules, count):
                names = common.union(selected)
                if any(names == set(paths) for paths in (FILES, LEGACY_FILES, AB_FILES, PREVIOUS_FILES)):
                    continue
                with self.subTest(modules=selected), self.assertRaises(ValueError):
                    verify(self.url, {name: entries[name] for name in names})
        self.open.assert_not_called()

    def test_stale_c_module_fails_even_with_matching_size(self):
        (self.site / "LimbusStory-Direct-Compat.module").write_bytes(b"bad")
        with self.assertRaisesRegex(LiveMismatch, "SHA-256"):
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
        self.assertEqual(self.requested, list(FILES) * 3)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [30, 90])

    def test_truncated_download_stops_after_four_attempts(self):
        (self.site / "download" / build.ARCHIVE).write_bytes(b"PK")
        with self.assertRaisesRegex(LiveMismatch, "连续 4 次.*大小不符"):
            verify(self.url, self.expected)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [30, 90, 180])

    def test_missing_file_is_different_from_an_inconclusive_read(self):
        def http_error(code):
            return HTTPError(self.url, code, "error", {}, None)

        self.open.side_effect = [http_error(404) for _ in range(4)]
        with self.assertRaises(LiveMismatch):
            verify(self.url, self.expected)
        for error in (TimeoutError(), IncompleteRead(b"x"), http_error(403), http_error(429),
                      http_error(503), ValueError("bad response")):
            with self.subTest(error=error):
                self.open.side_effect = [http_error(404), error, BytesIO(b"bad"), http_error(404)]
                with self.assertRaises(RuntimeError) as result:
                    verify(self.url, self.expected)
                self.assertNotIsInstance(result.exception, LiveMismatch)

    def test_incomplete_transfer_is_not_evidence_of_a_bad_deployment(self):
        for field, value in (("length", 2), ("status", 206)):
            with self.subTest(field=field):
                stream = BytesIO(b"a")
                setattr(stream, field, value)
                self.open.side_effect = [stream]
                with self.assertRaises(RuntimeError) as result:
                    verify(self.url, self.expected, delays=())
                self.assertNotIsInstance(result.exception, LiveMismatch)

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
