"""Check the released C profile using only Google's public, unauthenticated data."""
from contextlib import closing
from hashlib import sha256
import http.client
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import socket
import ssl

from check_module import rules
from package_installer import COMPAT_PROFILE

HOSTS = ("www.googleapis.com", "securetoken.googleapis.com")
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
        result = [IPv4Network(row["ipv4Prefix"]) for row in data["prefixes"] if "ipv4Prefix" in row]
        if not result:
            raise ValueError("Google 地址清单为空")
        return result

    owned, rented = networks(google), networks(cloud)
    return any(address in net for net in owned) and not any(address in net for net in rented)


def address_list(ctx, name):
    # No redirects, proxy settings, system roots or user credentials.
    for attempt in range(2):
        try:
            with closing(http.client.HTTPSConnection("www.gstatic.com", timeout=12, context=ctx)) as conn:
                conn.request("GET", f"/ipranges/{name}.json", headers={"Accept": "application/json"})
                with conn.getresponse() as response:
                    if response.status != 200:
                        raise ValueError(f"Google 地址清单响应异常，HTTP {response.status}")
                    data = response.read(2**20 + 1)
                    if not 0 < len(data) <= 2**20:
                        raise ValueError("Google 地址清单大小异常")
                    return json.loads(data)
        except (OSError, http.client.HTTPException) as exc:
            if attempt or isinstance(exc, ssl.SSLCertVerificationError):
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


def main():
    address = route(Path(__file__).with_name(COMPAT_PROFILE).read_bytes())
    ctx = google_context()
    ranges = [address_list(ctx, name) for name in ("goog", "cloud")]
    if not service_address(address, *ranges):
        raise ValueError("地址不在 Google 服务范围，停止连接")
    print(f"{address} 属于 Google 服务地址，已排除 Google Cloud 客户网段。")
    for host in HOSTS:
        with socket.create_connection((str(address), 443), timeout=10) as sock, \
                ctx.wrap_socket(sock, server_hostname=host) as tls:
            print(f"{host} 域名与 Google 证书链验证通过。")
            if host == "www.googleapis.com":
                tls.sendall(b"GET /oauth2/v3/certs HTTP/1.1\r\nHost: www.googleapis.com\r\n"
                            b"Connection: close\r\nAccept: application/json\r\n\r\n")
                with http.client.HTTPResponse(tls) as response:
                    response.begin()
                    if response.status != 200 or not any(
                            k.get("kid") and k.get("kty") == "RSA"
                            for k in json.loads(response.read(65536))["keys"]):
                        raise ValueError("Google 公开密钥接口响应异常")
                print("公开密钥接口返回有效数据。")
    print("仅代表本机当前网络。没有发送令牌或执行登录。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"本次直连检查未通过。{type(exc).__name__} {exc}") from None
