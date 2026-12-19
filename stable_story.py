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
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile, ZipInfo

from build_story import ARCHIVE, MANIFEST, load_manifest, require, verified_files
from verify_story import LAYOUTS, fingerprints, release_files

TITLE = "Story V2.2 backups (managed draft)"
TAG = "story-v22-backups"
BUNDLE = re.compile(r"story22-[0-9a-f]{64}\.zip")
LIMIT = 48 << 20


class _RejectUploadRedirect(HTTPRedirectHandler):
    """GitHub's release upload is a single POST. Never follow or replay it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


open_upload = build_opener(_RejectUploadRedirect).open


def pack(site: Path, report: dict):
    """Preserve the exact file order of both current and historical releases."""
    paths = release_files(report["files"])
    # Pages uploads the entire directory, not just the paths in the report.
    require({p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()} == set(paths),
            "Unreported release file")
    buf = BytesIO()
    metadata = json.dumps(report, sort_keys=True, ensure_ascii=False).encode()
    with ZipFile(buf, "w") as z:
        for path in (*paths, "report.json"):
            entry = ZipInfo(path)
            # Match the existing Linux archives even when rebuilding on Windows.
            entry.create_system = 3
            z.writestr(entry, metadata if path == "report.json" else (site / path).read_bytes())
    return buf.getvalue()


def filename(data):
    return "story22-" + hashlib.sha256(data).hexdigest() + ".zip"


def unpack(data: bytes, key: str, site: Path):
    require(filename(data) == key and 0 < len(data) <= LIMIT, "Backup digest or size mismatch")
    with ZipFile(BytesIO(data)) as z:
        require(any(z.namelist() == [*layout, "report.json"] for layout in LAYOUTS) and
                sum(item.file_size for item in z.infolist()) <= LIMIT, "Invalid backup contents")
        report = json.loads(z.read("report.json"))
        paths = release_files(report["files"])
        require(z.namelist() == [*paths, "report.json"], "Backup layout differs from report")
        (site / "download").mkdir(parents=True, exist_ok=False)
        for path in paths:
            (site / path).write_bytes(z.read(path))
    require(fingerprints(site, paths) == report["files"], "Backup does not match verified report")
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
        for slot, item in enumerate(vault.retained(), 1):
            require(BUNDLE.fullmatch(item["key"]), "Unexpected backup key")
            if not vault.available(item["key"]):
                label = f"restore-{slot}" if slot <= len(state["stable"]) else "待确认发布"
                print(f"::warning::{label} 的备份缺失或损坏，其他编号仍可独立恢复。")
        return vault

    def retained(self):
        return self.state["stable"] + ([self.state["pending"]] if self.state["pending"] else [])

    def available(self, key):
        asset = self.assets.get(key, {})
        size = asset.get("size")
        return (BUNDLE.fullmatch(key) is not None and asset.get("state") == "uploaded"
                and asset.get("id") is not None and type(size) is int and 0 < size <= LIMIT
                and asset.get("digest") == "sha256:" + key[8:-4])

    def check(self, key):
        require(self.available(key), f"Missing or damaged backup: {key}")
        return self.assets[key]

    def read(self, record, target):
        asset = self.check(record["key"])
        report = unpack(api(f"/assets/{asset['id']}", binary=True), record["key"], target)
        require(record["source"] == report["source"] and record["version"] == report["version"]
                and record["index"] == report["files"]["index.html"]["sha256"],
                "Backup record does not match verified report")
        return report

    def save(self, **changes):
        state = {**self.state, **changes}
        result = api(f"/{self.release_id}", "PATCH", {"body": json.dumps(state, indent=2)})
        require(result["draft"] and json.loads(result["body"]) == state, "Could not persist backup state")
        self.state = state

    def upload(self, data):
        key = filename(data)
        require(0 < len(data) <= LIMIT, "Invalid backup size")
        # A disconnected upload can leave a zero-byte placeholder blocking this exact name.
        asset = self.assets.get(key, {})
        if (asset.get("state") == "starter" and asset.get("size") == 0
                and all(item["key"] != key for item in self.retained())):
            api(f"/assets/{asset['id']}", "DELETE")
            del self.assets[key]
        if key not in self.assets:
            repo = os.environ["GITHUB_REPOSITORY"]
            url = f"https://uploads.github.com/repos/{repo}/releases/{self.release_id}/assets?name={key}"
            request = Request(url, data=data, headers={"Content-Type": "application/zip"})
            request.add_unredirected_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
            with open_upload(request, timeout=100) as response:
                self.assets[key] = json.load(response)
        self.check(key)
        return key

    def prune(self):
        # Delete only our own unreferenced assets, after the new index has been acknowledged.
        keep = {item["key"] for item in self.retained()}
        for key, asset in list(self.assets.items()):
            if key not in keep and self.available(key):
                api(f"/assets/{asset['id']}", "DELETE")
                del self.assets[key]

    def promote(self, date):
        pending = self.state["pending"]
        self.check(pending["key"])
        record = {k: v for k, v in pending.items() if k not in ("hold", "recover")}
        # Restoring and resuming can change the report's comparison baseline
        # without changing the release. Keep one slot per upstream fingerprint.
        # A temporarily incomplete asset listing must not orphan a backup when space remains.
        stable = [record]
        seen = {record["source"]}
        for item in sorted(self.state["stable"], key=lambda s: not self.available(s["key"])):
            if item["source"] not in seen:
                stable.append(item)
                seen.add(item["source"])
            if len(stable) == 3:
                break
        self.save(stable=stable, checked=date, held=pending["hold"], pending=None)
        self.prune()
