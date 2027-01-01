"""GitHub 上的东西从哪条线路下：直连，或者替它转一手的镜像。默认自动挑最快的。

镜像都是别人开的，不能信。有哪些镜像看线路清单，解析在 lines.py，那份是从约定抄来的，别改。
从镜像拿到的包，指纹要和 GitHub 自己说的一样；问 GitHub 有没有新版，永远直连，不走这里。
"""

import hashlib
import logging
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import lines
from .bundle import MOST, Refused
from .net import Slow, fetch_public, speed_public
from .store import read, write
from .text import T, reason

log = logging.getLogger("eavekit.installer")
HUB, BUILT_IN = "github", Path(__file__).with_name("lines.json")
AGAIN, SOON = 6 * 3600, 600  # 清单取到了隔多久再取，没取到隔多久再试


class Roads:
    def __init__(self, root: Path, home: str = "", get: Callable[..., bytes] = fetch_public, measure: Callable[..., float] = speed_public) -> None:
        """home 是线路清单的网址，写在配置文件里，不写就只用自带的那份。"""
        self.file, self.kept, self.home, self.get, self.measure = root / "roads.json", root / "lines.json", home, get, measure
        self._next = 0.0  # 到这个时候再取清单
        self._rest: dict[str, float] = {}  # 刚出过错的线路，歇到什么时候

    # ---------------- 清单和记下的 ----------------

    def _told(self) -> dict[str, Any]:
        """mirror 是站长选的，speeds 是每条线路每秒多少字节，at 是什么时候测的，stale 是下回要重新测，last 是拿哪个文件测。"""
        try:
            got = read(self.file, {})
        except ValueError:
            got = {}
        return {"mirror": "auto", "speeds": {}, "at": 0, "stale": False, "last": None, "lines": [], **got}

    def _save(self, **more: Any) -> None:
        told = {**self._told(), **more}
        names = {w["id"]: w["name"] for w in self._ways("https://github.com/a/b/releases/download/c/d")}
        rows = [{"id": _short(n), "name": _name(n, called), "speed": told["speeds"].get(n)} for n, called in names.items()]
        write(self.file, {**told, "lines": rows if len(rows) > 1 else []})

    def look(self) -> None:
        """取一次线路清单。取不到就用上次存的和自带的里新的那份。"""
        if self.home and time.monotonic() >= self._next:
            self._next = time.monotonic() + SOON
            try:
                text = self.get(self.home, None, lines.MOST, 3).decode()
                lines.read(text)
                write(self.kept, text)
                self._next = time.monotonic() + AGAIN
            except (OSError, Refused, ValueError, RecursionError) as e:
                log.info("没有取到线路清单：%s", e)
        self._save()

    def _lines(self) -> dict[str, Any]:
        try:
            kept = read(self.kept, "")
        except ValueError:
            kept = ""
        return lines.best("", kept, BUILT_IN.read_text("utf-8"))

    def _ways(self, url: str) -> list[dict[str, str]]:
        return lines.ways(self._lines(), {HUB: url})

    # ---------------- 挑 ----------------

    def _allowed(self, url: str) -> list[dict[str, str]]:
        """这个地址能走的线路。不在 GitHub 上的只有它自己。选定了一条就只有那一条。"""
        ways, mirror = self._ways(url), self._told()["mirror"]
        try:
            return lines.choose(ways, HUB, mirror) if len(ways) > 1 else ways
        except LookupError as e:
            raise Refused(T("line.lost", line=mirror)) from e

    def order(self, url: str, size: int | None = None) -> list[dict[str, str]]:
        """能走的线路，该先走的在前。"""
        ways, told = self._allowed(url), self._told()
        if len(ways) < 2:
            return ways
        probe = self._lines()["probe"]
        if told["stale"] or not 0 <= time.time() - told["at"] < probe["ttl_hours"] * 3600 or not {w["id"] for w in ways} <= told["speeds"].keys():
            told["speeds"] = self._measure(ways, size, probe)
        ways, now = lines.order(ways, told["speeds"]), time.monotonic()
        return sorted(ways, key=lambda w: self._rest.get(w["id"], 0) > now)

    def _measure(self, ways: list[dict[str, str]], size: int | None, probe: Mapping[str, int]) -> dict[str, float]:
        """约定里小文件不测。插件大多很小，那样等于没挑，所以这里多小都测。"""
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda w: self.measure(w["url"], size, probe), ways))
        speeds = {w["id"]: round(s) for w, s in zip(ways, got, strict=True)}
        self._save(speeds=speeds, at=time.time(), stale=False)
        return speeds

    def poor(self, way: str) -> bool:
        """测出来太慢，或者刚出过错。没测过的不算。"""
        speed = self._told()["speeds"].get(way)
        return self._rest.get(way, 0) > time.monotonic() or speed is not None and speed < self._lines()["probe"]["min_bytes_per_second"]

    def failed(self, way: str) -> None:
        """这条先歇着，下回重新测。测速通、真下载不通的也有，所以测完还歇着，站长自己点了再测才放出来。"""
        self._rest[way] = time.monotonic() + self._lines()["probe"]["rest_minutes"] * 60
        self._save(stale=True)

    # ---------------- 下 ----------------

    def take(self, url: str, size: int, sha256: str, until: float) -> bytes:
        """until 是到什么时候为止。照先后一条条试，大小和指纹都对的才要。慢的先换掉，别的都不行再回到其中最快的那条。"""
        self.look()
        if size > MOST:
            raise Refused(T("net.large"))
        ways, slow, wrong = self.order(url, size), [], None
        probe = self._lines()["probe"]
        least = (probe["min_bytes_per_second"], probe["slow_seconds"])
        todo = [(w, least if i < len(ways) - 1 else None) for i, w in enumerate(ways)]
        while todo and (left := until - time.monotonic()) > 0:
            way, bar = todo.pop(0)
            try:
                data = self.get(way["url"], None, size, left, bar)
                if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
                    raise OSError(T("line.differs", line=_name(way["id"], way["name"])))
                self._save(last={"url": url, "size": size})
                return data
            except Slow as e:
                slow.append((e.speed, way))
                wrong = wrong or e
            except (OSError, Refused) as e:
                log.info("从 %s 没有下到：%s", way["id"], e)
                self.failed(way["id"])
                wrong = wrong or e
            if not todo and slow:
                todo, slow = [(max(slow, key=lambda x: x[0])[1], None)], []
        raise OSError(reason(wrong) if wrong else T("net.late")) from wrong

    def each(self, url: str) -> Iterator[tuple[str, Callable[[str], str]]]:
        """一个来源放在 GitHub 上时，从哪几条线路取：每条给代号和一个函数，函数把原来的地址换成那条线路的。来源自己签过名，对不对由用的人核对。"""
        for way in self.order(f"{url}/index.json"):
            yield way["id"], self._swap(way["id"])

    def mirrors(self, url: str) -> list[Callable[[str], str]]:
        """能走的镜像，没有直连。写法和 each 给的函数一样。"""
        return [self._swap(w["id"]) for w in self._allowed(f"{url}/index.json") if "/" in w["id"]]

    def _swap(self, way: str) -> Callable[[str], str]:
        return lambda to: next((w["url"] for w in self._ways(to) if w["id"] == way), to)

    # ---------------- 站长点的 ----------------

    def choose(self, mirror: str) -> None:
        self.look()
        if mirror != "auto" and mirror not in {x["id"] for x in self._told()["lines"]}:
            raise Refused(T("line.none"))
        self._save(mirror=mirror)

    def test(self) -> None:
        """拿上回从 GitHub 下的那个包，把每条线路测一遍。"""
        self.look()
        if not (last := self._told()["last"]):
            raise Refused(T("line.untested"))
        self._measure(self._ways(last["url"]), last["size"], self._lines()["probe"])
        self._rest.clear()


def _name(way: str, called: str) -> str:
    """线路给人看的名字。清单里的写成“来源，镜像”，这里只要镜像的。"""
    return T("line.direct") if way == HUB else called.partition("，")[2]  # i18n: lines.py 里的写法


def _short(way: str) -> str:
    """线路的代号换成设置里的写法：直连是 direct，镜像去掉前面的来源。"""
    return way.partition("/")[2] or "direct"
