"""Export the local Shadowrocket handoffs. Never modifies the Pages deployment."""
import argparse
from io import BytesIO
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
MODULE = "LimbusStory-Direct-v2.module"
ALIAS = "LimbusCompanyIOSLocalization-direct.module"
GUIDE = "安装说明.txt"
PACKAGE = "边狱公司-剧情大字-Shadowrocket直连.zip"
APPLE_GUIDE = "Apple登录直连说明.txt"
APPLE_PACKAGE = "边狱巴士-Apple登录-小火箭直连.zip"
APPLE_PROFILES = ("LimbusStory-Direct-Apple.module", "LimbusStory-Direct-Native.module")
COMPAT_PROFILE = "LimbusStory-Direct-Compat.module"
SITE_PROFILES = (*APPLE_PROFILES, COMPAT_PROFILE)


def apple_package():
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for name in (*SITE_PROFILES, APPLE_GUIDE):
            is_module = name in SITE_PROFILES
            source = ROOT / name if is_module else ROOT / "installer" / name
            entry = ZipInfo("Modules/" + name if is_module else name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, source.read_bytes(), compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def files():
    assets = {name: (ROOT / "installer" / name).read_bytes()
              for name in (GUIDE, "扫码安装.png", "小火箭直达二维码.png")}
    module = (ROOT / MODULE).read_bytes()
    if not module or module != (ROOT / ALIAS).read_bytes():
        raise ValueError("Module copies differ")
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, raw in (("Modules/" + MODULE, module), (GUIDE, assets[GUIDE])):
            archive.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
    return {**assets, ALIAS: module, PACKAGE: buf.getvalue(), APPLE_PACKAGE: apple_package()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    dest = parser.parse_args().output_dir.resolve()
    if dest == ROOT or ROOT in dest.parents:
        parser.error("Choose an export directory outside the source repository")
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        for name, raw in files().items():
            target = dest / name
            if target.is_file() and target.read_bytes() == raw:
                continue
            staged = Path(tmp) / name
            staged.write_bytes(raw)
            staged.replace(target)
            print(target)


if __name__ == "__main__":
    main()
