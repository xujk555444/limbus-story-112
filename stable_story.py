"""Keep up to three verified Pages bundles and one pending candidate in a draft release."""
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile, ZipInfo

from build_story import ARCHIVE, MANIFEST, load_manifest, require, verified_files
from verify_story import fingerprints

TITLE = "Story V2.2 backups (managed draft)"
TAG = "story-v22-backups"
BUNDLE = re.compile(r"story22-[0-9a-f]{64}\.zip")
FILES = ("index.html", "LimbusStory-Direct-v2.module", "LimbusCompanyIOSLocalization-direct.module",
         "download/manifest.json", "download/localize_jp.zip")
LIMIT = 48 << 20


def pack(site: Path, report: dict):
    """Archive only the five public files and their private quality report."""
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        for path in FILES:
            z.writestr(ZipInfo(path), (site / path).read_bytes())
        z.writestr(ZipInfo("report.json"), json.dumps(report, sort_keys=True, ensure_ascii=False).encode())
    return buf.getvalue()


def filename(data):
    return "story22-" + hashlib.sha256(data).hexdigest() + ".zip"


def unpack(data: bytes, key: str, site: Path):
    require(filename(data) == key and 0 < len(data) <= LIMIT, "Backup digest or size mismatch")
    with ZipFile(BytesIO(data)) as z:
        require(z.namelist() == [*FILES, "report.json"] and
                sum(item.file_size for item in z.infolist()) <= LIMIT, "Invalid backup contents")
        (site / "download").mkdir(parents=True, exist_ok=False)
        for path in FILES:
            (site / path).write_bytes(z.read(path))
        report = json.loads(z.read("report.json"))
    require(fingerprints(site) == report["files"], "Backup does not match verified report")
    directory = site / "download"
    count = sum(1 for _ in verified_files(directory / ARCHIVE, load_manifest(directory / MANIFEST)))
    require(count == report["audit"]["files"], "Backup file count mismatch")
    return report


def api(path, method="GET", payload=None, binary=False):
    # gh follows signed download redirects without forwarding credentials to storage hosts.
    args = ["gh", "api", "--method", method, f"repos/{os.environ['GITHUB_REPOSITORY']}/releases{path}"]
    if payload is not None:
        args += ["--input", "-"]
    if binary:
        args += ["-H", "Accept: application/octet-stream"]
    for attempt in range(3):
        try:
            raw = subprocess.run(args, input=None if payload is None else json.dumps(payload).encode(),
                                 stdout=subprocess.PIPE, check=True, timeout=100).stdout
            return raw if binary or not raw else json.loads(raw)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError):
            # Never replay a write when GitHub may already have applied it.
            if method != "GET" or attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


@dataclass
class Vault:
    release_id: int
    state: dict
    assets: dict

    @classmethod
    def open(cls):
        drafts = [r for r in api("?per_page=100") if r["name"] == TITLE or r["tag_name"] == TAG]
        if not drafts:
            state = {"schema": 2, "stable": [], "pending": None, "checked": ""}
            r = api("", "POST", {"tag_name": TAG, "name": TITLE, "draft": True,
                                 "body": json.dumps(state)})
        else:
            require(len(drafts) == 1, "Ambiguous backup release")
            r = drafts[0]
        require(r["draft"] and r["name"] == TITLE, "Backup release must remain a draft")
        state = json.loads(r["body"])
        require(state["schema"] == 2 and len(state["stable"]) <= 3, "Unexpected backup format")
        vault = cls(r["id"], state, {a["name"]: a for a in r["assets"]})
        for item in vault.retained():
            vault.check(item["key"])
        return vault

    def retained(self):
        return self.state["stable"] + ([self.state["pending"]] if self.state["pending"] else [])

    def check(self, key):
        asset = self.assets.get(key)
        require(BUNDLE.fullmatch(key) and asset and asset["state"] == "uploaded"
                and 0 < asset["size"] <= LIMIT and asset["digest"] == "sha256:" + key[8:-4],
                f"Missing or damaged backup: {key}")
        return asset

    def read(self, record, target):
        asset = self.check(record["key"])
        return unpack(api(f"/assets/{asset['id']}", binary=True), record["key"], target)

    def save(self, **changes):
        state = {**self.state, **changes}
        result = api(f"/{self.release_id}", "PATCH", {"body": json.dumps(state, indent=2)})
        require(result["draft"] and json.loads(result["body"]) == state, "Could not persist backup state")
        self.state = state

    def upload(self, data):
        key = filename(data)
        if key not in self.assets:
            require(len(data) <= LIMIT, "Backup too large")
            repo = os.environ["GITHUB_REPOSITORY"]
            url = f"https://uploads.github.com/repos/{repo}/releases/{self.release_id}/assets?name={key}"
            request = Request(url, data=data, headers={"Content-Type": "application/zip",
                              "Authorization": "Bearer " + os.environ["GH_TOKEN"]})
            with urlopen(request, timeout=100) as response:
                self.assets[key] = json.load(response)
        self.check(key)
        return key

    def prune(self):
        # Delete only our own unreferenced assets, after the new index has been acknowledged.
        keep = {item["key"] for item in self.retained()}
        for key, asset in list(self.assets.items()):
            if BUNDLE.fullmatch(key) and key not in keep:
                api(f"/assets/{asset['id']}", "DELETE")
                del self.assets[key]

    def promote(self, date):
        pending = self.state["pending"]
        record = {k: v for k, v in pending.items() if k != "hold"}
        # Restoring and resuming can change the report's comparison baseline
        # without changing the release. Keep one slot per upstream fingerprint.
        older = [s for s in self.state["stable"] if s["source"] != record["source"]]
        self.save(stable=[record, *older[:2]], checked=date, held=pending["hold"], pending=None)
        self.prune()
