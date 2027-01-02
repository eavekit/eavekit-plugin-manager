"""从哪里装：配置文件里写的来源、在后台加的来源、贴过的链接。只有安装的一方读写，后台只能留条子。

签名是谁的才算数，看两处：内置的和配置文件里来源的公钥，和站长在后台用通行密钥登记过的作者。没登记的一律不装。
在后台加来源不等于信任它的作者：能看到里面有什么，头一次装时才问。
"""

import base64
import hashlib
import json
import logging
import re
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.version import Version

from . import official, shots
from .bundle import LISTED, MOST, Refused, Source, about, authors, languages, picture, read_index, signed, tags
from .credit import credit
from .net import SECONDS, fetch_public, split
from .roads import Roads
from .store import read, write
from .text import T, reason

log = logging.getLogger("eavekit.installer")
LINK = "链接"  # i18n: 存着的来源名，贴链接装的都算从这里来
HOME = "官网镜像"  # i18n: 存着的线路代号。内置来源在官网上的那份，线路里用的代号，和 GitHub 的线路分开记
RESERVED = ("官方", "官方来源", "official")  # i18n: 拿来比较的名称，别人不能叫这个
FAR, NEAR = 20, 5  # 官网镜像上，一个文件、一份清单最多等几秒
CALLED = re.compile(r"[\w.-]{1,40}")
PACK = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/releases/download/([^/?#\s]+)/([^/?#\s]+\.eave)")
REPO = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)/?(?:releases/?|releases/latest/?|releases/tag/([^/?#\s]+)/?)?")
SMALL = 1024 * 1024
MANY = 10  # 后台最多加几个来源
UNSIGNED = T("pack.unsigned")


class Stranger(Refused):
    """签名没有错，只是还不认识这个作者。"""

    def __init__(self, title: str, key: str, told: Mapping[str, Any], source: str) -> None:
        """told 是清单或包里的那一行，source 是从哪里来的，给人看。"""
        super().__init__(T("author.stranger", plugin=title, mark=mark(key)))
        who = credit(told, "other")
        self.author = {"key": key, "mark": mark(key), "source": source, "authors": who["authors"], "repository": who["repository"]}  # 不带 kind，旧页面会拿它当弹窗的种类


def mark(key: str) -> str:
    """公钥的指纹，给人核对用。"""
    text = hashlib.sha256(key.encode()).hexdigest()[:16]
    return "-".join(text[i:i + 4] for i in range(0, 16, 4))


def _print(asset: Mapping[str, Any]) -> str:
    """GitHub 说的 SHA-256。没说，或者地址、大小写得不对，就当没有。"""
    got = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
    fine = got and str(asset.get("browser_download_url")).startswith("https://github.com/") and isinstance(asset.get("size"), int) and asset["size"] > 0
    return got[1] if fine else ""


def _backup(source: Source, url: str) -> str:
    return official.BACKUP + url.removeprefix(source.url)


def is_key(key: Any) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True))
        return base64.b64encode(base64.b64decode(key)).decode() == key  # 同一把只有一种写法
    except (ValueError, TypeError):
        return False


class Shops:
    def __init__(self, root: Path, written: Sequence[Source], get: Callable[..., bytes] = fetch_public, lines: str = "",
                 built_in: Source | None = None) -> None:
        """lines 是线路清单的网址，见 roads.py。built_in 是内置的官方来源，和配置文件里写的一样可信；已经有同名的来源就不用它。"""
        self.root, self.written, self.get = root, {s.name: s for s in written}, get
        self.file, self.links = root / "sources.json", root / "links"
        self.roads = Roads(root, lines)
        self._asked: dict[str, float] = {}
        if LINK in self.written:
            raise ValueError(f"来源不能叫 {LINK}")  # i18n: 配置文件写错
        self.built_in = ""  # 内置的那个叫什么，没有就是空的
        self._tired = {"": 0.0, HOME: 0.0}  # 它的第一个地址和官网镜像，刚才不行的歇到什么时候
        self._key = root / "official.json"  # 官方来源用到第几把公钥
        if built_in and built_in.name not in self.written and built_in.name not in {x["name"] for x in self._told()["added"]}:
            self.built_in = built_in.name
            used = read(self._key, "")
            self.written[built_in.name] = replace(built_in, key=used) if used in official.KEYS else built_in

    # ---------------- 来源 ----------------

    def _told(self) -> dict[str, Any]:
        return {"added": [], "off": [], "authors": {}, **read(self.file, {})}

    def trusted(self) -> set[str]:
        return {*(s.key for s in self.written.values()), *self._told()["authors"]}

    def every(self) -> dict[str, Source]:
        added = {x["name"]: Source(**x) for x in self._told()["added"]}
        return {**added, **self.written}  # 重名的，配置文件说了算

    def _own(self, source: Source) -> bool:
        """配置文件里写的，照原来的取，可以是文件夹，不用镜像。"""
        return source.name in self.written and source.name != self.built_in

    def counted(self, name: str) -> str:
        """它的清单序号记在哪个名字下。内置的每把公钥各记各的，也不和以前自己写的 main 混在一起。"""
        return f"{name}@{mark(self.written[name].key)}" if name == self.built_in else name

    def called(self, name: str) -> str:
        """给人看的名字。去掉了的来源只剩原来的名字。"""
        return it.called if (it := self.every().get(name)) else T("source.link") if name == LINK else name

    def live(self) -> dict[str, Source]:
        """开着的。签名的人认不认识，装的时候再看。"""
        off = self._told()["off"]
        return {n: s for n, s in self.every().items() if n not in off} | {LINK: Source(LINK, f"file://{self.links}", "")}

    def getter(self, source: Source, own: Callable[..., bytes], until: float = 0, most: int = MOST) -> Callable[[str], bytes]:
        """until 是到什么时候为止，一个来源再慢，也不能让别的都等着。配置文件里写的照原来的取，可以是文件夹；后台加的只能是外面的网址。"""
        if source.name == LINK:
            return lambda url: (self.links / url.rsplit("/", 1)[1]).read_bytes()
        if self._own(source):
            return partial(own, most=most)

        def get(url: str) -> bytes:
            left = until - time.monotonic() if until else None
            if left is not None and left <= 0:
                raise OSError(T("net.timeout"))
            return self.get(url, most=most, seconds=left and min(left, 15))

        return get

    def through(self, run: Callable[[Callable[[str], bytes]], Any], source: Source, own: Callable[..., bytes], until: float = 0, most: int = MOST) -> Any:
        """照能走的线路一条条试，run 拿到取东西的函数，核对不过就抛错，换下一条。内置的，和后台加的、放在 GitHub 上的来源才有几条。"""
        get, wrong = self.getter(source, own, until, most), None
        if source.name == LINK or self._own(source):
            return run(get)
        tried = []
        for way, swap in self._each(source):
            try:
                mine = get if way != HOME else self.getter(source, own, self._soon(FAR, until), most)
                out = run(lambda url, swap=swap, mine=mine: mine(swap(url)))
                for x in tried:  # 别的线路有，它们没有，才算它们的错
                    if x not in self._tired:
                        self.roads.failed(x)
                return out
            except (OSError, Refused) as e:
                if way in self._tired:
                    self._tired[way] = time.monotonic() + 3600
                tried.append(way)
                wrong = wrong or e
        raise wrong or OSError(T("line.no_way"))

    def _each(self, source: Source) -> Iterator[tuple[str, Callable[[str], str]]]:
        """和 roads.each 一样。内置的先走它自己的网址，代号是空的，不行再走放在 GitHub 上的那份。

        官网镜像排在测速合格的 GitHub 线路后面、不合格的前面：它只作后备，别的都慢或不通时才用。刚出过错的排最后。"""
        if source.name != self.built_in:
            yield from self.roads.each(source.url)
            return
        now = time.monotonic()
        if now >= self._tired[""]:
            yield "", lambda url: url
        ways = [(way, lambda url, swap=swap: swap(_backup(source, url))) for way, swap in self.roads.each(official.BACKUP)]
        if official.MIRROR:
            good = sum(not self.roads.poor(way) for way, _ in ways) if now >= self._tired[HOME] else len(ways)
            ways.sort(key=lambda w: self.roads.poor(w[0]))
            ways.insert(good, (HOME, self._mirror(source)))
        yield from ways

    @staticmethod
    def _mirror(source: Source) -> Callable[[str], str]:
        return lambda url: official.MIRROR + url.removeprefix(source.url)

    @staticmethod
    def _soon(seconds: float, until: float) -> float:
        """从现在起最多等这么久，也不超过原来的期限。"""
        return min(time.monotonic() + seconds, until or float("inf"))

    def _others(self, source: Source) -> list[tuple[Callable[[str], str], float]]:
        """直连不行时，清单还能从哪里取，各最多等几秒，0 是不另外限。"""
        if self._own(source):
            return []
        if source.name != self.built_in:
            return [(swap, 0) for swap in self.roads.mirrors(source.url)]
        ways = [(lambda url, swap=swap: swap(_backup(source, url)), 0) for swap in (lambda url: url, *self.roads.mirrors(official.BACKUP))]
        return [*ways, *([(self._mirror(source), NEAR)] if official.MIRROR else [])]

    def listing(self, source: Source, last: int, own: Callable[..., bytes], until: float = 0) -> dict[str, Any]:
        """来源的清单。内置的用上了后一把公钥，就记下来，以后不再认前面的。"""
        if source.name != self.built_in:
            return self._newest(source, last, own, until)
        keys = official.KEYS[official.KEYS.index(source.key) + 1:] if source.key in official.KEYS else ()
        got = self._newest(source, last, own, until, keys)
        if got["key"] != source.key:
            write(self._key, got["key"])
            self.written[source.name] = replace(source, key=got["key"])
        return got

    def _newest(self, source: Source, last: int, own: Callable[..., bytes], until: float, later: Sequence[str] = ()) -> dict[str, Any]:
        """来源的清单，last 是上次看到第几份。镜像可能拿旧的来，签名照样是真的，所以先直连；连不上才问镜像，要里面最新的那份。"""
        others = self._others(source)
        soon = time.monotonic() + 15 if others else 0  # 还有镜像可问，就不在直连上等太久
        try:
            return read_index(source, last, self.getter(source, own, min(until or soon, soon or until)), later)
        except Refused as e:
            if not others or not isinstance(e.__cause__, OSError):  # 连上了，是清单自己不对
                raise
            wrong = e

        def one(way: tuple[Callable[[str], str], float]) -> dict[str, Any] | None:
            swap, most = way
            get = self.getter(source, own, self._soon(most, until) if most else until)
            try:
                return read_index(source, last, lambda url: get(swap(url)), later)
            except (OSError, Refused):
                return None

        with ThreadPoolExecutor(4) as pool:
            got = [x for x in pool.map(one, others) if x]
        if not got:
            raise wrong
        return max(got, key=lambda x: ([source.key, *later].index(x["key"]), x["serial"]))

    def sees(self, name: str, url: str, key: str, project: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """别人在仓库里写的来源。已经有的，返回它的名字；没有的，返回要怎么加：shop 是新来源，drop 是要换掉的旧来源，was 是以前认的、和这次不同的公钥指纹。

        另外返回它的清单，只有新来源才有。清单的签名对不上、连不上，抛 Refused。"""
        every, url = self.every(), url.rstrip("/")
        same = [s for s in every.values() if s.url.rstrip("/").lower() == url.lower()]
        if had := next((s for s in same if s.key == key), None):
            if had.name not in self.live():
                raise Refused(T("source.off", source=had.called))
            return had.name, {}, {}
        if set_ := next((s for s in same if s.name in self.written), None):
            raise Refused(T("source.other_key", mark=mark(key), source=set_.called, mine=mark(set_.key)))
        drop, owner = same[0].name if same else "", project.partition("/")[0]
        used = {LINK, *RESERVED, *every, *(s.called for s in every.values())} - ({drop} if drop else set())
        free = next(n for n in (name, owner, *(f"{owner}-{i}" for i in range(2, MANY * 9))) if n not in used and n.lower() not in RESERVED)
        old = {*(s.key for s in same), *(k for k, who in self._told()["authors"].items() if who.lower() in (name.lower(), owner.lower()))}
        got = self.listing(Source(free, url, key), 0, self.get, time.monotonic() + SECONDS)
        return "", {"shop": {"name": free, "url": url, "key": key}, "drop": drop, "was": sorted(mark(k) for k in old - {key}), "known": key in self.trusted()}, got

    def authors(self) -> list[dict[str, Any]]:
        """在后台信任过的作者，随时能取消。内置的和配置文件里的不在这里。"""
        return [{"name": who, "mark": mark(k)} for k, who in self._told()["authors"].items()]

    def who(self, key: str) -> dict[str, str]:
        """这把公钥登记的是谁。配置文件里的来源，就用来源的名字。"""
        names = {**self._told()["authors"], **{s.key: s.called for s in self.written.values()}}
        return {"name": names.get(key, ""), "mark": mark(key)}

    def told(self, bad: Mapping[str, str]) -> list[dict[str, Any]]:
        """给页面看的。bad 是这次没看成的和为什么。"""
        off, seen, known, out = self._told()["off"], read(self.root / "seen.json", {}), self.trusted(), []
        for n, s in self.every().items():
            state = "off" if n in off else "bad" if n in bad else "ok"
            url = s.url if s.url.startswith("https://") else ""  # 服务器上的文件夹在哪，不用给页面看
            out.append({"name": n, "title": s.called, "url": url, "written": n in self.written, "mark": mark(s.key), "state": state, "why": bad.get(n, ""), "at": seen.get(n, 0),
                        "trusted": s.key in known})
        return out

    def saw(self, names: Collection[str]) -> None:
        now = time.time()
        write(self.root / "seen.json", {**read(self.root / "seen.json", {}), **dict.fromkeys(names, now)})

    def change(self, do: str, name: str, url: str = "", key: str = "") -> None:
        """加、停、开、去掉一个来源，或者登记、去掉一个作者。去掉作者时 key 是他的指纹。"""
        told, every = self._told(), self.every()
        if do in ("source-add", "author-add") and name.lower() in RESERVED:
            raise Refused(T("source.reserved", name=name))
        if do == "source-add":
            split(url)
            url = url.rstrip("/")
            used = {*every, *(s.called for s in every.values())}  # 也不能和别家给人看的名字一样，免得冒充
            if name in used or name == LINK or not CALLED.fullmatch(name):
                raise Refused(T("source.used" if name in used else "source.letters"))
            if "?" in url or "#" in url:
                raise Refused(T("source.folder"))
            if len(told["added"]) >= MANY:
                raise Refused(T("source.many", most=MANY))
            told["added"].append({"name": name, "url": url, "key": key})
        elif do == "author-add":
            if key not in self.trusted():
                told["authors"][key] = name
        elif do == "author-drop":
            if key not in {x["mark"] for x in self.authors()}:
                raise Refused(T("author.unknown"))
            told["authors"] = {k: who for k, who in told["authors"].items() if mark(k) != key}
        elif name not in every:
            raise Refused(T("source.none", name=name))
        elif do == "source-drop":
            if name == self.built_in:
                raise Refused(T("source.built_in", source=every[name].called))
            if name in self.written:
                raise Refused(T("source.written", source=every[name].called))
            told["added"] = [x for x in told["added"] if x["name"] != name]
            told["off"] = [n for n in told["off"] if n != name]
        else:
            told["off"] = sorted({*told["off"], name} - ({name} if do == "source-on" else set()))
        write(self.file, told)

    # ---------------- 贴链接 ----------------

    def _find(self, url: str, had: int = 0) -> tuple[bytes, bytes, str, int]:
        """（包，签名，仓库，文件编号）。后两样是 GitHub 的才有，以后去那里看新版；had 是已经有的那个文件，还是它就不再下。

        这一版有哪些文件、多大、指纹是多少，直接问 GitHub，东西才从挑好的线路下。"""
        host, path = split(url)
        until = time.monotonic() + SECONDS  # 几个文件一共的，不是每个都等这么久

        def get(url: str, headers: Mapping[str, str] | None = None, most: int = MOST) -> bytes:
            if (left := until - time.monotonic()) <= 0:
                raise OSError(T("net.late"))
            return self.get(url, headers, most, left)

        def ask(home: str, tag: str | None) -> dict[str, dict[str, Any]]:
            told = json.loads(get(f"https://api.github.com/repos/{home}/releases/{f'tags/{tag}' if tag else 'latest'}", {"accept": "application/vnd.github+json"}, SMALL))
            return {a["name"]: a for a in told["assets"]}

        def both(home: str, files: Mapping[str, Mapping[str, Any]], pack: str) -> tuple[bytes, bytes]:
            """包和签名。GitHub 没说指纹的老发布，没法核对镜像给的，只能直连。"""
            two = files[pack], files[f"{pack}.sig"]
            if any(_print(x) == "" for x in two):
                raw, where = {"accept": "application/octet-stream"}, f"https://api.github.com/repos/{home}/releases/assets"
                return get(f"{where}/{int(two[0]['id'])}", raw), get(f"{where}/{int(two[1]['id'])}", raw, SMALL)
            late = time.monotonic() + 2 * SECONDS  # 线路要一条条换，等久一点
            return tuple(self.roads.take(x["browser_download_url"], x["size"], _print(x), late) for x in two)

        try:
            if host == "github.com" and "/releases/download/" not in path:
                got = REPO.fullmatch(url)
                if not got:
                    raise Refused(T("link.github"))
                home = f"{got[1]}/{got[2]}"
                files = ask(home, got[3])
                packs = [n for n in files if n.endswith(".eave")]
                if len(packs) != 1:
                    raise Refused(T("link.several" if packs else "link.nothing"))
                if f"{packs[0]}.sig" not in files:
                    raise Refused(UNSIGNED)
                asset = int(files[packs[0]]["id"])
                if asset == had:
                    return b"", b"", home, had
                return *both(home, files, packs[0]), home, asset
            if not path.endswith(".eave"):
                raise Refused(T("link.eave"))
            if got := PACK.fullmatch(url):
                home, name = f"{got[1]}/{got[2]}", unquote(got[4])
                try:
                    files = ask(home, got[3])
                except OSError:
                    files = {}  # 问不到就没有指纹可核对，照旧直连
                if name in files and f"{name}.sig" not in files:
                    raise Refused(UNSIGNED)
                if name in files:
                    return *both(home, files, name), "", 0
            data = get(url)
        except (KeyError, ValueError, TypeError) as e:
            raise Refused(T("link.answer")) from e
        except OSError as e:
            raise Refused(T("link.failed", why=reason(e))) from e
        try:
            return data, get(f"{url}.sig", None, SMALL), "", 0
        except OSError:
            raise Refused(UNSIGNED) from None

    def _rows(self) -> list[dict[str, Any]]:
        return read(self.links / "index.json", [])

    def paste(self, url: str, only: Mapping[str, Any] | None = None, have: Mapping[str, Mapping[str, Any]] | None = None) -> Mapping[str, Any]:
        """取下来，核对是认识的人签的，收进自己的文件夹，返回它那一行。only 是装着的那一行：看新版时名字和作者都要一样。have 是装着的插件。"""
        data, sign, home, asset = self._find(url, only["asset"] if only else 0)
        if only and not data:
            return only
        told, key = about(data), signed(data, sign)
        if key not in self.trusted():
            raise Stranger(T("named", title=told["title"], version=told["version"]), key, {**told, "authors": authors(data)}, url)
        if only and (told["name"], key) != (only["name"], only["by"]):
            raise Refused(T("link.changed", title=only["title"]))
        mine = (have or {}).get(told["name"], {})
        if mine.get("source") == LINK and mine.get("by") != key:  # 不能盖掉装着的那一行，不然以后看的就是别人的新版
            raise Refused(T("link.other_author", title=told["title"], mine=self.who(mine.get("by", ""))["name"] or T("author.other"), other=self.who(key)["name"]))
        digest = hashlib.sha256(data).hexdigest()
        row: dict[str, Any] = {k: told[k] for k in sorted(LISTED)}
        row |= {"tags": tags(data), "icon": picture(data), "shots": list(shown := shots.inside(data)), "authors": authors(data), "languages": languages(data)}
        row |= { "file": f"{told['name']}-{told['version']}-{digest[:12]}.eave", "sha256": digest}
        self.links.mkdir(exist_ok=True)
        for name, it in {**shown, row["file"]: data}.items():
            (self.links / name).write_bytes(it)
        rest = [x for x in self._rows() if (x["name"], x["version"]) != (row["name"], row["version"])]
        row |= {"by": key, "home": home, "asset": asset, "at": time.time()}
        write(self.links / "index.json", [*rest, row])
        return row

    def pasted(self) -> dict[str, Any]:
        """贴过的链接当成一个来源。后来不认的作者，不算。"""
        known = self.trusted()
        return {"serial": 0, "plugins": [x for x in self._rows() if x["by"] in known]}

    def renew(self, installed: Mapping[str, Mapping[str, Any]]) -> list[str]:
        """贴 GitHub 装的去看有没有新版。没装的、旧的过一天就清掉。返回没看成的。"""
        bad, mine = [], {n: x for n, x in installed.items() if x.get("source") == LINK}
        known = self.trusted()
        for n, x in mine.items():
            if x.get("by") not in known:  # 取消信任了，不再看新版
                continue
            row = next((r for r in self._rows() if (r["name"], r["version"], r["by"]) == (n, x["version"], x.get("by"))), None)
            if not row or not row["home"] or time.time() - self._asked.get(n, 0) < 600:
                continue  # GitHub 一小时只让问 60 次
            self._asked[n] = time.time()
            try:
                self.paste(f"https://github.com/{row['home']}/releases/latest", row)
            except Refused as e:
                bad.append(T("link.renew", title=row["title"], why=reason(e)))
            except Exception:  # 一个作者发的东西再怪，也不能耽误看别的
                log.exception("看 %s 的新版时出错", n)
                bad.append(T("link.renew_log", title=row["title"]))
        now, keep = time.time(), []
        for r in self._rows():
            have = mine.get(r["name"])
            if now - r["at"] < 86_400 or have and Version(r["version"]) >= Version(have["version"]):
                keep.append(r)
        if self.links.is_dir():
            write(self.links / "index.json", keep)
            used = {"index.json", *(r["file"] for r in keep), *(x for r in keep for x in r.get("shots", ()))}
            for f in self.links.iterdir():
                if f.name not in used:
                    f.unlink()
        return bad
