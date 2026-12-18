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
from zipfile import ZIP_STORED, ZipFile

import pipeline as p
import stable_story as stable
import sync_story as sync
from test_quality_story import write_pack, STORY, data
from verify_story import AB_FILES, LEGACY_FILES, fingerprints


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
        self.index = self.enterContext(patch("pipeline.fetch"))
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

    def release(self, version):
        write_pack(self.root, {STORY: data({"content": "汉化" + str(version)})}, version=version)
        self.files = {name: (self.root / name).read_bytes() for name in sync.LIMITS}
        metadata = {k: {"browser_download_url": k, "size": len(v),
                        "digest": "sha256:" + hashlib.sha256(v).hexdigest()} for k, v in self.files.items()}
        self.latest.return_value = metadata, f"{version:024x}", f"v{version}"

    def run_mode(self, mode):
        self.seq += 1
        self.site = self.root / str(self.seq)
        return p.prepare(self.v, self.site, mode)

    def deploy(self, mode="schedule"):
        self.assertTrue(self.run_mode(mode))
        self.index.return_value = (self.site / "index.html").read_bytes()
        self.v = stable.Vault.open()
        p.finish(self.v)
        self.assertIsNone(self.state["pending"])
        return fingerprints(self.site)

    def test_update_quick_skip_daily_inspection_and_recheck(self):
        self.deploy("push")
        page = (self.site / "index.html").read_text(encoding="utf-8")
        self.assertIn("<strong>v1</strong>", page)
        self.assertNotIn(sync.RELEASE_SLOT, page)
        self.fetch.reset_mock()
        self.assertFalse(self.run_mode("schedule"))
        self.assertEqual(self.verify.call_count, 1)
        self.fetch.assert_not_called()
        self.v.save(checked="2020-01-01")
        self.verify.side_effect = RuntimeError("network")
        with self.assertRaises(RuntimeError):
            self.run_mode("schedule")
        self.assertEqual(self.state["checked"], "")
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertEqual(self.state["checked"], p.today())
        self.assertEqual(self.verify.call_count, 3)
        self.fetch.assert_not_called()
        self.release(2)
        self.deploy()
        self.assertEqual(self.state["stable"][0]["version"], "v2")

    def test_no_promotion_until_retry_passes(self):
        self.deploy("push")
        self.release(2)
        self.assertTrue(self.run_mode("schedule"))
        self.verify.side_effect = RuntimeError("stale")
        with self.assertRaises(RuntimeError):
            p.finish(self.v)
        self.assertEqual(self.state["stable"][0]["version"], "v1")
        self.assertTrue(self.run_mode("schedule"))
        self.assertEqual(self.state["pending"]["version"], "v2")
        self.verify.side_effect = None
        self.assertFalse(self.run_mode("schedule"))
        self.assertIsNone(self.state["pending"])
        self.assertEqual(self.state["stable"][0]["version"], "v2")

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
        self.verify.side_effect = RuntimeError("stale")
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
        self.verify.side_effect = RuntimeError("stale")
        self.assertTrue(self.run_mode("push"))
        self.assertEqual(self.state["pending"]["key"], self.state["stable"][0]["key"])

    def test_old_backups_restore_exactly_and_new_releases_require_all_profiles(self):
        self.deploy("push")
        site = self.root / "original"
        report = self.v.read(self.state["stable"][0], site)
        for name in ("LimbusStory-Direct-Compat.module", "LimbusStory-Direct-Apple.module",
                     "LimbusStory-Direct-Native.module"):
            self.assertEqual((site / name).read_bytes(), (sync.ROOT / name).read_bytes())
            del report["files"][name]
            with self.assertRaises(ValueError):
                p.queue(self.v, site, report)
            with self.assertRaises(ValueError):
                stable.pack(site, report)
            (site / name).unlink()
            if name == "LimbusStory-Direct-Compat.module":
                seven = stable.pack(site, report)
                old_ab = self.root / "legacy-ab"
                self.assertEqual(stable.unpack(seven, stable.filename(seven), old_ab), report)
                self.assertEqual(stable.pack(old_ab, report), seven)
                self.assertEqual(set(report["files"]), set(AB_FILES))
        raw = stable.pack(site, report)
        old = self.root / "legacy"
        self.assertEqual(stable.unpack(raw, stable.filename(raw), old), report)
        self.assertEqual(stable.pack(old, report), raw)
        self.assertEqual({f.relative_to(old).as_posix() for f in old.rglob("*") if f.is_file()},
                         set(LEGACY_FILES))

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
        self.deploy("push")
        record = self.state["stable"][0]
        old_site = self.root / "old-installer"
        report = self.v.read(record, old_site)
        for name in sync.SITE_PROFILES:
            (old_site / name).unlink()
        (old_site / sync.MODULE).write_bytes((sync.ROOT / "upstream-direct.txt").read_bytes())
        report["files"] = fingerprints(old_site, LEGACY_FILES)
        old_key = self.v.upload(stable.pack(old_site, report))
        self.v.save(stable=[{**record, "key": old_key}])
        self.release(2)
        self.deploy()
        self.assertTrue(self.run_mode("restore-2"))
        self.assertNotEqual(self.state["pending"]["key"], old_key)
        self.assertTrue(self.state["pending"]["hold"])
        self.assertIn(old_key, self.blobs)
        for name in sync.LIMITS:
            path = "download/" + name
            self.assertEqual((self.site / path).read_bytes(), (old_site / path).read_bytes())
        for name in (sync.MODULE, sync.ALIAS, *sync.SITE_PROFILES):
            self.assertEqual((self.site / name).read_bytes(), (sync.ROOT / name).read_bytes())
        self.assertIn("<strong>v1</strong>", (self.site / "index.html").read_text(encoding="utf-8"))
        p.finish(self.v)
        self.assertTrue(self.state["held"])
        self.assertEqual(self.state["stable"][0]["version"], "v1")

    def test_pending_restore_with_retired_auth_rules_must_be_refreshed_before_promotion(self):
        original = self.deploy("push")
        active = self.state["stable"][0]
        site = self.root / "previous-rules"
        report = self.v.read(active, site)
        # A complete eight-file archive can still contain a retired authentication route.
        (site / sync.SITE_PROFILES[0]).write_bytes((sync.ROOT / "upstream-direct.txt").read_bytes())
        report["files"] = fingerprints(site)
        obsolete = self.v.upload(stable.pack(site, report))
        pending = {**active, "key": obsolete, "hold": True}
        self.v.save(pending=pending)
        self.verify.reset_mock()
        with self.assertRaisesRegex(ValueError, "obsolete"):
            self.run_mode("check")
        self.assertEqual(self.state["pending"], pending)
        self.verify.assert_not_called()
        self.assertTrue(self.run_mode("schedule"))
        self.assertEqual(fingerprints(self.site), original)
        self.assertTrue(self.state["pending"]["hold"])
        self.assertNotEqual(self.state["pending"]["key"], obsolete)
        p.finish(self.v)
        self.assertTrue(self.state["held"])
        self.assertIsNone(self.state["pending"])
        self.assertEqual(self.verify.call_args.args[1], original)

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


if __name__ == "__main__":
    unittest.main()
