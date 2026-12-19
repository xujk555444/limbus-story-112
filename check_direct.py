"""Check the released C profile using only Google's public, unauthenticated data."""
import argparse
from contextlib import closing
from hashlib import sha256
import http.client
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import socket
import ssl
import time

from check_module import rules
from package_installer import MODULE

HOSTS = ("www.googleapis.com", "securetoken.googleapis.com")
DELAYS = (0, 30, 90)
# Google APIs frontend reviewed on 2026-12-19. Monitoring never installs or switches.
STANDBY = IPv4Address("216.239.36.174")
OAUTH = "/oauth2/v3/certs"
FIREBASE = "/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
# DER fingerprints for GTS Root R1–R4 from https://pki.goog/repository/
GTS = {
    "349dfa4058c5e263123b398ae795573c4e1313c83fe68f93556cd5e8031b3c7d",
    "34d8a73ee208d9bcdb0d956520934b4e40e69482596e8b6f73c8426b010a6f48",
    "8d25cd97229dbf70356bda4eb3cc734031e24cf00fafcfd32dc76eb5841c7ea8",
    "d947432abde7b7fa90fc2e6b59101b1280e0e1c7e4e40fa3c6887fff57a7f4cf",
}


def route(raw):
    rows = [line for section, line in rules(raw) if section == "host" and not line.startswith("[")]
    if len(rows) != 2:
        raise ValueError("C 版只允许两个域名映射")
    address = IPv4Address(rows[0].split(" = ")[-1])
    if not address.is_global or set(rows) != {f"{host} = {address}" for host in HOSTS}:
        raise ValueError("C 版域名或地址不符合约定")
    return address


def service_address(address, google, cloud):
    def networks(data):
        if not isinstance(data["prefixes"], list) or any(
                not isinstance(row, dict) or not ({"ipv4Prefix", "ipv6Prefix"} & row.keys())
                for row in data["prefixes"]):
            raise ValueError("Google 地址清单格式异常")
        result = [IPv4Network(row["ipv4Prefix"]) for row in data["prefixes"] if "ipv4Prefix" in row]
        if not result:
            raise ValueError("Google 地址清单为空")
        return result

    owned, rented = networks(google), networks(cloud)
    return any(address in net for net in owned) and not any(address in net for net in rented)


def address_list(ctx, name):
    # No redirects, proxy settings, system roots or user credentials.
    with closing(http.client.HTTPSConnection("www.gstatic.com", timeout=12, context=ctx)) as conn:
        conn.request("GET", f"/ipranges/{name}.json", headers={"Accept": "application/json"})
        with conn.getresponse() as response:
            if response.status == 429 or response.status >= 500:
                raise OSError("Google 地址清单暂时不可用")
            if response.status != 200:
                raise ValueError(f"Google 地址清单响应异常，HTTP {response.status}")
            data = response.read(2**20 + 1)
            if not 0 < len(data) <= 2**20:
                raise ValueError("Google 地址清单大小异常")
            return json.loads(data)


def read_ranges(ctx, delays):
    # A failed range download is not a failed probe of either address.
    for attempt, delay in enumerate(delays, 1):
        if delay:
            time.sleep(delay)
        try:
            return [address_list(ctx, name) for name in ("goog", "cloud")]
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            print(f"清单第 {attempt} 轮网络异常，{type(exc).__name__}", flush=True)
            if attempt == len(delays):
                raise


def google_context():
    # Use a private, in-memory trust store. Never modify the phone or OS trust store.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    bundle = (Path(__file__).parent / "qa" / "gts-public-roots.pem").read_text(encoding="ascii")
    for cert in re.findall("-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", bundle, re.S):
        if sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest() in GTS:
            ctx.load_verify_locations(cadata=cert)
    if len(ctx.get_ca_certs()) != len(GTS):
        raise ValueError("Google 公开根证书不匹配")
    return ctx


def verify_public_keys(tls, path):
    # Only public metadata, no tokens, cookies or redirects.
    tls.sendall(f"GET {path} HTTP/1.1\r\nHost: www.googleapis.com\r\n"
                "Connection: close\r\nAccept: application/json\r\n\r\n".encode("ascii"))
    with http.client.HTTPResponse(tls) as response:
        response.begin()
        if response.status == 429 or response.status >= 500:
            raise OSError("公开密钥服务暂时不可用")
        if response.status != 200:
            raise ValueError("公开密钥服务没有返回 200")
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("公开密钥响应过大")
        document = json.loads(data)
    if path == OAUTH:
        valid = any(k.get("kid") and k.get("kty") == "RSA" and k.get("n") and k.get("e")
                    for k in document["keys"])
    else:
        valid = any(kid and cert.startswith("-----BEGIN CERTIFICATE-----")
                    and cert.strip().endswith("-----END CERTIFICATE-----")
                    for kid, cert in document.items())
    if not valid:
        raise ValueError("公开密钥接口响应异常")


def probe(address, ctx):
    for host, path in ((HOSTS[0], OAUTH), (HOSTS[0], FIREBASE), (HOSTS[1], None)):
        with socket.create_connection((str(address), 443), timeout=10) as sock, \
                ctx.wrap_socket(sock, server_hostname=host) as tls:
            if path:
                verify_public_keys(tls, path)
            print(f"{address} {host} {path or 'TLS'} 通过。", flush=True)


def main():
    address = route(Path(__file__).with_name(MODULE).read_bytes())
    ctx = google_context()
    ranges = read_ranges(ctx, (0, 0))
    if not service_address(address, *ranges):
        raise ValueError("地址不在 Google 服务范围，停止连接")
    print(f"{address} 属于 Google 服务地址，已排除 Google Cloud 客户网段。")
    probe(address, ctx)
    print("仅代表本机当前网络。没有发送令牌或执行登录。")


def note(message, failed=False):
    print(("::error::" if failed else "") + message, flush=True)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(message + "\n\n")


def check_routes(targets, ctx, delays=DELAYS):
    """Check the given public endpoints. Return failed labels, or None if ranges are unknown."""
    try:
        ranges = read_ranges(ctx, delays)
        allowed = {k: service_address(v, *ranges) for k, v in targets.items()}
    except ssl.SSLCertVerificationError:
        note("Google 清单证书校验失败，已停止所有探测。", failed=True)
        return None
    except (OSError, http.client.HTTPException):
        note(f"连续 {len(delays)} 轮无法取得 Google 地址清单，未验证线路，请复核数据源。", failed=True)
        return None
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        note(f"无法核实 Google 清单（{type(exc).__name__}），未连接目标。", failed=True)
        return None

    pending = dict(targets)
    failed = set()
    for name, address in list(pending.items()):
        if not allowed[name]:
            failed.add(name)
            note(f"{name} {address} 不在核准的 Google 服务范围，未连接。", failed=True)
            del pending[name]

    for attempt, delay in enumerate(delays, 1):
        if not pending:
            break
        if delay:
            time.sleep(delay)
        for name, address in list(pending.items()):
            label = f"{name} {address}"
            try:
                probe(address, ctx)
            except ssl.SSLCertVerificationError:
                failed.add(name)
                note(f"{label} 证书或域名校验失败，已停止该地址的探测。", failed=True)
            except (OSError, http.client.HTTPException) as exc:
                print(f"{label} 第 {attempt} 轮网络异常，{type(exc).__name__}", flush=True)
                continue
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                failed.add(name)
                note(f"{label} 公开接口响应校验失败（{type(exc).__name__}）。", failed=True)
            else:
                note(f"{label} 第 {attempt} 轮通过。")
            del pending[name]

    for name, address in pending.items():
        note(f"{name} {address} 连续 {len(delays)} 轮网络检查失败，请在本地网络复核。", failed=True)
    return failed.union(pending)


def monitor():
    """Read-only daily check. Never fetch candidate addresses or rewrite the module."""
    note("## C 版直连巡检")
    note("只验证 Google 地址范围、两个域名的 TLS 和 Google / Firebase 公开密钥。"
         "不登录，不切换线路。云端结果不能代表手机所在网络。")
    try:
        ctx = google_context()
        current = route(Path(__file__).with_name(MODULE).read_bytes())
    except (OSError, ValueError):
        note("巡检配置异常。请核对 C 版模块和巡检专用根证书，未验证线路。", failed=True)
        return False
    if current == STANDBY:
        note("备用地址与主地址相同，请独立核对。", failed=True)
        return False
    failed = check_routes({"主地址": current, "备用候选": STANDBY}, ctx)
    if failed is None:
        note("**清单未核实**。先复查数据源，不能据此判断主备线路不可用。")
    elif len(failed) == 2:
        note("**主备均需复核**。先核对实际网络，勿切换到异常备用。")
    elif "主地址" in failed:
        note("**主地址异常**。先在手机当前网络复核。仅在备用已经原机双网验收且仍可用时切换。")
    elif failed:
        note("**仅备用异常**。继续使用正常的 C 版，暂停推荐备用，复查备用地址。")
    else:
        note("**主备公开检查通过**。不代表原机登录成功。")
    return failed == set()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monitor", action="store_true", help="巡检主地址和备用候选，网络异常时复测")
    if parser.parse_args().monitor:
        raise SystemExit(0 if monitor() else 1)
    try:
        main()
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit(f"本次直连检查未通过。{type(exc).__name__} {exc}") from None
