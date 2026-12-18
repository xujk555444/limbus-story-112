"""Build and verify a mobile story-size variant from a matched localization release."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


MANIFEST = "manifest.json"
ARCHIVE = "localize_jp.zip"
ROOT = "LocalizeTemp_jp/"
PREFIX = "Assets/Resources_moved/Localize/jp/"
TARGET = re.compile(r"(?:StoryData/[^/]+|RPGSystem/JP_rpg-loc-(?:dialogue|narration)-[^/]+)\.json")
EXCLUDED = re.compile(r"</?(?:size|ruby)\b|[\r\n]|\{[^}]*\}", re.I)
FORMATTING = re.compile(r"</?(?:color|i|b)(?:=[^>]*)?>", re.I)
HAN = re.compile(r"[\u3400-\u9fff]")
MIB = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate JSON key")
    return result


def serialize(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def edit_dialogue(name, raw, counts):
    if not TARGET.fullmatch(name) or name.startswith("RPGSystem/JP_rpg-loc-dialogue-choice-"):
        return raw
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
    changed = False
    story = name.startswith("StoryData/")
    field = "content" if story else "text"
    for row in data["dataList"]:
        for item in ([row] if story else row.get("texts") or []):
            text = item.get(field)
            if not isinstance(text, str) or not text.strip() or EXCLUDED.search(text):
                continue
            visible = FORMATTING.sub("", text) if "<" in text else text
            if not HAN.search(visible):
                continue
            # Each character contributes at most one unit. Only longer lines need a scan.
            percent = 112
            if len(visible) > 32:
                # Match the original JavaScript's sequential floating-point addition.
                width = 0
                for character in visible:
                    width += 0.55 if character.isascii() else 1
                if width > 54:
                    continue
                percent = 112 if width <= 32 else 108 if width <= 44 else 104
            item[field] = f"<size={percent}%>{text}</size>"
            counts[percent] += 1
            changed = True
    return serialize(data) if changed else raw


def digest(raw):
    return hashlib.md5(raw.replace(b"\r\n", b"\n"), usedforsecurity=False).hexdigest()


def load_manifest(path):
    require(0 < path.stat().st_size <= 8 * MIB, "Invalid manifest size")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
    require(isinstance(data.get("Files"), dict), "Missing file index")
    return data


def preflight(path):
    # Limit the directory size before ZipFile builds its in-memory index.
    size = path.stat().st_size
    require(22 <= size <= 32 * MIB, "Invalid archive size")
    with path.open("rb") as stream:
        stream.seek(-22, 2)
        tag, disk, start, local, count, length, offset, comment = struct.unpack(
            "<4s4H2IH", stream.read(22)
        )
    require(tag == b"PK\x05\x06" and disk == start == comment == 0, "Unsupported ZIP footer")
    require(local == count and 0 < count <= 10000, "Invalid ZIP count")
    require(length <= 4 * MIB and offset + length == size - 22, "Invalid ZIP directory")
    return count


def verified_files(path, manifest):
    count = preflight(path)
    index = manifest["Files"]
    expected = {key[len(PREFIX):] for key in index if key.startswith(PREFIX)}
    seen = set()
    total = 0
    with ZipFile(path) as archive:
        require(len(archive.infolist()) == count == len(expected), "ZIP and manifest counts differ")
        for info in archive.infolist():
            name = info.orig_filename
            require(name == info.filename and name.startswith(ROOT), "Invalid ZIP root")
            name = name[len(ROOT):]
            require(re.fullmatch(r"[A-Za-z0-9_./-]+\.json", name), "Unsafe filename")
            require(all(part and not part.endswith(".") for part in name.split("/")), "Unsafe path")
            require(name in expected and name.casefold() not in seen, "Unlisted or duplicate file")
            seen.add(name.casefold())
            require(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG), "Non-regular entry")
            require(info.flag_bits & ~0x800 == 0, "Unsupported ZIP flags")
            require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED), "Unsupported compression")
            total += info.file_size
            require(info.file_size <= 4 * MIB and total <= 96 * MIB, "Unpacked size limit exceeded")
            raw = archive.read(info)  # zipfile verifies the actual CRC-32 on read.
            record = index[PREFIX + name]
            require(record["Crc"] == 0 and record["Size"] == info.file_size == len(raw),
                    f"Invalid Crc or Size for {name}")
            require(record["Hash"] == digest(raw), f"Hash mismatch for {name}")
            yield name, raw


def build(source, stage):
    manifest = load_manifest(source / MANIFEST)
    counts = Counter()
    changes = 0
    expected = {}
    with ZipFile(stage / ARCHIVE, "w", compression=ZIP_DEFLATED, allowZip64=False) as output:
        for name, raw in verified_files(source / ARCHIVE, manifest):
            edited = edit_dialogue(name, raw, counts)
            if edited != raw:
                changes += 1
                manifest["Files"][PREFIX + name].update(Hash=digest(edited), Size=len(edited))
            expected[name] = hashlib.sha256(edited).digest()
            info = ZipInfo(ROOT + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, edited, compress_type=ZIP_DEFLATED, compresslevel=6)
    require(changes > 0, "No matching dialogue found")
    (stage / MANIFEST).write_bytes(serialize(manifest))
    saved = load_manifest(stage / MANIFEST)
    require(saved == manifest, "Reopened manifest differs")
    for name, raw in verified_files(stage / ARCHIVE, saved):
        require(hashlib.sha256(raw).digest() == expected.pop(name), f"Repacked data mismatch for {name}")
    require(not expected, "Repacked files missing")
    return changes, counts


def install(stage, output):
    # Both artifacts have passed verification. Roll back a partial replacement on I/O errors.
    backups = {}
    installed = []
    try:
        for filename in (ARCHIVE, MANIFEST):
            path = output / filename
            if path.exists() or path.is_symlink():
                require(path.is_file() and not path.is_symlink(), "Unexpected output type")
                backup = stage / ("previous-" + filename)
                path.replace(backup)
                backups[path] = backup
            (stage / filename).replace(path)
            installed.append(path)
    except BaseException:
        for path in installed:
            path.unlink(missing_ok=True)
        for path, backup in backups.items():
            backup.replace(path)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    source, output = args.input_dir.resolve(), args.output_dir.resolve()
    require(source.is_dir() and source != output, "Choose separate input and output directories")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix=".story-") as temp:
        stage = Path(temp)
        changes, counts = build(source, stage)
        install(stage, output)
    print(f"Modified {changes} files and {sum(counts.values())} lines. "
          f"112%: {counts[112]}, 108%: {counts[108]}, 104%: {counts[104]}. "
          "Verified all input and output files.")


if __name__ == "__main__":
    main()
