"""Simulate upgrades, drift, failed checks and recovery with real paired mini archives."""
import hashlib
from email.message import Message
from http.client import IncompleteRead
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler
from urllib.response import addinfourl
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import pipeline as p
import stable_story as stable
import sync_story as sync
from test_quality_story import write_pack, STORY, data
from verify_story import (AB_FILES, FILES, LEGACY_FILES, PREVIOUS_FILES,
                          RETIRED_MODULES, fingerprints)


class DraftAPITests(unittest.TestCase):
    @patch.dict("os.environ", GITHUB_REPOSITORY="local/test", GH_TOKEN="test-token")
    @patch("urllib.request.HTTPSHandler.https_open")
    def test_backup_upload_refuses_redirects_without_replaying_credentials_or_data(self, send):
        vault = stable.Vault(1, {}, {})
        headers = Message()
        headers["Location"] = "https://redirect.invalid/other"
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                send.reset_mock()
                response = addinfourl(io.BytesIO(), headers, "https://uploads.github.com/", status)
                response.msg = "Redirect"
                send.return_value = response
                with self.assertRaises(HTTPError) as failure:
                    vault.upload(b"test archive")
                failure.exception.close()
                self.assertEqual(failure.exception.code, status)
                send.assert_called_once()
                req = send.call_args.args[0]
                self.assertTrue(req.full_url.startswith("https://uploads.github.com/repos/local/test/"))
                self.assertEqual(req.get_header("Authorization"), "Bearer test-token")
                self.assertNotIn("Authorization", req.headers)
                self.assertFalse(vault.assets)

    @patch.dict("os.environ", GITHUB_REPOSITORY="local/test")
    @patch("stable_story.time.sleep")
    @patch("stable_story.subprocess.run")
    def test_retry_reads_but_never_replay_writes(self, run, sleep):
        timeout = subprocess.TimeoutExpired("gh", 100)
        run.side_effect = [timeout, subprocess.CalledProcessError(1, "gh"),
                           subprocess.CompletedProcess("gh", 0, stdout=b"[]")]
        self.assertEqual(stable.api(""), [])
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [3, 6])
        run.reset_mock()
        run.side_effect = timeout
        with self.assertRaises(subprocess.TimeoutExpired):
            stable.api("", "POST", {"draft": True})
        self.assertEqual(run.call_count, 1)

    @patch.dict("os.environ", GH_TOKEN="test-token")
    @patch("sync_story.urlopen")
    def test_release_token_is_not_forwarded_to_storage_or_pages(self, send):
        send.side_effect = lambda *a, **kw: io.BytesIO(b"ok")
        sync.fetch(sync.LATEST, 10)
        req = send.call_args.args[0]
        self.assertEqual(req.get_header("Authorization"), "Bearer test-token")
        redirected = HTTPRedirectHandler().redirect_request(
            req, None, 302, "Found", {}, "https://example.org/storage")
        self.assertIsNone(redirected.get_header("Authorization"))
        for url in (sync.SITE + "index.html", "https://github.com/example/asset.zip"):
            sync.fetch(url, 10)
            self.assertIsNone(send.call_args.args[0].get_header("Authorization"))

    @patch("sync_story.time.sleep")
    @patch("sync_story.urlopen")
    def test_do_not_retry_access_denied_but_recover_truncated_http(self, send, sleep):
        for code in (403, 429):
            send.reset_mock()
            send.side_effect = HTTPError(sync.LATEST, code, "rate limited", {}, None)
            with self.assertRaises(HTTPError):
                sync.fetch(sync.LATEST, 10)
            self.assertEqual(send.call_count, 1)
            sleep.assert_not_called()
        send.side_effect = [IncompleteRead(b"x"), io.BytesIO(b"valid")]
        self.assertEqual(sync.fetch(sync.LATEST, 10), b"valid")
        sleep.assert_called_once_with(3)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = {"schema": 2, "pending": None, "stable": [], "checked": ""}
        self.blobs = {}
        self.assets = {}
        self.v = stable.Vault(1, self.state, {})
        self.enterContext(patch("pipeline.note"))
        self.enterContext(patch("stable_story.api", side_effect=self.api))
        self.enterContext(patch("stable_story.open_upload", side_effect=self.upload))
        self.enterContext(patch.dict("os.environ", GITHUB_REPOSITORY="local/test", GH_TOKEN="test"))
        self.latest = self.enterContext(patch("pipeline.latest"))
        self.verify = self.enterContext(patch("pipeline.verify", return_value=1))
        self.fetch = self.enterContext(patch("sync_story.fetch", side_effect=lambda url, cap: self.files[url]))
        self.seq = 0
        self.release(1)

    def api(self, path, method="GET", payload=None, binary=False):
        if method == "PATCH":
            self.state = json.loads(payload["body"])
            return {"draft": True, **payload}
        if path == "?per_page=100":
            return [{"id": 1, "draft": True, "body": json.dumps(self.state), "name": stable.TITLE,
                     "tag_name": stable.TAG, "assets": list(self.assets.values())}]
        key = path.rsplit("/", 1)[1]
        if method == "DELETE":
            self.blobs.pop(key)
            self.assets.pop(key)
        elif binary:
            return self.blobs[key]
        else:
            self.fail("unexpected API call")

    def upload(self, request, timeout):
        key = stable.filename(request.data)
        self.assertTrue(request.full_url.endswith(key))
        self.blobs[key] = request.data
        self.assets[key] = {"name": key, "id": key, "state": "uploaded",
                            "size": len(request.data), "digest": "sha256:" + key[8:-4]}
        return io.BytesIO(json.dumps(self.assets[key]).encode())

    def release(self, version, rows=None):
        if rows is None:
            rows = [{"content": "汉化" + str(version)}]
        write_pack(self.root, {STORY: data(*rows)}, version=version)
        self.files = {name: (self.root / name).read_bytes() for name in sync.LIMITS}
        metadata = {k: {"browser_download_url": k, "size": len(v),
                        "digest": "sha256:" + hashlib.sha256(v).hexdigest()} for k, v in self.files.items()}
        self.latest.return_value = metadata, f"{version:024x}", f"v{version}"

    def run_mode(self, mode, reviewed_source=""):
        self.seq += 1
        self.site = self.root / str(self.seq)
        return p.prepare(self.v, self.site, mode, reviewed_source)

    def deploy(self, mode="schedule"):
        self.assertTrue(self.run_mode(mode))
        self.v = stable.Vault.open()
        p.finish(self.v)
        self.assertIsNone(self.state["pending"])
        return fingerprints(self.site)

    def test_unchanged_schedule_checks_all_files_without_upload_or_repeat_write(self):
        expected = self.deploy("push")
        page = (self.site / "index.html").read_text(encoding="utf-8")
        self.assertIn("<strong>v1</strong>", page)
        self.assertNotIn(sync.RELEASE_SLOT, page)
        self.fetch.reset_mock()
        with patch.object(self.v, "save", wraps=self.v.save) as save:
            self.assertFalse(self.run_mode("schedule"))
            save.assert_not_called()
        self.assertEqual(self.verify.call_count, 2)
        self.assertEqual(self.verify.call_args.args[1], expected)
        self.fetch.assert_not_called()
        self.assertEqual(self.v.state["checked"], p.today())
        self.verify.side_effect = RuntimeError("network")
        with self.assertRaises(RuntimeError):
            self.run_mode("schedule")
        self.assertEqual(self.state["checked"], "")
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertEqual(self.state["checked"], p.today())
        self.assertEqual(self.verify.call_count, 4)
        self.fetch.assert_not_called()
        self.release(2)
        self.deploy()
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def test_no_promotion_until_retry_passes(self):
        self.deploy("push")
        self.release(2)
        self.assertTrue(self.run_mode("schedule"))
        self.verify.side_effect = RuntimeError("network")
        with self.assertRaises(RuntimeError):
            p.finish(self.v)
        self.assertEqual(self.state["stable"][0]["version"], "v1")
        with self.assertRaises(RuntimeError):
            self.run_mode("schedule")
        self.assertFalse(self.site.exists())
        self.assertNotIn("recover", self.state["pending"])
        self.verify.side_effect = p.LiveMismatch("stale")
        self.assertTrue(self.run_mode("schedule"))
        self.assertEqual(self.state["pending"]["version"], "v2")
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertIsNone(self.state["pending"])
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def failed_upgrade(self):
        original = self.deploy("push")
        self.release(2)
        self.assertTrue(self.run_mode("schedule"))
        self.verify.side_effect = p.LiveMismatch("wrong ZIP after all attempts")
        with self.assertRaises(p.LiveMismatch):
            p.finish(self.v)
        self.v = stable.Vault.open()
        self.assertEqual(self.state["pending"]["recover"], self.state["stable"][0]["key"])
        self.assertEqual(self.state["stable"][0]["version"], "v1")
        self.latest.reset_mock()
        return original

    def test_persistent_mismatch_restores_only_active_then_locks_after_readback(self):
        original = self.failed_upgrade()
        bad = self.state["pending"]["key"]
        with self.assertRaises(p.LiveMismatch):
            self.run_mode("check")
        self.assertFalse(self.site.exists())
        self.assertEqual(self.state["pending"]["key"], bad)
        self.assertTrue(self.run_mode("schedule"))
        self.assert_current_site(original)
        self.assertTrue(self.state["pending"]["hold"])
        self.assertFalse(self.state["held"])
        self.assertIn(bad, self.blobs)
        with self.assertRaises(p.LiveMismatch):
            p.finish(self.v)
        self.assertNotIn("recover", self.state["pending"])
        self.assertFalse(self.state["held"])
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertTrue(self.state["held"])
        self.assertIsNone(self.state["pending"])
        self.assertEqual([s["version"] for s in self.state["stable"]], ["v1"])
        self.assertNotIn(bad, self.blobs)
        self.assertFalse(self.run_mode("push"))
        self.latest.assert_not_called()
        self.deploy("sync")
        self.assertFalse(self.state["held"])
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def test_network_uncertainty_defers_recovery_and_late_success_clears_it(self):
        self.failed_upgrade()
        pending = self.state["pending"].copy()
        self.verify.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            self.run_mode("push")
        self.assertFalse(self.site.exists())
        self.assertEqual(self.state["pending"], pending)
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertFalse(self.site.exists())
        self.assertFalse(self.state["held"])
        self.assertNotIn("recover", self.state["stable"][0])
        self.assertEqual(self.state["stable"][0]["version"], "v2")
        self.latest.assert_not_called()

    def test_automatic_recovery_refreshes_legacy_installer_even_after_a_new_push(self):
        original = self.deploy("push")
        legacy = self.archived_installer(self.state["stable"][0], PREVIOUS_FILES)
        self.v.save(stable=[legacy])
        self.release(2)
        self.assertTrue(self.run_mode("schedule"))
        self.verify.side_effect = p.LiveMismatch("wrong ZIP")
        with self.assertRaises(p.LiveMismatch):
            p.finish(self.v)
        self.assertEqual(self.state["pending"]["recover"], legacy["key"])
        # The installer also changed between the failed deployment and the next push.
        obsolete = self.archived_installer(self.state["pending"], AB_FILES)
        self.v.save(pending=obsolete)
        self.assertTrue(self.run_mode("push"))
        self.assert_current_site(original)
        self.assertTrue(self.state["pending"]["hold"])
        self.assertIn(legacy["key"], self.blobs)
        self.verify.side_effect = None
        p.finish(self.v)
        self.assertTrue(self.state["held"])
        self.assertEqual(self.state["stable"][0]["version"], "v1")

    def test_no_automatic_substitution_for_missing_or_reordered_recovery_target(self):
        self.failed_upgrade()
        pending = self.state["pending"].copy()
        active = self.state["stable"][0]
        self.v.save(stable=[{**active, "key": "wrong"}, active])
        with self.assertRaisesRegex(ValueError, "baseline changed"):
            self.run_mode("schedule")
        self.assertFalse(self.site.exists())
        self.v.save(stable=[active])
        self.blobs[active["key"]] = b"bad backup"
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_mode("push")
        self.assertFalse(self.site.exists())
        self.assertEqual(self.state["pending"], pending)
        self.latest.assert_not_called()

    def test_first_release_or_same_source_does_not_trigger_rollback(self):
        self.assertTrue(self.run_mode("schedule"))
        self.verify.side_effect = p.LiveMismatch("stale")
        with self.assertRaises(p.LiveMismatch):
            p.finish(self.v)
        self.assertNotIn("recover", self.state["pending"])
        self.verify.side_effect = None
        p.finish(self.v)
        self.assertTrue(self.run_mode("sync"))
        self.verify.side_effect = p.LiveMismatch("stale")
        with self.assertRaises(p.LiveMismatch):
            p.finish(self.v)
        self.assertNotIn("recover", self.state["pending"])

    def test_expired_receipt_does_not_block_new_release(self):
        self.deploy("push")
        self.v.save(checked="")
        self.release(2)
        self.verify.side_effect = RuntimeError("old site unavailable")
        self.assertTrue(self.run_mode("schedule"))
        self.assertEqual(self.state["pending"]["version"], "v2")

    def test_check_works_while_upstream_is_down(self):
        self.deploy("push")
        for error in (OSError("upstream offline"), IncompleteRead(b"x")):
            self.v.save(checked="")
            self.latest.reset_mock()
            self.latest.side_effect = error
            with self.assertRaises(type(error)):
                self.run_mode("schedule")
            self.latest.assert_called_once()
            self.assertEqual(self.state["checked"], p.today())
        self.assertFalse(self.run_mode("check"))

    def test_same_day_rate_limit_or_blocked_update_still_checks_live_site(self):
        expected = self.deploy("push")
        self.verify.reset_mock()
        self.latest.reset_mock()
        self.latest.side_effect = HTTPError(sync.LATEST, 429, "rate limited", {}, None)
        with self.assertRaises(HTTPError):
            self.run_mode("schedule")
        self.latest.assert_called_once()
        self.verify.assert_called_once_with(p.SITE, expected)
        self.latest.side_effect = None
        self.verify.reset_mock()
        self.release(2, [{"content": "正文"}, {"newText": "新结构"}])
        with self.assertRaisesRegex(ValueError, "未识别结构"):
            self.run_mode("schedule")
        self.verify.assert_called_once_with(p.SITE, expected)
        self.assertIsNone(self.state["pending"])
        self.assertEqual(len(self.blobs), 1)

    def test_explicit_sync_recovers_missing_active_without_false_promotion(self):
        self.deploy("push")
        del self.assets[self.state["stable"][0]["key"]]
        self.v = stable.Vault.open()
        self.release(2)
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.run_mode("schedule")
        self.assertIsNone(self.state["pending"])
        self.deploy("sync")
        self.assertEqual(self.state["stable"][0]["version"], "v2")
        self.assertFalse(self.v.available(self.state["stable"][1]["key"]))

    def test_rotate_only_verified_then_restore_hold_and_resume(self):
        seen = []
        for i in range(1, 5):
            self.release(i)
            seen.append(self.deploy("push"))
        self.assertEqual(len(self.blobs), 3)
        self.assertEqual(self.deploy("restore-3"), seen[1])
        self.latest.reset_mock()
        self.assertFalse(self.run_mode("schedule"))
        self.latest.assert_not_called()
        self.assertTrue(self.state["held"])
        self.assertEqual(self.deploy("sync"), seen[3])
        self.assertFalse(self.state["held"])
        self.assertEqual(len(self.blobs), 3)
        self.assertFalse(self.run_mode("push"))
        self.assertIsNone(self.state["pending"])
        self.assertEqual(len(self.blobs), 3)

    def test_push_does_not_replace_unconfirmed_restore(self):
        original = self.deploy("push")
        self.release(2)
        self.deploy()
        self.assertTrue(self.run_mode("restore-2"))
        pending = self.state["pending"].copy()
        self.verify.side_effect = p.LiveMismatch("stale")
        with self.assertRaises(RuntimeError):
            p.finish(self.v)
        self.release(3)
        self.latest.reset_mock()
        self.assertTrue(self.run_mode("push"))
        self.assertEqual(self.state["pending"], pending)
        self.assertEqual(fingerprints(self.site), original)
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("push"))
        self.assertTrue(self.state["held"])
        self.assertEqual(self.state["stable"][0]["version"], "v1")
        self.latest.assert_not_called()
        self.deploy("sync")
        self.assertFalse(self.state["held"])
        self.assertEqual(self.state["stable"][0]["version"], "v3")

    def test_damaged_slot_neither_blocks_nor_substitutes_another_restore(self):
        original = self.deploy("push")
        self.release(2)
        self.deploy()
        self.release(3)
        self.deploy()
        lost = self.state["stable"][1]["key"]
        hidden = self.assets.pop(lost)
        self.v = stable.Vault.open()
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.run_mode("restore-2")
        self.assertIsNone(self.state["pending"])
        self.assertEqual(self.deploy("restore-3"), original)
        self.assertEqual([s["version"] for s in self.state["stable"]], ["v1", "v3", "v2"])
        self.assets[lost] = hidden
        self.v = stable.Vault.open()
        self.assertFalse(self.run_mode("check"))
        self.assertIn(lost, self.blobs)
        self.deploy("restore-3")
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def test_legacy_duplicate_source_does_not_evict_distinct_backup(self):
        self.deploy("push")
        self.release(2)
        self.deploy()
        recent, old = self.state["stable"]
        backup = self.root / "duplicate"
        report = self.v.read(recent, backup)
        report["audit"]["added"] = [STORY]
        other = self.v.upload(stable.pack(backup, report))
        self.assertNotEqual(other, recent["key"])
        self.v.save(stable=[recent, {**recent, "key": other}, old])
        self.release(3)
        self.deploy()
        self.assertEqual([s["version"] for s in self.state["stable"]], ["v3", "v2", "v1"])
        self.assertIn(old["key"], self.blobs)

    def test_recover_only_unreferenced_empty_upload(self):
        raw = b"interrupted"
        key = stable.filename(raw)
        self.assets[key] = {"name": key, "id": key, "state": "starter", "size": 0}
        self.blobs[key] = b""
        self.v = stable.Vault.open()
        self.assertEqual(self.v.upload(raw), key)
        self.assertEqual(self.blobs[key], raw)
        self.deploy("push")
        retained = self.state["stable"][0]["key"]
        valid = self.blobs[retained]
        self.assets[retained].update(state="starter", size=0)
        self.v = stable.Vault.open()
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.v.upload(valid)
        self.assertEqual(self.blobs[retained], valid)

    def test_identical_push_skips_only_after_live_verification(self):
        expected = self.deploy("push")
        self.verify.reset_mock()
        self.assertFalse(self.run_mode("push"))
        self.assertEqual(self.verify.call_args.args[1], expected)
        self.assertIsNone(self.state["pending"])
        self.verify.side_effect = RuntimeError("network")
        with self.assertRaisesRegex(RuntimeError, "network"):
            self.run_mode("push")
        self.assertIsNone(self.state["pending"])
        self.verify.side_effect = p.LiveMismatch("stale")
        self.assertTrue(self.run_mode("push"))
        self.assertEqual(self.state["pending"]["key"], self.state["stable"][0]["key"])

    def archived_installer(self, record, paths):
        """Build a historical fixture independently of the production archive writer."""
        site = self.root / f"archived-{len(paths)}"
        report = self.v.read(record, site)
        if sync.MODULE not in paths:
            (site / sync.MODULE).unlink()
        if paths != FILES:
            (site / "index.html").write_bytes(b"old installer")
        obsolete = (sync.ROOT / "upstream-direct.txt").read_bytes()
        for name in paths:
            if name.endswith(".module"):
                (site / name).write_bytes(obsolete)
        report["files"] = fingerprints(site, paths)
        raw = io.BytesIO()
        with ZipFile(raw, "w") as archive:
            for name in (*paths, "report.json"):
                entry = ZipInfo(name)
                entry.create_system = 3
                content = (json.dumps(report, sort_keys=True, ensure_ascii=False).encode()
                           if name == "report.json" else (site / name).read_bytes())
                archive.writestr(entry, content)
        return {**record, "key": self.v.upload(raw.getvalue()),
                "index": report["files"]["index.html"]["sha256"]}

    def assert_current_site(self, expected):
        self.assertEqual({f.relative_to(self.site).as_posix() for f in self.site.rglob("*") if f.is_file()},
                         set(FILES))
        self.assertEqual(fingerprints(self.site), expected)
        self.assertEqual((self.site / sync.MODULE).read_bytes(), (sync.ROOT / sync.MODULE).read_bytes())

    def test_old_backups_repack_byte_for_byte_but_cannot_be_queued(self):
        self.deploy("push")
        for paths in (LEGACY_FILES, AB_FILES, PREVIOUS_FILES):
            with self.subTest(layout=len(paths)):
                record = self.archived_installer(self.state["stable"][0], paths)
                site = self.root / f"recovered-{len(paths)}"
                report = self.v.read(record, site)
                self.assertEqual(set(report["files"]), set(paths))
                self.assertEqual(stable.pack(site, report), self.blobs[record["key"]])
                with self.assertRaises(ValueError):
                    p.queue(self.v, site, report)
                self.assertIsNone(self.state["pending"])

    def test_unreported_files_block_pack_and_queue(self):
        self.deploy("push")
        site = self.root / "extra"
        report = self.v.read(self.state["stable"][0], site)
        for name in (*RETIRED_MODULES, "download/unlisted.module", "unexpected.txt"):
            with self.subTest(extra=name):
                (site / name).write_bytes(b"unlisted")
                with self.assertRaises(ValueError):
                    stable.pack(site, report)
                with self.assertRaises(ValueError):
                    p.queue(self.v, site, report)
                self.assertIsNone(self.state["pending"])
                (site / name).unlink()

    def test_backup_key_is_reproducible_on_windows_and_linux(self):
        self.deploy("push")
        key = self.state["stable"][0]["key"]
        # The historical Pages backups use Unix entries, even for a Windows rebuild.
        with ZipFile(io.BytesIO(self.blobs[key])) as archive:
            layout = {(entry.create_system, entry.date_time, entry.compress_type) for entry in archive.infolist()}
            self.assertEqual(layout, {(3, (1980, 1, 1, 0, 0, 0), ZIP_STORED)})
        report = stable.unpack(self.blobs[key], key, self.root / "restored")
        for system in ("win32", "linux"):
            with self.subTest(system=system), patch("sys.platform", system):
                rebuilt = stable.pack(self.root / "restored", report)
                self.assertEqual(stable.filename(rebuilt), key)

    def test_restore_preserves_old_resources_without_republishing_old_auth_rules(self):
        original = self.deploy("push")
        first = self.state["stable"][0]
        self.release(2)
        self.deploy()
        second = self.state["stable"][0]
        for paths in (LEGACY_FILES, AB_FILES, PREVIOUS_FILES):
            with self.subTest(layout=len(paths)):
                old = self.archived_installer(first, paths)
                self.v.save(stable=[second, old], held=False)
                self.assertTrue(self.run_mode("restore-2"))
                self.assertNotEqual(self.state["pending"]["key"], old["key"])
                self.assertTrue(self.state["pending"]["hold"])
                self.assertIn(old["key"], self.blobs)
                self.assert_current_site(original)
                p.finish(self.v)
                self.assertTrue(self.state["held"])
                self.assertEqual(self.state["stable"][0]["version"], "v1")

    def test_failed_installer_refresh_leaves_no_archived_modules_in_publish_directory(self):
        self.deploy("push")
        old = self.archived_installer(self.state["stable"][0], PREVIOUS_FILES)
        self.v.save(stable=[old])
        with patch("pipeline.restore_installer", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.run_mode("restore-1")
        self.assertFalse(self.site.exists())
        self.assertIsNone(self.state["pending"])
        self.assertEqual(self.state["stable"], [old])

    def test_pending_restore_with_retired_auth_rules_must_be_refreshed_before_promotion(self):
        original = self.deploy("push")
        active = self.state["stable"][0]
        self.release(2)
        self.deploy()
        self.latest.reset_mock()
        # Both an old eight-file archive and a four-file one can have expired auth rules.
        for paths, mode in ((PREVIOUS_FILES, "schedule"), (FILES, "push")):
            with self.subTest(layout=len(paths), mode=mode):
                pending = {**self.archived_installer(active, paths), "hold": True}
                self.v.save(pending=pending, held=False)
                self.verify.reset_mock()
                with self.assertRaisesRegex(ValueError, "obsolete"):
                    p.finish(self.v)
                with self.assertRaisesRegex(ValueError, "obsolete"):
                    self.run_mode("check")
                self.assertEqual(self.state["pending"], pending)
                self.verify.assert_not_called()
                self.assertTrue(self.run_mode(mode))
                self.assert_current_site(original)
                self.assertTrue(self.state["pending"]["hold"])
                self.assertNotEqual(self.state["pending"]["key"], pending["key"])
                p.finish(self.v)
                self.assertTrue(self.state["held"])
                self.assertIsNone(self.state["pending"])
                self.assertEqual(self.verify.call_args.args[1], original)
        self.latest.assert_not_called()

    def test_reject_broken_backup_and_invalid_restore(self):
        self.deploy("push")
        with self.assertRaisesRegex(ValueError, "empty"):
            self.run_mode("restore-2")
        key = self.state["stable"][0]["key"]
        self.blobs[key] = b"incomplete"
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_mode("restore-1")
        self.assertIsNone(self.state["pending"])

    def test_mismatched_backup_metadata_blocks_promotion(self):
        self.assertTrue(self.run_mode("push"))
        original = self.state["pending"]
        for field in ("index", "source", "version"):
            with self.subTest(field=field):
                self.v.save(pending={**original, field: "mismatch"})
                with self.assertRaisesRegex(ValueError, "record"):
                    p.finish(self.v)
                self.assertEqual(self.state["stable"], [])
        self.verify.assert_not_called()

    def test_same_release_with_different_comparison_does_not_evict_another_version(self):
        self.deploy("push")
        self.release(2)
        self.deploy()
        self.release(3)
        self.deploy()
        self.deploy("restore-3")
        actual_stage = sync.stage
        def changed_report(*args):
            result = actual_stage(*args)
            result["audit"]["added"] = [STORY]
            return result
        with patch("pipeline.stage", side_effect=changed_report):
            self.deploy("sync")
        self.assertEqual([s["version"] for s in self.state["stable"]], ["v3", "v1", "v2"])
        self.assertEqual(len(self.blobs), 3)

    def test_bad_upstream_never_reaches_pending(self):
        self.deploy("push")
        self.release(2)
        self.files["manifest.json"] = b"truncated"
        with self.assertRaisesRegex(ValueError, "Invalid release asset"):
            self.run_mode("schedule")
        self.assertIsNone(self.state["pending"])
        self.assertEqual(len(self.state["stable"]), 1)

    def test_regression_stops_before_upload_and_only_reviewed_sync_can_continue(self):
        row = {"content": "对白"}
        self.release(1, [row] * 10)
        self.deploy("push")
        saved = self.state.copy()
        self.release(2, [row] * 9)
        stamp = self.latest.return_value[1]
        for mode in ("schedule", "push", "sync"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "含汉字条目"):
                self.run_mode(mode)
        with self.assertRaisesRegex(ValueError, "只有手动"):
            self.run_mode("push", stamp)
        self.release(3)
        with self.assertRaisesRegex(ValueError, "标识不符"):
            self.run_mode("sync", stamp)
        self.assertEqual(self.state, saved)
        self.assertEqual(len(self.blobs), 1)
        self.release(2, [row] * 9)
        self.assertTrue(self.run_mode("sync", stamp))
        self.assertEqual(self.state["pending"]["source"], stamp)
        self.assertEqual(self.state["stable"], saved["stable"])
        p.finish(self.v)
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def test_new_structure_pauses_but_fixed_or_kana_only_release_can_follow(self):
        self.deploy("push")
        self.release(2, [{"content": "对白"}, {"unexpected": "未知"}])
        with self.assertRaisesRegex(ValueError, "未识别结构"):
            self.run_mode("schedule")
        self.assertIsNone(self.state["pending"])
        self.release(3, [{"content": "物語テスト"}] * 6)
        self.deploy()
        self.assertEqual(self.state["stable"][0]["version"], "v3")

    def test_review_cannot_bypass_integrity_checks(self):
        self.deploy("push")
        self.release(2)
        self.files["localize_jp.zip"] = b"truncated"
        with self.assertRaisesRegex(ValueError, "Invalid release asset"):
            self.run_mode("sync", self.latest.return_value[1])
        self.assertIsNone(self.state["pending"])
        self.assertEqual(len(self.blobs), 1)


if __name__ == "__main__":
    unittest.main()
