"""Compare the original Shadowrocket rules with a reviewed snapshot, never our fork."""
from difflib import unified_diff
import hashlib
from html import escape
from http.client import HTTPException
import os
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

BASELINE = Path(__file__).with_name("upstream-direct.txt")
PROJECT = "ghcruise/LimbusCompany-IOS-Localization"
MODULE = "LimbusCompanyIOSLocalization-direct.module"
URL = f"https://raw.githubusercontent.com/{PROJECT}/refs/heads/main/{MODULE}"
SOURCE = f"https://github.com/{PROJECT}/blob/main/{MODULE}"
LIMIT = 64 * 1024
AREAS = {
    "arguments": "模块参数与默认值",
    "host": "域名映射与 IP 优选",
    "rule": "直连与分流",
    "url rewrite": "登录转发与资源下载",
    "mitm": "HTTPS 解密范围",
    "script": "脚本",
}


def fetch():
    # The phone's original install link points to this file, independent of releases/latest.
    request = Request(URL, headers={"User-Agent": "limbus-story-112", "Cache-Control": "no-cache"})
    for attempt in range(2):
        try:
            with urlopen(request, timeout=8) as response:
                return response.read(LIMIT + 1)
        except (OSError, HTTPException):
            if attempt:
                raise
            time.sleep(2)


def rules(raw):
    if not 0 < len(raw) <= LIMIT or b"\x00" in raw:
        raise ValueError("Invalid module size or encoding")
    lines = []
    section = "arguments"
    has_rules = False
    for value in raw.decode("utf-8-sig").splitlines():
        line = value.strip()
        if not line or line.startswith((";", "//")):
            continue
        if line.startswith("#"):
            if not line.startswith("#!") or re.match(r"#!(?:name|desc|arguments-desc)\s*=", line, re.I):
                continue
        elif re.fullmatch(r"\[[^\[\]]+\]", line):
            section = line[1:-1].strip().lower()
            line = f"[{section}]"
        elif line.startswith("<"):
            raise ValueError("Unexpected markup in module")
        elif section != "arguments" and section in AREAS:
            has_rules = True
        lines.append((section, line))
    if not has_rules:
        raise ValueError("No recognizable module rules")
    return lines


def compare(baseline, current):
    old, new = rules(baseline), rules(current)
    before, after = [[line for _, line in entries] for entries in (old, new)]
    stamp = hashlib.sha256("\n".join(after).encode()).hexdigest()[:16]
    header = f"### [原作者直连模块]({SOURCE}) · 规则指纹 `{stamp}`"
    if before == after:
        return "same", header + "\n\n规则与已核对的原版一致。"

    affected = [label for key, label in AREAS.items()
                if [v for k, v in old if k == key] != [v for k, v in new if k == key]]
    if not affected or any(key not in AREAS for key, _ in old + new):
        affected.append("其他配置或段落顺序")
    diff = "\n".join(unified_diff(before, after, "已核对的原版", "当前原版", n=2, lineterm=""))
    if len(diff) > 6000:
        diff = diff[:6000] + "\n… 差异较长，完整内容见上方原版链接。"
    # Only escaped text goes to the summary. Never send upstream content to the runner console.
    return "changed", (f"{header}\n\n**规则有变化**，请核对{'、'.join(affected)}。"
                       "大字版模块未自动改写。确认兼容后再更新基准。\n\n"
                       f"<pre>{escape(diff)}</pre>")


def main():
    try:
        status, summary = compare(BASELINE.read_bytes(), fetch())
    except (OSError, HTTPException, ValueError) as error:
        status = "unknown"
        summary = (f"### [原作者直连模块]({SOURCE})\n\n**本次未能核实规则**"
                   f"（{type(error).__name__}）。请检查原版文件和网络，下一次运行会重查。")
    if status == "same":
        print("原作者直连模块规则未变。")
    elif status == "changed":
        print("::warning title=原作者模块规则有变化::请在运行摘要查看差异，当前大字版模块未改动。")
    else:
        print("::warning title=原作者模块检查未完成::无法核实原版规则，详见运行摘要。")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as stream:
            print(summary, file=stream)


if __name__ == "__main__":
    main()
