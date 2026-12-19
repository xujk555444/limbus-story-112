"""Audit a rebuilt JP archive against its pristine upstream release before deployment."""

from collections import Counter
import json
from pathlib import Path
import re
from zipfile import BadZipFile
import zlib

from build_story import (ARCHIVE, MANIFEST, PREFIX, digest, load_manifest, require,
                         unique_object, verified_files)


# Keep the approved scope independent of the builder, including its width boundaries.
STORY = re.compile(r"StoryData/[^/]+\.json")
RPG = re.compile(r"RPGSystem/JP_rpg-loc-(dialogue|narration)-[^/]+\.json")
CHOICE = re.compile(r"RPGSystem/JP_rpg-loc-dialogue-choice-[^/]*\.json")
STYLE = re.compile(r"</?(?:color|b|i)(?:=[^>]*)?>", re.I)
HAN = re.compile(r"[\u3400-\u9fff]")
RUBY = re.compile(r"</?ruby\b", re.I)
SIZE = re.compile(r"</?size\b", re.I)
PLACEHOLDER = re.compile(r"\{[^}]*\}")
KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
RUBY_TAG = re.compile(r"<ruby\b[^<>]*>", re.I)
POSSIBLE_STORY = re.compile(
    r"(?:^|/)(?:story|dialogue|narration|cutscene)[^/]*/|storydata|rpg-loc-(?:dial|narr)", re.I)
METADATA = {"id", "d", "title", "place", "model", "teller"}
CATEGORIES = {"story": "剧情", "dialogue": "RPG 对白", "narration": "RPG 旁白"}
SKIPS = {"long": "超长", "newline": "手动换行", "ruby": "注音", "size": "已有字号",
         "placeholder": "占位符"}


def _classify(text):
    visible = STYLE.sub("", text) if "<" in text else text
    if not HAN.search(visible):
        return None
    if "\n" in text or "\r" in text:
        return "newline"
    if "<" in text:
        if RUBY.search(text):
            return "ruby"
        if SIZE.search(text):
            return "size"
    if "{" in text and PLACEHOLDER.search(text):
        return "placeholder"
    # Sequential addition preserves V2.1's rounding for mixed Chinese and ASCII.
    width = 0
    for char in visible:
        width += 0.55 if char.isascii() else 1
    for limit, scale in ((32, "112"), (44, "108"), (54, "104")):
        if width <= limit:
            return scale
    return "long"


def _fields(rows, name, category, unknown):
    """Visit only display fields. Never treat choice labels as dialogue."""
    for row in rows:
        require(isinstance(row, dict), f"Invalid story row in {name}")
        if category == "story":
            if "content" not in row and row.keys() - METADATA:
                unknown.add(name)
            if "content" in row:
                yield row, "content"
        elif "texts" in row and isinstance(row["texts"], list):
            for item in row["texts"]:
                require(isinstance(item, dict), f"Invalid RPG row in {name}")
                if "text" in item:
                    yield item, "text"
                else:
                    unknown.add(name)
        else:
            unknown.add(name)


def _same(left, right):
    # JSON equality must distinguish true from 1 and 1.0, even in metadata fields.
    def canonical(obj):
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return canonical(left) == canonical(right)


def _read(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)


def _compare(name, original, published, category, unknown, outcomes):
    source, result = _read(original), _read(published)
    require(isinstance(source, dict) and isinstance(source.get("dataList"), list),
            f"Invalid dataList in {name}")
    if CHOICE.fullmatch(name):
        require(original == published, f"Choice file changed in {name}")
        for row in source["dataList"]:
            require(isinstance(row, dict), f"Invalid choice row in {name}")
            if "texts" in row or not isinstance(row.get("text"), str):
                unknown.add(name)
        return 0, 0
    require(isinstance(result, dict) and isinstance(result.get("dataList"), list),
            f"Missing output dataList in {name}")
    src = _fields(source["dataList"], name, category, unknown)
    dst = _fields(result["dataList"], name, category, unknown)
    hits = total = 0
    for (before, key), (after, _) in zip(src, dst, strict=True):
        text = before[key]
        if not isinstance(text, str):
            unknown.add(name)
            continue
        if text.strip():
            total += 1
            # Strip pronunciation attributes only. Angle brackets also delimit actual dialogue.
            if KANA.search(text) and len(KANA.findall(RUBY_TAG.sub("", text))) >= 3:
                hits += 1
        kind = _classify(text)
        if kind is None:
            continue
        outcomes[kind] += 1
        if kind in SKIPS:
            continue
        # Remove exactly one expected outer tag, never strip tags from upstream text.
        prefix, suffix = f"<size={kind}%>", "</size>"
        value = after[key]
        require(isinstance(value, str) and value.startswith(prefix) and value.endswith(suffix),
                f"Missing or incorrect size tag in {name}")
        after[key] = value[len(prefix):-len(suffix)]
    require(_same(source, result), f"Unexpected translation, formatting or structure change in {name}")
    return hits, total


def _stats(outcomes):
    total = sum(outcomes.values())
    counts = {k: outcomes[k] for k in ("112", "108", "104")}
    changed = sum(counts.values())
    return {"eligible": total, "enlarged": changed, "counts": counts,
            "coverage": round(100 * changed / total, 2) if total else 0.0}


def _trends(label, now, old, reasons):
    if not old.get("eligible"):
        return
    if now["eligible"] * 10 <= old["eligible"] * 9:
        reasons.append(f'{label}含汉字条目从 {old["eligible"]:,} 条降至 {now["eligible"]:,} 条')
    # Compare at the precision of both published percentages, including exactly 3.00 points.
    if now["eligible"] and round(old.get("coverage", 0) - now["coverage"], 2) >= 3:
        reasons.append(f'{label}覆盖率从 {old["coverage"]:.2f}% 降至 {now["coverage"]:.2f}%')


def review_reasons(report, previous):
    """Only measurable regressions or newly unrecognized structures pause publication."""
    reasons = []
    unfamiliar = sorted(set(report["unknown"]) - set(previous.get("unknown", ())))
    if unfamiliar:
        reasons.append(f"新增 {len(unfamiliar)} 个未识别结构，涉及 " + "、".join(unfamiliar[:5]))
    _trends("总体", report, previous, reasons)
    for key, label in CATEGORIES.items():
        _trends(label, report["categories"][key], previous.get("categories", {}).get(key, {}), reasons)
    return reasons


def audit(source: Path, output: Path, previous: dict | None = None) -> dict:
    """Raise ValueError for integrity failures. Use warnings for scope or trend changes."""
    try:
        expected = load_manifest(source / MANIFEST)
        actual = load_manifest(output / MANIFEST)
        originals = dict(verified_files(source / ARCHIVE, expected))
        files, changed = len(originals), 0
        targets, unknown = set(), set()
        kana_review = {}
        sections = {k: Counter() for k in CATEGORIES}
        for name, raw in verified_files(output / ARCHIVE, actual):
            require(name in originals, f"Unexpected file {name}")
            original = originals.pop(name)
            rpg = RPG.fullmatch(name)
            if STORY.fullmatch(name) or rpg:
                targets.add(name)
                section = rpg[1] if rpg else "story"
                hits, total = _compare(name, original, raw, section, unknown, sections[section])
                if hits >= 5 and hits * 2 >= total:
                    kana_review[name] = {"hits": hits, "total": total}
                if raw != original:
                    changed += 1
                    expected["Files"][PREFIX + name].update(Hash=digest(raw), Size=len(raw))
            else:
                require(raw == original, f"Non-story file changed in {name}")
                if POSSIBLE_STORY.search(name):
                    unknown.add(name)
        require(not originals, "Output is missing upstream files")
        require(_same(expected, actual), "Unexpected manifest metadata change")
    except (BadZipFile, zlib.error, EOFError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid localization data or archive") from exc

    totals = sum(sections.values(), Counter())
    report = _stats(totals)
    require(report["enlarged"] > 0, "No eligible text enlarged")
    warnings = []
    baseline = previous or {}
    prior = set(baseline.get("story_files", targets))
    report.update(files=files, changed_files=changed, story_files=sorted(targets),
                  added=sorted(targets - prior), removed=sorted(prior - targets),
                  unknown=sorted(unknown), warnings=warnings, kana_review=kana_review,
                  excluded={k: totals[k] for k in SKIPS},
                  categories={k: _stats(v) for k, v in sections.items()})
    warnings.extend(review_reasons(report, baseline))
    if unknown and set(baseline.get("unknown", ())) & unknown:
        warnings.append("仍有此前已记录的未识别剧情结构，请查看报告中的 unknown")
    new_kana = kana_review.keys() - (baseline.get("kana_review") or {}).keys()
    if new_kana:
        warnings.append(f"发现 {len(new_kana)} 个新增或首次记录的假名集中剧情文件，请核对上游文本。")
    return report


def summary(report: dict) -> str:
    """Markdown for a GitHub Actions job summary. Never publish dialogue excerpts."""
    lines = [
        "### 剧情大字质量检查",
        f'资源共 {report["files"]:,} 个文件，调整 {report["changed_files"]:,} 个。'
        f'与基线相比，剧情文件新增 {len(report["added"])} 个，移除 {len(report["removed"])} 个。',
        "",
        "| 范围 | 含汉字条目 | 放大 | 字号覆盖率 | 112% | 108% | 104% |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, stats in [("合计", report)] + [(v, report["categories"][k]) for k, v in CATEGORIES.items()]:
        counts = stats["counts"]
        lines.append(f'| {label} | {stats["eligible"]:,} | {stats["enlarged"]:,} | {stats["coverage"]:.2f}% '
                     f'| {counts["112"]:,} | {counts["108"]:,} | {counts["104"]:,} |')
    lines.extend(["", "保留原排版的条目包括 " +
                  "、".join(f'{label} {report["excluded"][k]:,} 条' for k, label in SKIPS.items()) + "。",
                  "", "译文、字号标签、特殊排版、非剧情文件及资源清单核验通过。"])
    if review := report.get("kana_review"):
        lines.extend(["", f"#### 需核对上游原文的剧情文件（{len(review)} 个）",
                      "下列文件中，至少一半的非空正文各含 3 个或更多假名，且命中不少于 5 条。"
                      "字号覆盖率不代表汉化完成度，也无法据此判断游戏是否调用该文件。"])
        for name, item in sorted(review.items())[:5]:
            lines.append(f'- `{name}`　{item["hits"]}/{item["total"]} 条')
    if report["warnings"]:
        lines.extend(["", "#### 需留意", ""])
        lines.extend("- " + text for text in report["warnings"])
        lines.extend(f"- `{name}`" for name in report["unknown"][:5])
    return "\n".join(lines) + "\n"
