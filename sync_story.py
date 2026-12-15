"""Check the public upstream release and stage a verified, self-contained Pages site."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PROJECT = "ghcruise/LimbusCompany-IOS-Localization"
LATEST = f"https://api.github.com/repos/{PROJECT}/releases/latest"
SITE = "https://xujk555444.github.io/limbus-story-112/"
LIMITS = {"manifest.json": 8 << 20, "localize_jp.zip": 32 << 20}
MARKER = re.compile(r'<meta name="story-source" content="[a-f0-9]{24}">')


def fetch(url, cap):
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "limbus-story-112", "Cache-Control": "no-cache"})
            with urlopen(request, timeout=40) as response:
                data = response.read(cap + 1)
                if not data or len(data) > cap:
                    raise ValueError("Unexpected response size")
                return data
        except (OSError, TimeoutError):
            if attempt == 2:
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
    return assets, f'<meta name="story-source" content="{stamp}">'


def sync(site, scheduled):
    assets, marker = latest()
    if scheduled:
        current = fetch(SITE + "index.html", 1 << 20).decode("utf-8")
        if marker in current:
            print("Release unchanged. No packaging or deployment needed.")
            return False
        if len(MARKER.findall(current)) != 1:
            raise ValueError("Cannot verify the current deployment")
    template = (ROOT / "index.html").read_text(encoding="utf-8")
    if len(MARKER.findall(template)) != 1:
        raise ValueError("Missing release marker")
    site.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=site.parent) as tmp:
        for name, cap in LIMITS.items():
            asset = assets[name]
            content = fetch(asset["browser_download_url"], cap)
            if len(content) != asset["size"] or "sha256:" + hashlib.sha256(content).hexdigest() != asset["digest"]:
                raise ValueError(f"Invalid release asset: {name}")
            (Path(tmp) / name).write_bytes(content)
        subprocess.run([sys.executable, "-B", str(ROOT / "build_story.py"), tmp, str(site / "download")], check=True)
    for name in ("LimbusStory-Direct-v2.module", "LimbusCompanyIOSLocalization-direct.module"):
        shutil.copyfile(ROOT / name, site / name)
    (site / "index.html").write_text(MARKER.sub(marker, template), encoding="utf-8")
    return True


if __name__ == "__main__":
    changed = sync(ROOT / "_site", os.environ.get("GITHUB_EVENT_NAME") == "schedule")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            print("changed=" + str(changed).lower(), file=stream)
