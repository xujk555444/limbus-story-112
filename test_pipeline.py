"""Simulate upgrades, drift, failed checks and recovery with real paired mini archives."""
import hashlib
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pipeline as p
import stable_story as stable
import sync_story as sync
from test_quality_story import write_pack, STORY, data
from verify_story import fingerprints


class DraftAPITests(unittest.TestCase):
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


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = {"schema": 2, "pending": None, "stable": [], "checked": ""}
        self.blobs = {}
        self.assets = {}
        self.v = stable.Vault(1, self.state, {})
        self.enterContext(patch("pipeline.note"))
        self.enterContext(patch("stable_story.api", side_effect=self.api))
        self.enterContext(patch("stable_story.urlopen", side_effect=self.upload))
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
        self.v.save(checked="")
        self.latest.side_effect = OSError("upstream offline")
        with self.assertRaises(OSError):
            self.run_mode("schedule")
        self.assertEqual(self.state["checked"], p.today())
        self.assertFalse(self.run_mode("check"))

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
        self.deploy("push")
        self.assertEqual(len(self.blobs), 3)

    def test_reject_broken_backup_and_invalid_restore(self):
        self.deploy("push")
        with self.assertRaisesRegex(ValueError, "empty"):
            self.run_mode("restore-2")
        key = self.state["stable"][0]["key"]
        self.blobs[key] = b"incomplete"
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_mode("restore-1")
        self.assertIsNone(self.state["pending"])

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
