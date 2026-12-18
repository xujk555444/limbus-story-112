"""Offline release checks and a paired build/audit benchmark. Run from the Git root."""

import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
PYTHON = [sys.executable, "-B", "-X", "utf8"]
METRICS = ("build_ms", "audit_ms", "zip_bytes")


def git(*args):
    return subprocess.check_output(["git", *args])


def baseline(ref):
    if not ref:
        ref = "HEAD" if git("status", "--porcelain") else "HEAD^"
    if ref == "0" * 40:  # first push of an existing branch
        ref = "HEAD^"
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def fixture(source):
    import build_story as build
    from test_quality_story import write_pack

    snapshot = ROOT / "download"
    manifest = build.load_manifest(snapshot / build.MANIFEST)
    # Check the whole snapshot, but keep only the sampled files in memory.
    strides = {"StoryData/": 16, "RPGSystem/JP_rpg-loc-dialogue-": 5,
               "RPGSystem/JP_rpg-loc-narration-": 3, "PersonalityVoiceDlg/": 20}
    selected = set()
    for prefix, stride in strides.items():
        names = sorted(key[len(build.PREFIX):] for key in manifest["Files"]
                       if key.startswith(build.PREFIX + prefix))
        if not names:
            raise ValueError(f"Missing sample group: {prefix}")
        selected.update(names[::stride])
    expected = {name: raw for name, raw in build.verified_files(snapshot / build.ARCHIVE, manifest)
                if name in selected}
    # The frozen snapshot is already enlarged. Undo only the sampled outer tags in memory.
    inputs = {name: re.sub(rb"<size=(?:112|108|104)%>(.*?)</size>", rb"\1", raw)
              if build.TARGET.fullmatch(name) else raw for name, raw in expected.items()}
    write_pack(source, inputs)
    return expected


def measure(source, output):
    # Each worker imports just one revision. Exclude interpreter start and fixture I/O.
    sys.path.insert(0, str(Path.cwd()))
    import build_story
    import quality_story

    start = perf_counter()
    build_story.build(source, output)
    built = perf_counter()
    report = quality_story.audit(source, output)
    done = perf_counter()
    print(json.dumps(dict(build_ms=(built - start) * 1000, audit_ms=(done - built) * 1000,
                          zip_bytes=(output / build_story.ARCHIVE).stat().st_size,
                          enlarged=report["enlarged"])))


def trial(code, source, expected):
    import build_story as build

    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        result = subprocess.check_output(
            [*PYTHON, "-I", str(Path(__file__).resolve()), "--measure", str(source), tmp],
            cwd=code, timeout=120)
        manifest = build.load_manifest(Path(tmp) / build.MANIFEST)
        actual = dict(build.verified_files(Path(tmp) / build.ARCHIVE, manifest))
        if actual != expected:
            names = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
            raise ValueError(f"Sample round trip differs: {names[:3]}")
        return json.loads(result)


def compare(old, new):
    rows, warnings = [], []
    for key in METRICS:
        before, after = (median(r[key] for r in runs) for runs in (old, new))
        delta = after - before
        digits = 0 if key == "zip_bytes" else 2
        rows.append(f"| {key} | {before:.{digits}f} | {after:.{digits}f} | {delta / before:+.1%} |")
        if key == "zip_bytes":
            slow = delta * 20 >= before
        else:
            slow = delta >= 10 and delta * 5 >= before
        if slow:
            warnings.append(key)
    return rows, warnings


def paired_runs(previous, source, expected):
    runs = [[], []]
    for i in range(5):
        for side in (i % 2, 1 - i % 2):
            runs[side].append(trial((previous, ROOT)[side], source, expected))
        if i == 2 and not compare(*runs)[1]:
            break
    return runs


def benchmark(base, temp):
    previous, source = temp / "previous", temp / "input"
    source.mkdir()
    with ZipFile(BytesIO(git("archive", "--format=zip", base, "--", "*.py"))) as archive:
        archive.extractall(previous)
    expected = fixture(source)
    runs = paired_runs(previous, source, expected)
    rows, warnings = compare(*runs)
    counts = {r["enlarged"] for group in runs for r in group}
    if len(counts) != 1 or not all(counts):
        raise ValueError(f"Inconsistent enlarged counts: {counts}")
    lines = [f"### 离线检查通过 · 基线 {base[:10]}",
             f"样本 {len(expected)} 个文件，放大 {counts.pop()} 条，逐文件还原一致。"
             f"每版 {len(runs[0])} 轮，取中位数。", "",
             "| 指标 | 上一版 | 本次 | 变化 |", "|---|---:|---:|---:|", *rows]
    if warnings:
        message = "复测后仍需排查 " + ", ".join(warnings)
        print("::warning::" + message)
        lines.extend(["", message])
    summary = "\n".join(lines) + "\n"
    print(summary)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as stream:
            print(summary, file=stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--base", help="Git commit to compare against")
    mode.add_argument("--verify-only", action="store_true", help="Single-revision checks for scheduled jobs")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ required")
    base = None if args.verify_only else baseline(args.base)
    if base:
        print(f"Python {sys.version.split()[0]} | {git('--version').decode().strip()} | base {base[:10]}",
              flush=True)
    for path in ROOT.glob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
    subprocess.run([*PYTHON, "-m", "unittest", "discover", "-b"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="story-bench-") as tmp:
        if base:
            benchmark(base, Path(tmp))
        else:
            source = Path(tmp) / "input"
            source.mkdir()
            expected = fixture(source)
            result = trial(ROOT, source, expected)
            if not result["enlarged"]:
                raise ValueError("No enlarged dialogue in verification sample")
            print(f"单版校验通过，{len(expected)} 份样本逐字节还原一致。")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--measure"]:
        measure(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
