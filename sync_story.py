"""Check the public upstream release and stage a verified, self-contained Pages site."""
import hashlib
from html import escape
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import build_story
from package_installer import MODULE
from quality_story import audit
from verify_story import RETIRED_MODULES, fingerprints

ROOT = Path(__file__).resolve().parent
PROJECT = "ghcruise/LimbusCompany-IOS-Localization"
LATEST = f"https://api.github.com/repos/{PROJECT}/releases/latest"
SITE = "https://xujk555444.github.io/limbus-story-112/"
LIMITS = {"manifest.json": 8 << 20, "localize_jp.zip": 32 << 20}
MARKER = re.compile(r'<meta name="story-source" content="[a-f0-9]{24}">')
RELEASE_SLOT = "<!-- story-release -->"
LAUNCH_ZIP_SHA256 = "65d948d586be3ebb8b323838f06214f372b0b65a5feb1240020e0a28dd8a9dc2"


def fetch(url, cap):
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "limbus-story-112", "Cache-Control": "no-cache"})
            # Use the workflow's API quota for this fixed endpoint only, never for downloads.
            if url == LATEST and (token := os.environ.get("GH_TOKEN")):
                request.add_unredirected_header("Authorization", "Bearer " + token)
            with urlopen(request, timeout=40) as response:
                data = response.read(cap + 1)
                if not data or len(data) > cap:
                    raise ValueError("Unexpected response size")
                return data
        except (OSError, HTTPException) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and 400 <= exc.code < 500 and exc.code != 408):
                raise
            time.sleep(3 * (attempt + 1))


def latest():
    info = json.loads(fetch(LATEST, 2 << 20))
    if info["draft"] or info["prerelease"]:
        raise ValueError("Expected a published release")
    assets = {asset["name"]: asset for asset in info["assets"] if asset["name"] in LIMITS}
    digests = []
    for name, cap in LIMITS.items():
        item = assets[name]
        if (not re.fullmatch("sha256:[a-f0-9]{64}", item["digest"] or "")
                or not 0 < item["size"] <= cap
                or not item["browser_download_url"].startswith(f"https://github.com/{PROJECT}/releases/download/")
                or not item["browser_download_url"].endswith("/" + name)):
            raise ValueError(f"Unverified upstream asset: {name}")
        digests.append(bytes.fromhex(item["digest"][7:]))
    stamp = hashlib.sha256(b"".join(digests)).hexdigest()[:24]
    version = info.get("name") or info["tag_name"]
    if not re.fullmatch(r"[A-Za-z0-9._+ -]{1,100}", version):
        version = stamp
    return assets, stamp, version


def stage(site, release, previous=None):
    assets, stamp, version = release
    marker = f'<meta name="story-source" content="{stamp}">'
    template = (ROOT / "index.html").read_text(encoding="utf-8")
    if len(MARKER.findall(template)) != 1 or template.count(RELEASE_SLOT) != 1:
        raise ValueError("Missing or duplicate release marker")
    site.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=site.parent) as tmp:
        for name, cap in LIMITS.items():
            asset = assets[name]
            content = fetch(asset["browser_download_url"], cap)
            if len(content) != asset["size"] or "sha256:" + hashlib.sha256(content).hexdigest() != asset["digest"]:
                raise ValueError(f"Invalid release asset: {name}")
            (Path(tmp) / name).write_bytes(content)
        return build_site(Path(tmp), site, marker, version, stamp, template, previous)


def preserve_launch_files(target):
    """Keep the exact V2.1 download even if the local DEFLATE implementation changes."""
    frozen = ROOT / "download"
    archive = frozen / build_story.ARCHIVE
    rebuilt = target / build_story.ARCHIVE
    if (target / build_story.MANIFEST).read_bytes() != (frozen / build_story.MANIFEST).read_bytes():
        raise ValueError("V2.1 baseline mismatch: manifest.json")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != LAUNCH_ZIP_SHA256:
            raise ValueError("V2.1 reference ZIP changed")
    with rebuilt.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() == LAUNCH_ZIP_SHA256:
            return
    manifest = build_story.load_manifest(frozen / build_story.MANIFEST)

    def contents(path):
        # The game's manifest normalizes line endings. Compare the actual uncompressed bytes.
        return {name: hashlib.sha256(raw).digest()
                for name, raw in build_story.verified_files(path, manifest)}

    if contents(archive) != contents(rebuilt):
        raise ValueError("V2.1 baseline mismatch: ZIP contents")
    shutil.copyfile(archive, rebuilt)


def build_site(source, site, marker, version, stamp, template, previous):
    target = site / "download"
    target.mkdir()
    build_story.build(source, target)
    quality = audit(source, target, previous)
    # Freeze V2.1's launch snapshot when rebuilding that exact upstream release.
    if marker in template:
        preserve_launch_files(target)
    write_installer(site, marker, version, template)
    return {"audit": quality, "files": fingerprints(site), "source": stamp, "version": version}


def write_installer(site, marker, version, template):
    """Use the reviewed modules even when rolling the translation data back."""
    if not MARKER.fullmatch(marker) or len(MARKER.findall(template)) != 1 or template.count(RELEASE_SLOT) != 1:
        raise ValueError("Invalid installer release marker")
    shutil.copyfile(ROOT / MODULE, site / MODULE)
    # Stamp the paired release, never a live 'latest' lookup that could outpace deployment.
    page = MARKER.sub(marker, template).replace(
        RELEASE_SLOT, f"<p>本站资源包 <strong>{escape(version)}</strong>（非手机模块版本）</p>")
    (site / "index.html").write_bytes(page.encode("utf-8"))


def restore_installer(site, report):
    """Keep the archived translation pair, but never republish historical auth routing."""
    for name in RETIRED_MODULES:
        if name in report["files"]:
            (site / name).unlink()
    marker = f'<meta name="story-source" content="{report["source"]}">'
    write_installer(site, marker, report["version"], (ROOT / "index.html").read_text(encoding="utf-8"))
    files = fingerprints(site)
    for name in LIMITS:
        path = "download/" + name
        if files[path] != report["files"][path]:
            raise ValueError("Restored download changed")
    return {**report, "files": files}
