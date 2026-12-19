"""Read every published file back from its normal Pages URL."""
import hashlib
from http.client import HTTPException, IncompleteRead
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import BadZipFile
from zlib import error as ZlibError

import build_story as build
from package_installer import MODULE


# Preserve exact ordering for historical archive verification only.
V2_MODULES = ("LimbusStory-Direct-v2.module", "LimbusCompanyIOSLocalization-direct.module")
AB_MODULES = ("LimbusStory-Direct-Apple.module", "LimbusStory-Direct-Native.module")
RETIRED_MODULES = (*V2_MODULES, *AB_MODULES)
DOWNLOADS = {
    "download/" + build.MANIFEST: 8 << 20,
    "download/" + build.ARCHIVE: 32 << 20,
}
LIMITS = {"index.html": 1 << 20, **dict.fromkeys(V2_MODULES, 1 << 20),
          **dict.fromkeys((*AB_MODULES, MODULE), 64 << 10), **DOWNLOADS}
FILES = ("index.html", MODULE, *DOWNLOADS)
PREVIOUS_FILES = ("index.html", *RETIRED_MODULES, MODULE, *DOWNLOADS)
AB_FILES = ("index.html", *RETIRED_MODULES, *DOWNLOADS)
LEGACY_FILES = ("index.html", *V2_MODULES, *DOWNLOADS)
LAYOUTS = (FILES, PREVIOUS_FILES, AB_FILES, LEGACY_FILES)


class LiveMismatch(RuntimeError):
    """Every attempt received a different file than expected or an explicit 404."""


class _WrongFile(ValueError):
    """A completed transfer whose size or digest does not match the candidate."""


def release_files(expected):
    """Accept only the exact layouts released by this project, in archive order."""
    if isinstance(expected, dict):
        for paths in LAYOUTS:
            if expected.keys() == set(paths):
                return paths
    raise ValueError("发布文件清单不完整")


def fingerprints(site: Path, paths=FILES) -> dict:
    """Record the exact bytes staged for release, ignoring unrelated files."""
    result = {}
    for name in paths:
        limit = LIMITS[name]
        with (site / name).open("rb") as stream:
            raw = stream.read(limit + 1)
        if not 0 < len(raw) <= limit:
            raise ValueError(f"{name} 大小异常")
        result[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    return result


def _readback(site_url, expected):
    # A socket timeout alone cannot stop a slow trickle of small chunks.
    deadline = time.monotonic() + 60
    with tempfile.TemporaryDirectory() as temp:
        for name in release_files(expected):
            entry = expected[name]
            size = entry["size"]
            request = Request(site_url.rstrip("/") + "/" + name,
                              headers={"User-Agent": "limbus-story-112", "Accept-Encoding": "identity"})
            data = bytearray()
            with urlopen(request, timeout=15) as response:
                if getattr(response, "status", 200) != 200:
                    raise HTTPException(f"{name} 未返回完整文件")
                while len(data) <= size:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"{name} 回读超时")
                    chunk = response.read1(min(65536, size + 1 - len(data)))
                    if not chunk:
                        if getattr(response, "length", 0):
                            raise IncompleteRead(b"", response.length)
                        break
                    data.extend(chunk)
            if len(data) != size:
                raise _WrongFile(f"{name} 大小不符，预期 {size}，实际读取 {len(data)}")
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise _WrongFile(f"{name} SHA-256 不符")
            if name.startswith("download/"):
                (Path(temp) / Path(name).name).write_bytes(data)
        manifest = build.load_manifest(Path(temp) / build.MANIFEST)
        count = sum(1 for _ in build.verified_files(Path(temp) / build.ARCHIVE, manifest))
        print(f"线上 {len(expected)} 个文件的大小和 SHA-256 一致，清单与语言包内 {count} 个文件逐一匹配。")


def verify(site_url: str, expected: dict, delays=(30, 90, 180)) -> int:
    """Return the successful attempt number. Never mix files from different attempts."""
    release_files(expected)
    for name, entry in expected.items():
        if (not isinstance(entry, dict) or type(entry.get("size")) is not int
                or not 0 < entry["size"] <= LIMITS[name]
                or not isinstance(entry.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise ValueError(f"{name} 校验信息无效")
    mismatches_only = True
    for attempt, delay in enumerate((0, *delays), 1):
        if delay:
            print(f"等待 {delay} 秒后重新回读全部线上文件。", flush=True)
            time.sleep(delay)
        try:
            _readback(site_url, expected)
            return attempt
        except (OSError, HTTPException, ValueError, BadZipFile, ZlibError, KeyError, TypeError) as exc:
            if isinstance(exc, HTTPError):
                mismatches_only &= exc.code == 404
                exc.close()
            elif not isinstance(exc, _WrongFile):
                mismatches_only = False
            print(f"第 {attempt} 次线上校验失败，{exc}", flush=True)
            if attempt > len(delays):
                failure = LiveMismatch if mismatches_only else RuntimeError
                raise failure(f"线上校验连续 {attempt} 次未通过，{exc}") from exc
