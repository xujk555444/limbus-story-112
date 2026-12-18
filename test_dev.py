"""Offline checks for the installer contract and performance decision rules."""
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import check_dev as dev
import check_module
import sync_story


class InstallerTests(unittest.TestCase):
    def test_install_links_and_release_marker(self):
        page = (dev.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(len(sync_story.MARKER.findall(page)), 1)
        module = sync_story.SITE + "LimbusStory-Direct-v2.module"
        self.assertIn(f'href="shadowrocket://install?module={module}"', unquote(page))
        self.assertIn(f'value="{module}"', page)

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
