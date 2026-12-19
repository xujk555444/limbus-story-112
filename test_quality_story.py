"""Exercise semantic checks with both real builder output and rehashed corruptions."""

import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import build_story as build
from quality_story import audit, review_reasons, summary


STORY = "StoryData/JP_S1.json"
DIALOGUE = "RPGSystem/JP_rpg-loc-dialogue-floor-1.json"
NARRATION = "RPGSystem/JP_rpg-loc-narration-floor-1.json"
CHOICE = "RPGSystem/JP_rpg-loc-dialogue-choice-floor-1.json"
OTHER = "JP_UISkills.json"


def write_pack(folder, entries, version=1):
    index = {}
    with ZipFile(folder / build.ARCHIVE, "w") as archive:
        for name, raw in entries.items():
            archive.writestr(build.ROOT + name, raw)
            index[build.PREFIX + name] = {"Crc": 0, "Hash": build.digest(raw), "Size": len(raw)}
    (folder / build.MANIFEST).write_bytes(build.serialize({"Version": version, "Files": index}))


def data(*rows):
    return build.serialize({"dataList": rows})


class QualityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "upstream"
        self.dst = Path(tmp.name) / "rebuilt"
        self.src.mkdir()
        self.dst.mkdir()
        self.entries = {
            STORY: data({"id": 1, "content": "原文"}, {"id": 2}),
            DIALOGUE: data({"texts": [{"text": "对白", "speaker": "名"}]}),
            NARRATION: data({"texts": [{"text": "旁白"}]}),
            CHOICE: data({"key": "dialogue", "text": "选择"}),
            OTHER: data({"content": "技能"}),
        }

    def rebuild(self):
        write_pack(self.src, self.entries)
        build.build(self.src, self.dst)
        return dict(build.verified_files(self.dst / build.ARCHIVE,
                                         build.load_manifest(self.dst / build.MANIFEST)))

    def test_boundaries_exclusions_and_categories(self):
        texts = ["字" * n for n in (32, 33, 44, 45, 54, 55)]
        texts += ["<color=#ffffff>" + "字" * 30 + "ABC</color>", "<ruby>注音</ruby>",
                  "<size=112%>原有标签</size>", "甲\n乙", "第{0}次", "English", ""]
        self.entries[STORY] = data(*({"content": text} for text in texts))
        self.rebuild()
        result = audit(self.src, self.dst)
        self.assertEqual(result["files"], 5)
        self.assertEqual(result["changed_files"], 3)
        self.assertEqual(result["counts"], {"112": 4, "108": 2, "104": 2})
        self.assertEqual(result["eligible"], 13)
        self.assertEqual(result["coverage"], 61.54)
        self.assertEqual(result["excluded"], dict(long=1, size=1, ruby=1, newline=1, placeholder=1))
        self.assertEqual(result["categories"]["dialogue"]["eligible"], 1)
        self.assertEqual(result["warnings"], [])
        self.assertNotIn("原有标签", json.dumps(result, ensure_ascii=False))
        self.assertIn("61.54%", summary(result))

    def test_rehashed_mutations_still_fail(self):
        self.entries[STORY] = data({"id": 1, "content": "原文"}, {"content": "甲\n乙"})
        valid = self.rebuild()
        for name, before, after in (
            (STORY, "原文", "篡改"), (STORY, "112%", "108%"),
            (STORY, "原文", "<size=112%>原文</size>"), (STORY, "</size>", ""),
            (STORY, "甲", "<size=112%>甲</size>"), (STORY, '"id": 1', '"id": true'),
            (DIALOGUE, "对白", "改写"), (DIALOGUE, "speaker", "speaker_2"),
            (NARRATION, "旁白", "替换"), (CHOICE, "选择", "变化"), (OTHER, "技能", "变动"),
        ):
            with self.subTest(name=name, before=before, after=after):
                tampered = valid[name].replace(before.encode(), after.encode())
                self.assertNotEqual(tampered, valid[name])
                write_pack(self.dst, {**valid, name: tampered})
                with self.assertRaises(ValueError):
                    audit(self.src, self.dst)

    def test_changed_version_missing_or_extra_file_and_corrupt_zip(self):
        valid = self.rebuild()
        write_pack(self.dst, valid, version=2)
        with self.assertRaisesRegex(ValueError, "manifest"):
            audit(self.src, self.dst)
        for files in ({**valid, "extra.json": data()}, {k: v for k, v in valid.items() if k != OTHER}):
            write_pack(self.dst, files)
            with self.assertRaises(ValueError):
                audit(self.src, self.dst)
        (self.dst / build.ARCHIVE).write_bytes(b"incomplete")
        with self.assertRaises(ValueError):
            audit(self.src, self.dst)

    def test_previous_release_unknown_structures_and_coverage_drop(self):
        self.rebuild()
        previous = audit(self.src, self.dst)
        self.assertFalse(audit(self.src, self.dst, previous)["warnings"])
        new = "StoryData/JP_S2.json"
        nested = "StoryData/new/JP_S3.json"
        self.entries[new] = data({"content": "字" * 57}, {"newText": "未识别"})
        self.entries[nested] = data({"content": "改版"})
        self.entries[DIALOGUE] = data({"text": "结构变化"})
        del self.entries[NARRATION]
        self.rebuild()
        result = audit(self.src, self.dst, previous)
        self.assertEqual(result["added"], [new])
        self.assertEqual(result["removed"], [NARRATION])
        self.assertEqual(result["unknown"], sorted([new, nested, DIALOGUE]))
        self.assertTrue(any("总体覆盖率" in msg for msg in result["warnings"]))
        self.assertTrue(any("RPG 旁白" in msg for msg in result["warnings"]))
        self.assertIn("需留意", summary(result))

    def test_release_review_includes_group_regressions_at_exact_boundaries(self):
        self.rebuild()
        base = audit(self.src, self.dst)
        old = {**base, "eligible": 100, "coverage": 98.15}
        for count, coverage, pause in ((91, 95.16, False), (90, 98.15, True), (100, 95.15, True)):
            with self.subTest(count=count, coverage=coverage):
                now = {**old, "eligible": count, "coverage": coverage}
                self.assertEqual(bool(review_reasons(now, old)), pause)
        smaller = {**base["categories"], "narration": {"eligible": 0, "coverage": 0}}
        reasons = review_reasons({**base, "categories": smaller}, base)
        self.assertEqual(len(reasons), 1)
        self.assertIn("RPG 旁白", reasons[0])
        unknown = {**base, "unknown": [DIALOGUE]}
        self.assertTrue(review_reasons(unknown, base))
        self.assertFalse(review_reasons(unknown, unknown))

    def test_choice_file_stays_byte_identical_even_with_nested_texts(self):
        self.entries[CHOICE] = data({"text": "选项", "texts": [{"text": "嵌套候选"}]})
        files = self.rebuild()
        self.assertEqual(files[CHOICE], self.entries[CHOICE])
        report = audit(self.src, self.dst)
        self.assertEqual(report["unknown"], [CHOICE])
        self.assertEqual(report["categories"]["dialogue"]["enlarged"], 1)
        self.assertIn(CHOICE, report["story_files"])
        # A rebuilt manifest must not hide even a whitespace change in a choice file.
        write_pack(self.dst, {**files, CHOICE: files[CHOICE] + b"\n"})
        with self.assertRaisesRegex(ValueError, "Choice"):
            audit(self.src, self.dst)

    def test_report_concentrated_kana_without_quoting_or_changing_text(self):
        self.entries[STORY] = data(*({"content": "<テスト物語>"} for _ in range(6)))
        self.entries[DIALOGUE] = data({"texts": [{"text": "<ruby=テスト>注音</ruby>し協会"}] * 6})
        self.entries[NARRATION] = data({"texts": [{"text": "テスト"}] + [{"text": "旁白"}] * 6})
        self.rebuild()
        result = audit(self.src, self.dst)
        self.assertEqual(result["kana_review"], {STORY: {"hits": 6, "total": 6}})
        self.assertFalse(review_reasons(result, {}))
        self.assertIn("假名", summary(result))
        self.assertNotIn("テスト", summary(result))
        self.assertEqual(result["categories"]["story"]["enlarged"], 6)
        self.assertEqual(audit(self.src, self.dst, result)["warnings"], [])
        # Backups made before this check still have to render during recovery.
        result.pop("kana_review")
        self.assertIn("剧情大字", summary(result))

    def test_mixed_width_keeps_sequential_rounding(self):
        # Twenty ASCII characters after 21 Han characters sum to just over 32.
        self.entries[STORY] = data({"content": "字" * 21 + "A" * 20},
                                   {"content": "A" * 20 + "字" * 21})
        files = self.rebuild()
        values = [row["content"] for row in json.loads(files[STORY])["dataList"]]
        self.assertTrue(values[0].startswith("<size=108%>"))
        self.assertTrue(values[1].startswith("<size=112%>"))
        audit(self.src, self.dst)


if __name__ == "__main__":
    unittest.main()
