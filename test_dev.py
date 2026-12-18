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
    def test_install_links_and_release_marker(self):
        page = (dev.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(len(sync_story.MARKER.findall(page)), 1)
        self.assertEqual(page.count(sync_story.RELEASE_SLOT), 1)
        module = sync_story.SITE + "LimbusStory-Direct-v2.module"
        self.assertIn(f'href="shadowrocket://install?module={module}"', unquote(page))
        self.assertIn(f'>{module}</textarea>', page)
        self.assertNotIn("/new/main?filename=", page)

    def test_module_aliases_and_direct_downloads(self):
        rules = check_module.rules((dev.ROOT / "LimbusStory-Direct-v2.module").read_bytes())
        alias = check_module.rules((dev.ROOT / check_module.MODULE).read_bytes())
        self.assertEqual(rules, alias)
        self.assertIn(("rule", "DOMAIN," + urlsplit(sync_story.SITE).hostname + ",DIRECT"), rules)
        for name in sync_story.LIMITS:
            target = sync_story.SITE + "download/" + name
            matches = [line for area, line in rules
                       if area == "url rewrite" and line.split()[-2:] == [target, "302"]]
            self.assertEqual(len(matches), 1, target)
            pattern = re.compile(matches[0].split()[0])
            source = "LocalizePatchInfo.json" if name.endswith(".json") else name
            for suffix in ("", "?version=1"):
                self.assertRegex("https://downloadcommon.limbuscompanycdn.org/v1/" + source + suffix, pattern)
                self.assertNotRegex(target + suffix, pattern)
                self.assertNotRegex("https://example.org/v1/" + source + suffix, pattern)

    def test_local_zip_uses_current_module_and_guide(self):
        assets = installer.files()
        guide = assets[installer.GUIDE].decode("utf-8")
        for url in ("?install=1", installer.MODULE, "download/manifest.json", "download/localize_jp.zip"):
            self.assertIn(sync_story.SITE + url, guide.splitlines())
        with ZipFile(BytesIO(assets[installer.PACKAGE])) as archive:
            path = "Modules/" + installer.MODULE
            self.assertEqual(archive.namelist(), [path, installer.GUIDE])
            self.assertEqual(archive.read(path), assets[installer.ALIAS])
            self.assertEqual(archive.read(installer.GUIDE), assets[installer.GUIDE])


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
