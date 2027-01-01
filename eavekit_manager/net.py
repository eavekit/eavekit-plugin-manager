"""从网上取后台填的地址。填的人可能是攻破了后台的人，所以只走 https，连之前看清是哪台机器，内网的一律不连。

配置文件里写的来源不走这里，那是站长在服务器上写的，可以是文件夹。
"""

import http.client
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

from .bundle import MOST, Inside, Refused
from .text import T

SECONDS, HOPS = 60, 3


class Slow(OSError):
    """通，只是太慢。speed 是每秒多少字节。"""

    def __init__(self, why: str, speed: float) -> None:
        super().__init__(why)
        self.speed = speed


class Missing(OSError):
    """连上了，没有这个东西。"""


def is_public(ip: str) -> bool:
    """外面的地址才算。包着 IPv4 的几种 IPv6 拆开看里面的。"""
    it = ipaddress.ip_address(ip.partition("%")[0])
    if isinstance(it, ipaddress.IPv6Address):
        inside = [it.ipv4_mapped, it.sixtofour, *(it.teredo or ())]
        if it in ipaddress.ip_network("64:ff9b::/96"):
            inside.append(ipaddress.IPv4Address(int(it) & 0xFFFFFFFF))
        if int(it) >> 32 == 0:  # 早就不用的写法，::127.0.0.1
            inside.append(ipaddress.IPv4Address(int(it)))
        if it.is_site_local or any(x is not None and not is_public(str(x)) for x in inside):
            return False
    return it.is_global and not it.is_multicast


def split(url: str) -> tuple[str, str]:
    """（域名，后面的部分）。不是正经的 https 网址就回绝。"""
    try:
        it = urlsplit(url)
        fine = it.scheme == "https" and it.hostname and it.port in (None, 443) and it.username is None and it.password is None
    except ValueError:
        fine = False
    if not fine or not url.isascii() or any(c.isspace() or ord(c) < 32 for c in url) or len(url) > 2000:
        raise Refused(T("net.link"))
    return it.hostname, (it.path or "/") + (f"?{it.query}" if it.query else "")


class _Line(http.client.HTTPSConnection):
    """连的就是查过的那个地址，不再解析一次，免得两次解析出来的不一样。"""

    until = float("inf")  # 到这个时候就不等了

    def connect(self) -> None:
        try:
            found = [x[4][0] for x in socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)]
        except (OSError, UnicodeError) as e:
            raise OSError(T("net.unknown", host=self.host)) from e
        if not found or not all(map(is_public, found)):
            raise Inside(T("net.inside", host=self.host))
        wrong: OSError | None = None
        for ip in found[:3]:
            try:
                sock = socket.create_connection((ip, 443), max(min(self.timeout, self.until - time.monotonic()), 0.01))
                break
            except OSError as e:
                wrong = e
        else:
            raise wrong or OSError(T("net.failed"))
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host, do_handshake_on_connect=False)
        self.kept = self.sock  # 对方说完就断的，读到一半 http.client 会把 self.sock 清空
        if time.monotonic() >= self.until:  # 解析和连接时已经到点，那时还没有东西可断
            self.cut()
            raise OSError(T("net.slow", host=self.host))
        self.sock.settimeout(self.timeout)
        self.sock.do_handshake()

    def cut(self) -> None:
        """到时间了就断开，对方一点点地拖着也没用。"""
        try:
            self.kept.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass  # 还没连上，或者已经断了


@contextmanager
def _open(url: str, headers: Mapping[str, str] | None, until: float) -> Iterator[tuple[http.client.HTTPResponse, str]]:
    """（回答，最后是哪台机器回的）。跳转也一步步查，最多三次。到了 until 就断开。"""
    safe = ssl.create_default_context()
    for _ in range(HOPS + 1):
        host, path = split(url)
        line = _Line(host, timeout=15, context=safe)
        line.until = until
        late = threading.Timer(max(until - time.monotonic(), 0), line.cut)
        late.daemon = True
        late.start()
        try:
            line.request("GET", path, headers={"user-agent": "eavekit-manager", "accept-encoding": "identity", **(headers or {})})
            r = line.getresponse()
            if r.status in (301, 302, 303, 307, 308) and (to := r.getheader("location")):
                url = urljoin(url, to)
                continue
            yield r, host
            return
        except http.client.HTTPException as e:
            raise OSError(T("net.cut", what=type(e).__name__)) from e
        finally:
            late.cancel()
            line.close()
    raise Refused(T("net.hops"))


def fetch_public(url: str, headers: Mapping[str, str] | None = None, most: int = MOST, seconds: float | None = None, least: tuple[int, int] | None = None) -> bytes:
    """取不到抛 OSError，不该取的抛 Refused。least 是（每秒多少字节，连着几秒）：一直比这还慢就不等了，抛 Slow。"""
    until = time.monotonic() + (seconds or SECONDS)
    with _open(url, headers, until) as (r, host):
        if r.status != 200:
            raise (Missing if r.status == 404 else OSError)(T("net.status", host=host, status=r.status))
        data, began, had = bytearray(), time.monotonic(), 0
        while piece := r.read1(65536):
            data += piece
            if len(data) > most:
                raise Refused(T("net.large"))
            now = time.monotonic()
            if now >= until:
                break
            if least and now - began >= least[1]:
                if (rate := (len(data) - had) / (now - began)) < least[0]:
                    raise Slow(T("net.slow", host=host), rate)
                began, had = now, len(data)
        if time.monotonic() >= until:
            raise OSError(T("net.slow", host=host))
        if r.length:
            raise OSError(T("net.part"))
        return bytes(data)


def speed_public(url: str, size: int | None, probe: Mapping[str, int], many: int = 1) -> float:
    """每秒多少字节，不通是 0。和 lines.speed 一样算，只是每一步都查过不在内网里。many 用不上，下载只开一条。"""
    want, began = min(probe["bytes"], size or probe["bytes"]), time.monotonic()
    late, have = began + probe["timeout_ms"] / 1000, 0
    try:
        with _open(url, {"range": f"bytes=0-{want - 1}"}, late) as (r, _):
            told = (r.getheader("content-range") or "").rpartition("/")[2] if r.status == 206 else r.getheader("content-length")
            if r.status not in (200, 206) or size is not None and told != str(size):  # 多半是一页报错，不是文件
                return 0
            while have < want and time.monotonic() < late:
                try:
                    piece = r.read1(min(65536, want - have))
                except OSError:
                    piece = b""
                if not piece:
                    if size is None or time.monotonic() >= late:  # 到点断开的，按已经下到的算
                        break
                    return 0
                have += len(piece)
    except (OSError, Refused):
        return 0
    return have / max(time.monotonic() - began, 0.001)
