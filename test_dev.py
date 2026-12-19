"""Offline checks for the installer contract and performance decision rules."""
import hashlib
from io import BytesIO
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import check_dev as dev
import check_module
import package_installer as installer
import sync_story
from test_quality_story import write_pack


class InstallerTests(unittest.TestCase):
    accounts = {"appleid.apple.com", "appleid.cdn-apple.com", "account.apple.com",
                "idmsa.apple.com", "gsa.apple.com", "www.googleapis.com",
                "identitytoolkit.googleapis.com", "securetoken.googleapis.com"}

    def setUp(self):
        self.rules = check_module.rules((dev.ROOT / installer.MODULE).read_bytes())

    def lines(self, section):
        return [value for area, value in self.rules if area == section and not value.startswith("[")]

    def test_only_reviewed_google_hosts_have_a_fixed_destination(self):
        self.assertEqual({area for area, _ in self.rules}, {"host", "rule", "url rewrite", "mitm"})
        self.assertEqual(self.lines("host"), ["www.googleapis.com = 74.125.140.95",
                                               "securetoken.googleapis.com = 74.125.140.95"])
        routes = self.lines("rule")
        for host in self.accounts | {urlsplit(sync_story.SITE).hostname}:
            self.assertIn(f"DOMAIN,{host},DIRECT", routes)
        for host in ("limbuscompanyapi.com", "limbuscompanycdn.org"):
            self.assertIn(f"DOMAIN-SUFFIX,{host},DIRECT", routes)
        self.assertTrue(all(line.endswith(",DIRECT") for line in routes))
        self.assertNotIn("DOMAIN-SUFFIX,googleapis.com,DIRECT", routes)
        self.assertNotIn("DOMAIN-KEYWORD,google,DIRECT", routes)

    def test_authentication_never_decrypted_or_rewritten(self):
        self.assertEqual(self.lines("mitm"), ["hostname = %APPEND% *.limbuscompanycdn.org"])
        rewrites = self.lines("url rewrite")
        self.assertEqual(len(rewrites), 2)
        protected = self.accounts | {"www.limbuscompanyapi.com", "firebaselogging-pa.googleapis.com",
                                     "downloadcommon.limbuscompanycdn.org.example.org",
                                     urlsplit(sync_story.SITE).hostname}
        for line in rewrites:
            pattern, target, method = line.split()
            self.assertEqual(method, "302")
            self.assertIn(target, [sync_story.SITE + "download/" + name for name in sync_story.LIMITS])
            for host in protected:
                for path in ("identitytoolkit/v3/relyingparty/verifyAssertion", "v1/token", "login",
                             "localize_jp.zip", "LocalizePatchInfo.json"):
                    self.assertNotRegex(f"https://{host}/{path}", pattern)

    def test_only_the_two_cdn_files_redirect_without_loops(self):
        rules = [line.split() for line in self.lines("url rewrite")]
        for name in sync_story.LIMITS:
            target = sync_story.SITE + "download/" + name
            source = "LocalizePatchInfo.json" if name.endswith(".json") else name
            for folder in ("", "v1/ios/"):
                for suffix in ("", "?version=1", "?version=1&v=2"):
                    url = "https://downloadcommon.limbuscompanycdn.org/" + folder + source + suffix
                    self.assertEqual([dest for pat, dest, _ in rules if re.search(pat, url)], [target])
                    for pat, _, _ in rules:
                        self.assertNotRegex(target + suffix, pat)
                        self.assertNotRegex("https://downloadcommon.limbuscompanycdn.org/status?file=" +
                                            source, pat)

    def test_one_install_target_even_without_javascript(self):
        page = (dev.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(len(sync_story.MARKER.findall(page)), 1)
        self.assertEqual(page.count(sync_story.RELEASE_SLOT), 1)
        module = sync_story.SITE + installer.MODULE
        self.assertEqual(installer.MODULE, "LimbusStory-Direct-Compat.module")
        self.assertEqual({p.name for p in dev.ROOT.glob("*.module")}, {installer.MODULE})
        html = unquote(page)
        self.assertIn(f'href="shadowrocket://install?module={module}"', html)
        self.assertIn(f'href="{module}"', html)
        self.assertIn(f'>{module}</textarea>', html)
        self.assertIn("剧情大字（Google 直连）", html)
        self.assertIn("用小火箭安装 C 版", html)
        for bookmark in ("?install=compat", "?install=1", "?install=apple", "?install=native", "#install"):
            self.assertIn(bookmark, html)
        for text in (html, (dev.ROOT / "installer" / installer.GUIDE).read_text(encoding="utf-8")):
            self.assertNotIn("proxy-module.voidfissure.de", text)
            self.assertNotIn("raw.githubusercontent.com", text)
            self.assertEqual(set(re.findall(r"[A-Za-z0-9_-]+\.module", text)), {installer.MODULE})
        self.assertNotIn("/new/main?filename=", html)

    def test_offline_package_contains_just_the_same_c_profile_and_guide(self):
        assets = installer.files()
        guide = assets[installer.GUIDE].decode("utf-8")
        first_link = next(line for line in guide.splitlines() if line.startswith("https://"))
        self.assertEqual(first_link, sync_story.SITE + "?install=compat")
        for url in (installer.MODULE, "download/manifest.json", "download/localize_jp.zip"):
            self.assertIn(sync_story.SITE + url, guide.splitlines())
        self.assertEqual(assets[installer.MODULE], (dev.ROOT / installer.MODULE).read_bytes())
        with ZipFile(BytesIO(assets[installer.PACKAGE])) as archive:
            path = "Modules/" + installer.MODULE
            self.assertEqual(archive.namelist(), [path, installer.GUIDE])
            self.assertEqual(archive.read(path), assets[installer.MODULE])
            self.assertEqual(archive.read(installer.GUIDE), assets[installer.GUIDE])

    def test_qr_files_match_the_decoded_c_install_links(self):
        # The images were decoded at three scales. Keep CI independent of OpenCV.
        expected = {
            "扫码安装.png": "ea55209d11647eb0df46e0d4ef8ac2ebd91ee490cb7e09663e7d703054a103c7",
            "小火箭直达二维码.png": "be2d3fea3cd68a1d3831c1785c2cd03e9ba7cf915ff2293e592ff10427b45129",
        }
        assets = installer.files()
        self.assertEqual({name: hashlib.sha256(raw).hexdigest() for name, raw in assets.items()
                          if name.endswith(".png")}, expected)


class LaunchArchiveTests(unittest.TestCase):
    def test_frozen_download_matches_accepted_zip(self):
        with (dev.ROOT / "download/localize_jp.zip").open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), sync_story.LAUNCH_ZIP_SHA256)

    def test_reuse_only_byte_identical_contents_with_known_reference(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        frozen = root / "download"
        target = root / "target"
        frozen.mkdir()
        target.mkdir()
        self.enterContext(patch.object(sync_story, "ROOT", root))
        original = {"JP_UI.json": b"{}\r\n \n"}
        write_pack(frozen, original)
        reference = (frozen / "localize_jp.zip").read_bytes()
        self.enterContext(patch.object(sync_story, "LAUNCH_ZIP_SHA256", hashlib.sha256(reference).hexdigest()))
        write_pack(target, original)
        archive = target / "localize_jp.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("LocalizeTemp_jp/JP_UI.json", original["JP_UI.json"])
        self.assertNotEqual(archive.read_bytes(), reference)
        sync_story.preserve_launch_files(target)
        self.assertEqual(archive.read_bytes(), reference)
        write_pack(target, {"JP_UI.json": b"{}\n \r\n"})
        with self.assertRaisesRegex(ValueError, "ZIP contents"):
            sync_story.preserve_launch_files(target)
        write_pack(target, original, version=2)
        with self.assertRaisesRegex(ValueError, "manifest"):
            sync_story.preserve_launch_files(target)
        write_pack(target, original)
        (frozen / "localize_jp.zip").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "reference ZIP"):
            sync_story.preserve_launch_files(target)


class ComparisonTests(unittest.TestCase):
    normal = dict(build_ms=100, audit_ms=20, zip_bytes=1000)

    def test_noise_and_one_spike_do_not_trigger(self):
        jitter = dict(build_ms=119, audit_ms=29, zip_bytes=1049)
        spike = dict(build_ms=600, audit_ms=450, zip_bytes=1400)
        self.assertEqual(dev.compare([self.normal] * 3, [jitter, spike, jitter])[1], [])

    @patch("check_dev.trial")
    def test_persistent_regression_retested_and_reported(self, trial):
        slow = dict(build_ms=120, audit_ms=30, zip_bytes=1050)
        trial.side_effect = lambda code, *_: slow if code == dev.ROOT else self.normal
        runs = dev.paired_runs("old", None, None)
        self.assertEqual(list(map(len, runs)), [5, 5])
        self.assertEqual(dev.compare(*runs)[1], list(dev.METRICS))

    @patch("check_dev.trial")
    def test_retest_can_clear_an_apparent_slowdown(self, trial):
        slow = {**self.normal, "build_ms": 140}
        trial.side_effect = [self.normal, slow, slow, self.normal] + [self.normal] * 6
        runs = dev.paired_runs("old", None, None)
        self.assertEqual(trial.call_count, 10)
        self.assertEqual(dev.compare(*runs)[1], [])
