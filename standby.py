"""Local, opt-in rehearsal of ONE reviewed fallback. No deployment or phone access."""
import argparse
from hashlib import sha256
import http.client
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
import tempfile

import check_direct as direct
from package_installer import MODULE, ROOT


# Re-review the complete C profile before building on a changed sign-in baseline.
C_SHA256 = "bc42b58a09d40d63a99068d699d5b09fd67fbd2376b7656b5b0ac52b57dd326a"
TRIAL = "LimbusStory-Universal-Standby.module"
RECORD = "原机验收.json"
FORM = "双网验收.html"
OUTPUT = ROOT.parent / "output" / "通用备用验收"
NETWORKS = ("Wi-Fi", "手机流量")
CHECKS = ("新连接命中备用地址", "原账号实际登录", "等级和角色相符", "能正常游玩",
          "完全退出重开留存", "切回C版正常")
CROSSOVER = "保持备用模块从Wi-Fi转到手机流量仍可游玩"


def reviewed():
    raw = (ROOT / MODULE).read_bytes()
    if sha256(raw).hexdigest() != C_SHA256:
        raise ValueError("C 版基准已变动，请先核对原机验证过的文件")
    primary = direct.route(raw)
    if direct.STANDBY == primary or not direct.STANDBY.is_global:
        raise ValueError("备用必须是与主地址不同的公网地址")
    return raw, primary


def render(raw, primary):
    # The name, description and exactly two Host destinations may differ from C.
    _, _, body = raw.split(b"\n", 2)
    for host in direct.HOSTS:
        old = f"\n{host} = {primary}\n".encode()
        if body.count(old) != 1:
            raise ValueError("C 版映射格式已变化")
        body = body.replace(old, f"\n{host} = {direct.STANDBY}\n".encode())
    header = ("#!name=边狱巴士 · 剧情大字（通用备用）\n"
              f"#!desc=备用 {direct.STANDBY} · 先停用 C 版。仅供本机双网验收及验收后的应急切换。\n")
    result = header.encode() + body
    if direct.route(result) != direct.STANDBY:
        raise ValueError("备用地址不一致")
    return result


def blank_record(module):
    identity = {"文件SHA256": sha256(module).hexdigest(), "地址": str(direct.route(module))}
    # null = no evidence, false = observed failure. Never infer login from network checks.
    return {**{network: {**identity, **dict.fromkeys(CHECKS)} for network in NETWORKS},
            CROSSOVER: None}


def form(module, primary):
    template = (ROOT / "qa" / "standby.html").read_text(encoding="utf-8")
    fields = {"PRIMARY": str(primary), "STANDBY": str(direct.STANDBY), "FILE": TRIAL,
              "FINGERPRINT": sha256(module).hexdigest(), "RECORD": RECORD,
              "EVIDENCE": json.dumps(blank_record(module), ensure_ascii=False).replace("<", r"\u003c")}
    for key, value in fields.items():
        marker = "{{" + key + "}}"
        if marker not in template:
            raise ValueError(f"验收表缺少字段 {key}")
        template = template.replace(marker, value)
    return template


def validate_record(module, record):
    expected = blank_record(module)
    if not isinstance(record, dict) or record.keys() != expected.keys():
        raise ValueError("记录须包含两种网络及换网结果")
    missing = []
    for network in NETWORKS:
        row = record[network]
        if not isinstance(row, dict) or row.keys() != expected[network].keys():
            raise ValueError(f"{network} 验收项目不完整")
        for key in ("文件SHA256", "地址"):
            if row[key] != expected[network][key]:
                raise ValueError(f"{network} 的{key}不符，须用同一份模块在两种网络重新验证")
        for key in CHECKS:
            if row[key] is not True:
                missing.append(f"{network} · {key}")
    if record[CROSSOVER] is not True:
        missing.append(CROSSOVER)
    return missing


def trial():
    raw, primary = reviewed()
    if OUTPUT.exists():
        raise ValueError("验收目录已存在，保留已有文件。请先核对已有验收记录")
    # The first rehearsal requires a working way back to C.
    failed = direct.check_routes({"主地址": primary, "备用候选": direct.STANDBY},
                                 direct.google_context())
    if failed != set():
        raise ValueError("主备未同时通过本机公开检查。保留 C 版，不启用备用")
    module = render(raw, primary)
    html = form(module, primary)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as tmp:
        folder = Path(tmp) / "trial"
        folder.mkdir()
        (folder / TRIAL).write_bytes(module)
        (folder / FORM).write_text(html, encoding="utf-8")
        folder.rename(OUTPUT)
    print(f"仅供原机验收，尚未通过双网验证。{OUTPUT / TRIAL}")
    print(f"SHA-256 {sha256(module).hexdigest()}。切换前先保留 C 版。")
    print(f"在电脑上打开 {OUTPUT / FORM}，根据手机实测结果逐项记录。")


def verify(receipt=None):
    raw, primary = reviewed()
    module = (OUTPUT / TRIAL).read_bytes()
    if module != render(raw, primary):
        raise ValueError("文件与当前受检备用不一致，旧记录无效")
    receipt = receipt or OUTPUT / RECORD
    if not receipt.is_file():
        raise ValueError("尚无原机记录。请先根据实际结果填写双网验收表并导出记录")
    record = json.loads(receipt.read_text(encoding="utf-8-sig"))
    missing = validate_record(module, record)
    if missing:
        raise ValueError("尚未全部通过，请保留 C 版。缺少通过证据的项目有\n" + "\n".join(missing))
    # A genuine outage of C must not prevent rechecking the already rehearsed fallback.
    if direct.check_routes({"通用备用": direct.STANDBY}, direct.google_context()) != set():
        raise ValueError("未能核实当前备用线路，暂停使用备用")
    print(f"同一备用文件 {sha256(module).hexdigest()} 和地址 {direct.STANDBY}。"
          "原机人工记录完整，本机备用公开检查通过。没有改动安装入口或手机。")


def compare(values):
    """Small explicit review set. No address discovery, ranking, selection or export."""
    _, primary = reviewed()
    addresses = [IPv4Address(s) for s in values]
    if (not 1 <= len(addresses) <= 4 or len(set(addresses)) != len(addresses)
            or any(not ip.is_global or ip == primary for ip in addresses)):
        raise ValueError("每次仅比较 1 至 4 个已复核来源、不同于主地址的独立公网地址")
    results = direct.check_routes({f"候选 {i}": ip for i, ip in enumerate(addresses, 1)},
                                  direct.google_context(), delays=(0,))
    print("仅本机单轮筛选，不代表手机登录。未选择地址或生成模块。")
    return results == set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("compare", help="仅比较少量已核对来源的 Google 服务地址").add_argument(
        "addresses", nargs="+", metavar="IP")
    modes.add_parser("trial", help="复核受检地址，生成唯一的独立原机验收文件")
    modes.add_parser("verify", help="核对同一文件的双网人工记录并单独复查备用，主线故障时也可用").add_argument(
        "receipt", type=Path, nargs="?", help="双网验收表导出的记录，默认与模块同目录")
    args = parser.parse_args()
    try:
        if args.mode == "compare":
            return 0 if compare(args.addresses) else 1
        if args.mode == "trial":
            trial()
        else:
            verify(args.receipt)
        return 0
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f"未通过。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
