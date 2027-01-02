"""安装的一方：核对 → 装到新文件夹 → 用新的一代试装配 → 备份 → 升级数据库 → 请守着的换上新的。哪一步不行就退回旧的一代。

旧版受得了的升级，趁服务还开着就备份和升级，只在换上那几秒停。受不了的，或者站点没说开着也能备份，照旧先停下再做。
开着做的这种，退回时只换回旧代码，从不拿备份盖数据库，备份以后别人写进来的都在；多出来的表和列留着，旧代码用不到。

能改表结构的数据库账号、来源的地址和公钥只有它有。它不收网络请求，只看后台留的条子，签名由它自己核对，后台说的不算。

做到哪一步先记进 changing.json 再做。随时断电，下次开机照它收拾：没对外开过的就退回去；开过的只往前走，不能拿旧备份盖掉新写的数据。
开没开过，由服务在放进第一个请求之前记到盘上，见 child.healthy。
"""

import fcntl
import hashlib
import json
import logging
import re
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from eavekit import icon, wants, written
from packaging.version import Version

from . import command, official, shots
from .boot import CORE, built_in, usable
from .bundle import FRAMEWORK, NAME, VERSION, Refused, Source, about, fetch, fetch_bundle, fits, taken
from .credit import credit, languages, tag_names, tongues, wrote
from .runner import BOOT
from .shops import CALLED, LINK, Shops, Stranger, is_key, mark
from .site import site
from .solve import SITE, Item, move_framework, solve, unused
from .store import FRESH, MANY, Store, drop, read, read_slip, write
from .text import T, both, named, pack, reason, unpack

log = logging.getLogger("eavekit.installer")
SHOPS = ("source-add", "source-on", "source-off", "source-drop", "author-add", "author-drop")  # 改从哪里装，不动插件
LINES = ("line", "line-test")  # 换线路、测线路，别的都不动
OURS = (FRAMEWORK, "eavekit/eavekit-plugin-manager")  # 换个名字、照抄项目名的也不行
LOOK = 60  # 看一遍在后台加的来源，一共最多花这么多秒
STEPS = {"check": "核对和试装配", "stop": "停下服务", "backup": "备份", "upgrade": "升级数据库", "restart": "换上新的"}  # i18n: 写日志用


class Installer:
    def __init__(self, module: str, root: Path, sources: Sequence[Source], wait: float = 120, get: Callable[..., bytes] = fetch,
                 prefer: Mapping[str, str] | None = None, an_hour: int = 30, lines: str = "", built_in: Source | None = None) -> None:
        """prefer 是同一个项目几家来源都有时用哪一家：{项目名: 来源名}。an_hour 是一小时最多真的动手几次：
        网页要是被攻破，反复装卸签过名的插件，也不能一直让服务停着、把备份塞满硬盘。lines 是线路清单的网址，不写就用自带的。built_in 是内置的官方来源。"""
        self.module, self.root, self.store, self.wait, self.get = module, root, Store(root), wait, get
        self.shops = Shops(root, sources, lines=lines, built_in=built_in)
        self.sources = self.shops.written  # 配置文件里的，和内置的
        self.site, self.prefer, self.an_hour = site(module), dict(prefer or {}), an_hour
        self._seen: dict[str, Any] = {}  # 现在这一代试装配出来的样子
        self._tried: tuple[int, dict[str, Any]] = (-1, {})  # 哪一代试过了、是什么样。试一次要起一个进程把插件全引用一遍，好几秒
        self._listed: dict[str, dict[str, Any]] = {}  # 刚看过的各家清单
        self._doing: tuple[dict[str, Any], str, float] | None = None  # 正在做哪一步、从什么时候开始
        self._took: dict[str, float] = {}
        self.done = threading.Event()
        self.store.make()
        self.half_file = root / "changing.json"
        self._lock = (root / ".lock").open("w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit(f"{root} 已经有一个安装的程序在用") from None  # i18n: 命令行

    # ---------------- 另开的进程，和守着服务的一方 ----------------

    def _child(self, what: str, number: int) -> subprocess.CompletedProcess:
        """check 和 upgrade 要引用插件的代码。站点模块写了 run_child(what, number) 的由它去跑，例如放进一个不联网、看不到备份的容器。"""
        if run := getattr(self.site, "run_child", None):
            return run(what, number)
        return subprocess.run([sys.executable, BOOT, what, self.module, str(self.root), str(number)], capture_output=True, text=True, timeout=1800)

    def _want(self, run: int | None, mark: str = "", must: Sequence[str] = (), shut: bool = False) -> str:
        """请守着的起第几代，或者停下，等它做完，返回它说的 up、failed、stopped，没回音是空的。

        must 里有一个没启动就算没起来；shut 是停下以后门上留一句“暂时关着”。"""
        slip = f"{time.time_ns()}"
        write(self.root / "want.json", {"id": slip, "run": run, "mark": mark, "must": ",".join(must), "shut": shut})
        until = time.monotonic() + self.wait
        while time.monotonic() < until and not self.done.is_set():
            if (got := read_slip(self.store.slips / "runner.json")).get("id") == slip:
                return str(got.get("state"))
            time.sleep(0.05)
        return ""

    def _is_up(self, number: int) -> bool:
        """守着的说它正开着这一代。"""
        want, got = read(self.root / "want.json", {}), read_slip(self.store.slips / "runner.json")
        return want.get("run") == number and got.get("id") == want.get("id") and got.get("state") == "up"

    # ---------------- 来源 ----------------

    def _index(self, source: Source, until: float = 0) -> dict[str, Any]:
        if source.name == LINK:
            return self.shops.pasted()
        file = self.root / "serials.json"
        serials = read(file, {})
        listed = self.shops.listing(source, serials.get(self.shops.counted(source.name), 0), self.get, until)
        write(file, {**serials, self.shops.counted(source.name): listed["serial"]})  # 看的时候可能换了公钥，再问一次名字
        return listed

    def _offers(self) -> tuple[list[Item], dict[str, str]]:
        """各个来源里有什么，和哪些来源没看成、为什么。"""
        out, bad, until, self._listed = [], {}, time.monotonic() + LOOK, {}
        for name, source in self.shops.live().items():
            try:
                self._listed[name] = self._index(source, until)
                rows = self._listed[name]["plugins"]
                key = self.shops.every()[name].key if name != LINK else ""  # 刚才可能换了公钥
                for r in rows:
                    if name in self.sources or r["name"] not in CORE and r["project"] not in OURS:  # 框架和插件管理自己只认配置文件里的来源
                        out.append(Item.of(r, name, source.called, r.get("by", "") if name == LINK else key))
            except Refused as e:
                bad[name] = reason(e)
            except Exception:
                log.exception("看来源 %s 时出错", name)
                bad[name] = T("index.failed", source=source.called)
        return self._ours_first(out), bad

    def _ours_first(self, offers: list[Item]) -> list[Item]:
        """配置文件里的来源和内置的都有同一个项目，用配置文件里的：以前就写好来源的站点，照旧。从内置的装的、prefer 指定了内置的除外。"""
        if not (home := self.shops.built_in):
            return offers
        ours = {x.key for x in offers if x.source in self.sources and x.source != home}
        now = self.store.generation()
        return [x for x in offers if x.source != home or x.key not in ours or now.get(x.name, {}).get("source") == home or self.prefer.get(x.key) == home]

    def _other_hand(self, x: Item, now: Mapping[str, Mapping[str, Any]]) -> bool:
        """装着的是别人签的：链接和后台加的来源，换了作者就不算新版。配置文件里的来源换公钥，是站长在服务器上换的，照旧算。"""
        mine = now.get(x.name, {})
        return mine.get("source") == x.source and x.source not in self.sources and mine.get("by") != x.by

    def _refresh_after(self) -> None:
        """事情已经做完了，顺便再看一遍。看的时候出错，不算那件事没成。"""
        try:
            self.refresh()
        except Exception:
            log.exception("做完以后再看来源时出错")

    def refresh(self) -> None:
        """看一遍各个来源有什么，写给后台看，后台自己不连外面。每个插件只留最新的五版。"""
        self.shops.roads.look()
        late = self.shops.renew(self.store.generation())
        offers, bad = self._offers()
        self.shops.saw(self.shops.live().keys() - bad.keys() - {LINK})
        self._look()
        now = self.store.generation()
        mine = {n for n, x in now.items() if x["source"] == LINK}
        # 贴过没装的、换了作者的，不列出来
        offers = [x for x in offers if (x.source != LINK or x.name in mine) and not self._other_hand(x, now)]
        rows, pictures, known = [], {}, self.shops.trusted()
        for source, name in sorted({(x.source, x.name) for x in offers}):
            mine = sorted((x for x in offers if (x.source, x.name) == (source, name)), key=lambda x: Version(x.version), reverse=True)
            for x in mine[:5]:
                hard, soft = self._problems(x)
                if x.name in CORE and not usable(x.name, x.version) and x.version != built_in(x.name):
                    hard.append(T("core.far", have=built_in(x.name)))
                ours = next((w for w in map(wants.parse, x.depends) if w.project == FRAMEWORK), None)
                if ours and not ours.allows(self._seen["framework"]) and not any(ours.allows(y.version) for y in offers if y.key == FRAMEWORK and usable(y.name, y.version)):
                    soft.append(T("fits.framework", want=str(ours).removeprefix(FRAMEWORK).strip(), have=self._seen["framework"]))
                keep = ("name", "version", "title", "about", "notes", "project", "essential", "depends", "suggests", "needs", "uses", "provides")
                drawn = x.row.get("icon", "")  # 以前的来源没有标签和图标
                shown = {"tags": self._tags(x.row), "i18n": tongues(x.row.get("i18n")), "languages": languages(x.row.get("languages")),
                         "icon": icon.clean(drawn) if isinstance(drawn, str) else ""}
                if x is mine[0]:  # 截图只放最新一版的
                    pictures |= dict.fromkeys(shots.listed(x.row), source)
                    shown["shots"] = shots.listed(x.row)
                rows.append({**{k: x.row[k] for k in keep}, **shown, "source": source, "problems": hard, "versions": soft,
                             **credit(x.row, self._kind(source, x.by)), "trusted": x.by in known})
        # 先把清单写出来，图慢慢取，取完再补上。drawing 是还有图在路上
        told = {"at": time.time(), "bad": [*bad.values(), *late], "sources": self.shops.told(bad), "authors": self.shops.authors(),
                "credits": self._credits(now, known), "tag_names": self._tag_names()}
        for more in (True, False):
            have = {f.name for f in self._shots_home().iterdir()} if more else self._shots(pictures)
            if more and pictures.keys() <= have:
                continue
            shown = [{**r, "shots": [x for x in r.get("shots", ()) if x in have]} for r in rows]
            write(self.root / "available.json", pack({**told, "plugins": shown, "drawing": more}))

    def _kind(self, source: str, by: str) -> str:
        """见 credit.py。官方不官方只看是谁签的，叫什么名字、写了什么都不算。"""
        return "official" if by in official.KEYS else "site" if source == SITE or source in self.sources else "other"

    @staticmethod
    def _tags(row: Mapping[str, Any]) -> list[str]:
        mark = row.get("tags", ())
        return [] if written.bad_tags(mark) else list(mark)

    def _was(self, what: str) -> dict[str, Any]:
        """上次写给后台看的，这次没看成官方清单时用。"""
        try:
            return unpack(read(self.root / "available.json", {})).get(what, {})
        except ValueError:
            return {}

    def _tag_names(self) -> dict[str, dict[str, str]]:
        """功能标签的顺序和其他语言的名称，只认官方清单里的。"""
        every = self.shops.every()
        got = next((tag_names(x.get("tag_names")) for n, x in self._listed.items() if n in every and every[n].key in official.KEYS), None)
        return self._was("tag_names") if got is None else got

    def _official(self) -> dict[str, dict[str, Any]]:
        """官方清单里每个插件的一行，作者和项目每版都一样。"""
        every = self.shops.every()
        return {r["name"]: r for n, got in self._listed.items() if n in every and every[n].key in official.KEYS for r in got["plugins"]}

    def _credits(self, now: Mapping[str, Mapping[str, Any]], known: Collection[str]) -> dict[str, dict[str, Any]]:
        """装着的每个插件是谁写的。官方签的看官方清单，这次没看成就用上次记的；别的看它自己的代码。

        站点自带的和配置文件里的来源，是站长自己放上去的：官方清单里有同一个项目，就用清单里的作者、标签和其他语言，和市场里一样。stranger 是作者已经不受信任。"""
        listed, was, out = self._official(), self._was("credits"), {}
        for p in [*self._seen["plugins"], {"name": "eavekit", "project": FRAMEWORK}]:
            n, x = p["name"], now.get(p["name"], {})
            source, by = x.get("source", SITE), x.get("by", "")
            kind, row = self._kind(source, by), listed.get(n, {})
            if kind != "other" and row.get("project", "") == p.get("project"):
                out[n] = {**credit(row, kind), "listed": True, "tags": self._tags(row), "i18n": tongues(row.get("i18n"))}
            elif kind == "official" and was.get(n, {}).get("kind") == kind:
                out[n] = was[n]
            else:
                out[n] = {**credit({**p, "authors": self._wrote(n, x) if x else []}, kind), "listed": False}
            out[n]["stranger"] = bool(by) and source not in self.sources and by not in known
        return out

    def _wrote(self, name: str, which: Mapping[str, Any]) -> list[str]:
        """装着的插件自己写的作者。"""
        try:
            module, _, kind = self.store.about(name, which)["module"].partition(":")
            return wrote((self.store.home(name, which) / "py" / module / "__init__.py").read_text("utf-8"), kind)
        except (OSError, KeyError, ValueError):
            return []

    def _shots_home(self) -> Path:
        (home := self.root / "shots").mkdir(exist_ok=True)
        return home

    def _shots(self, wanted: Mapping[str, str]) -> set[str]:
        """把截图取回来，后台给浏览器看。wanted 是 {名字: 从哪个来源}，同一家的挨在一起。取不到就没有图，不算错。返回手里有的。"""
        home, live = self._shots_home(), self.shops.live()
        for f in home.iterdir():
            if f.name not in wanted:
                f.unlink()
        todo: dict[str, list[str]] = {}
        for name, source in wanted.items():
            if source in live and not (home / name).exists():
                todo.setdefault(source, []).append(name)
        for source, names in todo.items():
            until = time.monotonic() + LOOK / len(todo)  # 每家分到一样多，一家再慢，别家的图也取得到。没来得及的下次再取
            for name in names:
                if time.monotonic() > until:
                    break
                def one(get: Callable[[str], bytes], name=name, url=live[source].url) -> bytes:
                    if not shots.right(name, data := get(f"{url}/shots/{name}")):
                        raise Refused("图和名字对不上")  # i18n: 只写进日志
                    return data

                try:
                    data = self.shops.through(one, live[source], self.get, until, shots.EACH)
                except (OSError, Refused) as e:
                    log.info("没有取到截图 %s：%s", name, e)
                    continue
                (half := home / f".{name}").write_bytes(data)
                half.replace(home / name)
        return {f.name for f in home.iterdir()}

    def _problems(self, x: Item) -> tuple[list[str], list[str]]:
        hard, soft = fits(x.row, self._seen["protocol"])
        least = read(self.root / "one_way.json", {}).get(x.name)
        if least and Version(x.version) < Version(least):
            hard.append(T("core.one_way", version=least))
        return hard, soft

    # ---------------- 先算清楚要动哪些 ----------------

    def _look(self, again: bool = False) -> dict[str, Any]:
        """现在这一代的样子：装着哪些、用着哪一版框架、哪些没启动。同一代的代码不会变，试过就记着，again 是重新试一次。"""
        now = self.store.current
        if again or self._tried[0] != now:
            self._tried = now, self._check(now)
        self._seen = self._tried[1]
        return self._seen

    def _have(self, now: Mapping[str, Any], got: Mapping[str, Any]) -> list[Item]:
        """装着的，框架和站点自己带的也在内。"""
        mine, listed = {n: x for n, x in now.items() if n not in CORE or usable(n, x["version"])}, self._official()  # 镜像已经更新过它的，不算
        out = []
        for p in got["plugins"]:
            p = {**p, "title": named(p, other=listed.get(p["name"], {}).get("i18n"))}
            if (n := p["name"]) in mine:
                told = self.store.about(n, mine[n])
                p = {**p, "requires": told["requires"], "protocol": told["protocol"]}
            out.append(Item.of(p, mine[n]["source"], self.shops.called(mine[n]["source"])) if n in mine else Item.of(p, SITE))
        return [*out, Item("eavekit", got["framework"], mine["eavekit"]["source"] if "eavekit" in mine else SITE, T("framework.title"), FRAMEWORK, essential=True)]

    def _command(self, url: str) -> tuple[Mapping[str, Any], dict[str, Any]]:
        """命令或链接要装哪一版，返回（名字、版本、来源），和给人看的几样。别人的来源还没加过，抛 Stranger，里面写着要加什么。"""
        want = command.parse(url)
        if isinstance(want, str):
            return self._linked(want)
        offers, bad = self._offers()
        ours = [x for x in offers if x.source in self.sources]  # 内置的和配置文件里的，后台加的来源不能冒充官方
        if want.owner:
            homes = [f"{want.owner}/{x}".lower() for x in (want.repo, *(() if want.full else (f"{command.SHORT}{want.repo}",)))]
            found = next((got for home in homes if (got := [x for x in ours if x.project.lower() == home])), [])
            if not found:
                return self._theirs(want, offers, bad)
        elif not (found := [x for x in ours if command.called(want, x.name, x.project)]):
            off = self.shops.built_in and self.shops.built_in not in self.shops.live()
            why = T("official.off") if off else both([bad[n] for n in bad if n in self.sources])
            raise Refused(T("official.none_why", name=want.repo, why=why) if why else T("official.none", name=want.repo))
        return self._pick(found, want.version)

    def _linked(self, url: str) -> tuple[Mapping[str, Any], dict[str, Any]]:
        got = self.shops.paste(url, have=self.store.generation())
        return {**got, "source": LINK}, {"by": self.shops.who(got["by"]), "able": {k: got.get(k, []) for k in ("provides", "needs", "uses")}}

    def _pick(self, found: Sequence[Item], version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """同一个插件的几版里挑一版，没说就要最新的。"""
        last = max(found, key=lambda x: Version(x.version))
        one = next((x for x in found if x.version == version), None) if version else last
        if one is None:
            raise Refused(T("pick.none", title=last.called, version=version, last=last.version))
        if self.store.generation().get(one.name, {}).get("version") == one.version:
            raise Refused(T("pick.have", title=one.called, version=one.version))
        return {"name": one.name, "version": one.version, "source": one.source}, {"by": self.shops.who(one.by), "able": {}, "depends": list(one.row.get("depends", ()))}

    def _theirs(self, want: command.Wanted, offers: Sequence[Item], bad: Mapping[str, str]) -> tuple[Mapping[str, Any], dict[str, Any]]:
        """别人的插件：照仓库里写的来源找。"""
        if (told := command.look(self.shops.get, want)) is None:
            return self._linked(f"https://github.com/{want.owner}/{want.repo}" + (f"/releases/tag/v{want.version}" if want.version else ""))
        name, project, source = told["name"], told["project"], told["source"]
        if name in CORE:
            raise Refused(T("theirs.core", project=project))
        home, new, listed = self.shops.sees(**source, project=project)
        mine = self.store.generation().get(name)
        if mine and new.get("drop") == mine["source"]:
            raise Refused(T("theirs.key", project=project, was=new["was"], now=mark(source["key"]), name=name))
        if mine and mine["source"] != home:
            raise Refused(T("wanted.source", name=name, source=self.shops.called(mine["source"])))
        if home in bad:
            raise Refused(bad[home])
        rows = [x for x in offers if x.source == home] if home else [Item.of(r, source["name"], source["url"], source["key"]) for r in listed["plugins"]]
        found = [x for x in rows if x.name == name and x.project.lower() == project.lower()]
        if not found:
            raise Refused(T("theirs.none", project=project))
        what, more = self._pick(found, want.version)
        if not new and source["key"] in self.shops.trusted():
            return what, more
        one = next(x for x in found if x.version == what["version"])
        e = Stranger(T("named", title=one.called, version=one.version), source["key"], one.row, home or source["url"])
        e.author |= {**new, "repository": f"https://github.com/{project}", "plugin": {"title": one.called, "version": one.version, "depends": more["depends"]}}
        raise e

    def _wanted(self, one: Mapping[str, Any], offers: Sequence[Item], bad: Mapping[str, str], now: Mapping[str, Mapping[str, Any]], have: Sequence[Item]) -> Item:
        """点名要的这一版，来源里有没有、能不能从这里换。"""
        name = one["name"]
        target = next((x for x in offers if (x.name, x.version, x.source) == (name, one["version"], one["source"])), None)
        if target is None:
            raise Refused(T("wanted.none_why", source=self.shops.called(one["source"]), name=name, version=one["version"], why=both([*bad.values()])) if bad
                          else T("index.missing", source=self.shops.called(one["source"]), name=name, version=one["version"]))
        if target.by not in self.shops.trusted():
            raise Stranger(T("named", title=target.called, version=target.version), target.by, target.row, target.shop)
        if self._other_hand(target, now):
            raise Refused(T("wanted.author", title=target.called))
        there = next((x for x in have if x.name == name), None)
        if name in CORE and not usable(name, target.version):
            raise Refused(T("core.only", have=built_in(name)))
        if there and there.source not in (target.source, SITE):
            raise Refused(T("wanted.source", name=name, source=there.shop))
        if name not in CORE and (there and there.source == SITE or name not in now and taken(f"eavekit_{name}")):
            raise Refused(T("wanted.built_in", name=name))
        return target

    def _group(self, ask: Mapping[str, Any]) -> dict[str, Any]:
        """要装的整组，写成给人看的单子。digest 是它的指纹：确认的是哪一张，动手前就要还是那一张。ask 的 more 是一起点的另外几个。"""
        now, got = self.store.generation(), self._look()
        (offers, bad), have, asked = self._offers(), self._have(now, got), [ask, *ask.get("more", ())]
        away = {x["project"] or x["name"]: x["title"] or x["name"] for x in got.get("gone", ())}
        offers = [x for x in offers if x.key not in away or any((x.name, x.source) == (one["name"], one["source"]) for one in asked)]
        target, *more = (self._wanted(one, offers, bad, now, have) for one in asked)
        if more and {x.name for x in (target, *more)} & {*CORE}:
            raise Refused(T("group.core"))
        if min(len({x.name for x in (target, *more)}), len({x.key for x in (target, *more)})) < len(asked):
            raise Refused(T("group.twice"))
        for x in (target, *more):
            if lack := [away[w.project] for w in map(wants.parse, x.depends) if w.project in away]:
                raise Refused(T("group.away", title=x.called, plugins=lack))
        known = self.shops.trusted()  # 顺带装上的、一起更新的，也只能是认识的人签的
        offers = [x for x in offers if x.by in known and not self._other_hand(x, now)]
        # 贴过没装的，不会被别的插件顺带装上
        offers = [x for x in offers if x.source != LINK or x in (target, *more) or now.get(x.name, {}).get("source") == LINK]
        hard, soft = self._problems(target)
        if more:  # 几个一起时说清是哪一个。对不上的不能混在一堆里强制，要单独装
            hard, soft = [T("about", title=x.called, why=why) for x in (target, *more) for why in sum(self._problems(x), [])], []
        if hard or soft and not ask.get("force"):
            raise Refused(both([*hard, *soft]))
        if target.key == FRAMEWORK:
            plan = move_framework(target, have, offers, got["replace"], got["broken"])
        else:
            plan = solve(target, have, offers, got["replace"], self.prefer, bool(ask.get("force")), got["protocol"], more)
        if ask.get("force"):  # 强制的是哪几条，也写进单子
            soft += _loose(target, have, plan, got["replace"])
        old = {x.name: x for x in have}
        items = []
        for x, why in plan.items:
            before = old.get(x.name)
            items.append({
                "name": x.name, "title": x.called, "by": x.by, "version": x.version, "from": before.version if before else "", "source": x.source, "sha256": x.row["sha256"],
                "project": x.project, "about": x.row["about"], "notes": x.row["notes"], "why": why, "essential": x.essential,
                "now_essential": bool(x.essential and before and not before.essential),
            })
        framework = next((x.version for x, _ in plan.items if x.key == FRAMEWORK), got["framework"])
        out = {"items": items, "suggests": plan.suggests, "versions": soft, "framework": framework, "generation": self.store.current}
        out |= {"unsure": [old[n].called for n in plan.unsure]}
        out["stops"] = [{"name": n, "title": old[n].called, "why": why, "because": because} for n, (why, because) in plan.stops.items()]
        opens = [{"name": n, "title": old[n].called} for n in _asleep(plan, have, ask.get("off", got["off"]), got["replace"])]
        # 先打开哪些不算进指纹：确认以后后台就把它们打开了，再算一遍自然没有了
        credits = {x.name: credit(x.row, self._kind(x.source, x.by)) for x, _ in plan.items}
        return {**out, "opens": opens, "credits": credits, "digest": hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()}

    def plan(self, ask: Mapping[str, Any]) -> None:
        what, more = {k: ask[k] for k in ("id", "name", "version", "source", "force", "more")}, {}
        try:
            if "off" not in ask:  # 后台没说哪些停用着，自己去看
                self._look(again=True)
            if ask["do"] == "link":  # 先找到要装的是哪一版，后面和从来源装一样
                got, more = self._command(ask["url"])
                what |= {k: got[k] for k in ("name", "version", "source")}
            out = {**self._group({**ask, **what}), **more, "state": "ready"}
        except Stranger as e:
            out = {"state": "refused", "why": reason(e), "author": e.author}
        except (Refused, OSError, subprocess.TimeoutExpired) as e:
            out = {"state": "refused", "why": reason(e)}
        except Exception as e:
            log.exception("算要装哪些时出错")
            out = {"state": "refused", "why": T("fail.odd", what=type(e).__name__)}
        write(self.root / "plan.json", pack({**what, **out}))

    # ---------------- 换一代 ----------------

    def _next(self, ask: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], set[str], set[str]]:
        """换成什么样：下载、核对、解开，返回新的一代、卸掉的内置插件，和事先说好会停的插件。"""
        now, gone = self.store.generation(), {*self.store.gone()}
        if ask["do"] == "bring":  # 内置的装回来，它必须依赖的也一起回来
            away = {x["name"]: Item.of(x, SITE) for x in self._look().get("gone", ())}
            if ask["name"] not in away:
                raise Refused(T("bring.here", name=ask["name"]))
            todo = [away[ask["name"]]]
            while todo:
                x = todo.pop()
                gone.discard(x.name)
                need = {w.project for w in map(wants.parse, x.depends)}
                todo += [y for y in away.values() if y.name in gone and (y.key in need or {*y.provides} & {*x.row.get("needs", ())})]
            return now, gone, set()
        if ask["do"] == "remove":
            got = self._look()
            if ask["name"] not in now and ask["name"] not in {p["name"] for p in got["plugins"]}:
                raise Refused(T("remove.none", name=ask["name"]))
            if ask["name"] in got.get("fixed", ()):
                raise Refused(T("remove.fixed", plugins=[ask["name"]]))
            lone = unused(ask["name"], self._have(now, got), [n for n, x in now.items() if x.get("auto")], got["replace"])
            if set(ask["also"]) - set(lone):
                raise Refused(T("remove.used_again"))
            if ask["name"] not in now:
                gone.add(ask["name"])
            return {k: v for k, v in now.items() if k != ask["name"] and k not in ask["also"]}, gone, set()
        group = self._group(ask)
        if group["digest"] != ask["digest"]:
            raise Refused(T("plan.other"))
        out, asked = dict(now), {ask["name"], *(x["name"] for x in ask["more"])}
        for x in group["items"]:
            source = self.shops.live()[x["source"]]
            which = source, self._listed[source.name], x["name"], x["version"]
            data = self.shops.through(lambda get, which=which: fetch_bundle(*which, get), source, self.get)
            told = about(data)
            if x["name"] not in now and x["name"] not in CORE and taken(told["module"]):
                raise Refused(T("wanted.built_in", name=x["name"]))
            which = {"version": x["version"], "source": source.name, "sha256": x["sha256"], "by": x["by"]}
            self.store.unpack(x["name"], which, data)
            mine = x["name"] in asked
            auto = not mine and (x["name"] not in now or bool(now[x["name"]].get("auto")))
            out[x["name"]] = {**which, "auto": auto, **({"force": f"{x['version']}@{group['framework']}"} if mine and group["versions"] else {})}
        return out, gone, {x["name"] for x in group["stops"]}

    def _check(self, number: int) -> dict[str, Any]:
        """试装配，返回要不要改表、哪些步骤旧版受不了、哪些没启动。"""
        tried = self._child("check", number)
        if tried.returncode:
            raise Refused(T("fail.check", why=_last(tried)))
        return unpack(json.loads(tried.stdout.strip().splitlines()[-1]))

    def change(self, ask: dict[str, Any]) -> None:
        what = {k: ask.get(k) for k in ("id", "do", "name", "version")} | {"more": [x["name"] for x in ask.get("more", ())]}
        self._took, self._doing = {}, None
        try:
            times = self._not_too_often()
            self._at(what, "check")
            # 原来就坏着的不算：试装配看得出来的，和正跑着的服务说没启动的
            old = {*self._look()["broken"], *map(str, read_slip(self.store.slips / "runner.json").get("broken") or [])}
            after, gone, stops = self._next(ask)
            new = self.store.add(after, gone)
            got = self._check(new)
            called = {p["name"]: p["title"] or p["name"] for p in got["plugins"]}
            if got["broken"].keys() - old - stops:  # 记着的可能旧了，说它弄坏了别的之前，再看一次是不是原来就坏的
                old |= {*self._look(again=True)["broken"]}
            if worse := [T("about", title=called.get(n, n), why=why) for n, why in got["broken"].items() if n not in old and n not in stops]:  # 事先说好会停的也不算
                raise Refused(both(worse))
        except (Refused, OSError, subprocess.TimeoutExpired) as e:
            log.warning("没装：%s", e)
            return self.store.tell(**what, state="refused", why=reason(e), at=int(time.time()))
        write(self.root / "times.json", [*times, time.time()])
        now = self.store.generation()
        fresh = {n for n, x in after.items() if now.get(n) != x}
        # 换之前好好的，换完也要都起来：更新一个，不能把用它的弄坏了还说装好了
        must = sorted(fresh | {p["name"] for p in got["plugins"] if p["name"] not in old | stops})
        self._switch({**what, "old": self.store.current, "new": new, "one_way": got["one_way"], "must": must,
                      "purge": [ask["name"], *ask["also"]] if ask.get("purge") else []}, got)

    def _shop(self, ask: Mapping[str, Any]) -> None:
        """改从哪里装，插件不动。"""
        what = {k: ask[k] for k in ("id", "do", "name", "version")}
        try:
            if ask["do"] in LINES:
                self.shops.roads.test() if ask["do"] == "line-test" else self.shops.roads.choose(ask["name"])
                return self.store.tell(**what, state="done", stopped=0, at=int(time.time()))
            self.shops.change(ask["do"], ask["name"], ask["url"], ask["key"])
        except Refused as e:
            return self.store.tell(**what, state="refused", why=reason(e), at=int(time.time()))
        if ask["do"] == "source-drop":  # 以后用这个名字加别的，清单的编号从头来
            write(self.root / "serials.json", {n: x for n, x in read(self.root / "serials.json", {}).items() if n != ask["name"]})
        self._refresh_after()
        self.store.tell(**what, state="done", stopped=0, at=int(time.time()))

    def _not_too_often(self) -> list[float]:
        """这一小时里动过手的时候。文件坏了就当没有，不能因为它以后什么都装不了。"""
        now = time.time()
        try:
            times = [x for x in read(self.root / "times.json", []) if now - 3600 < x <= now]
        except (ValueError, TypeError):
            times = []
        if len(times) >= self.an_hour:
            raise Refused(T("busy.often", times=len(times), wait=int((times[0] + 3600 - now) / 60) + 1))
        return times

    def _at(self, what: Mapping[str, Any], step: str) -> None:
        """做到哪一步，写给页面看，用了多久记进日志。空的是都做完了。usual 是上次各步用了几秒。"""
        now = time.monotonic()
        if self._doing:
            _, last, began = self._doing
            self._took[last] = round(now - began, 1)
            log.info("%s 用了 %.1f 秒", STEPS[last], now - began)
        self._doing = (dict(what), step, now) if step else None
        if step and what.get("do") != "boot":
            self.store.tell(**{k: what.get(k) for k in ("id", "do", "name", "version", "more")}, state="working", step=step, usual=read(self.root / "took.json", {}))

    def _switch(self, half: dict[str, Any], got: dict[str, Any]) -> None:
        """got 是新的一代试装配出来的样子。"""
        live = not half["one_way"] and half["do"] != "boot" and getattr(self.site, "live_backup", False)  # 服务开着就能备份、升级
        half |= {"step": "before" if live else "stop", "saved": None, "mark": secrets.token_hex(8)}
        write(self.half_file, half)
        began = time.monotonic()
        if not live:
            self._at(half, "stop")
            if self._want(None) != "stopped":
                return self._back(half, T("fail.stop"))
        self._at(half, "backup")
        try:
            half["saved"] = self.site.backup()
        except Exception as e:
            log.exception("备份失败")
            return self._back(half, T("fail.backup", what=type(e).__name__))
        if got["pending"]:
            if not live:
                half["step"] = "upgrade"
                write(self.half_file, half)
            self._at(half, "upgrade")
            if (did := self._upgrade(half)) and did.get("busy"):  # 有人正用着那张表，等不到。别让后台一直排队，停下来再做
                log.info("要改的表正在使用，先停下服务再升级数据库")
                live, half["step"], began = False, "stop", time.monotonic()
                write(self.half_file, half)
                self._at(half, "stop")
                if self._want(None) != "stopped":
                    return self._back(half, T("fail.stop"))
                half["step"] = "upgrade"
                write(self.half_file, half)
                self._at(half, "upgrade")
                did = self._upgrade(half)
            if did is None:
                return None  # 已经退回了
            if worse := [did["broken"][n] for n in half["must"] if n in did["broken"]]:
                return self._back(half, both(worse))
        self._at(half, "restart")
        if live:
            began = time.monotonic()
        half["step"] = "start"  # 从这里起，新的随时可能已经对外开了
        write(self.half_file, half)
        if self._want(half["new"], half["mark"], half["must"]) != "up":
            why = self.store.failed(half["mark"])
            return self._back(half, T("fail.start", why=why) if why else T("fail.start_log"))
        stopped = round(time.monotonic() - began, 1)
        self._at(half, "")
        self._tried = half["new"], got
        if half["do"] != "boot":
            write(self.root / "took.json", self._took)
        self._finish(half, stopped=stopped, took=self._took)

    def _upgrade(self, half: dict[str, Any]) -> dict[str, Any] | None:
        """升级数据库，返回哪些没升成。整个没成的当场退回，返回空。"""
        try:
            done = self._child("upgrade", half["new"])
        except subprocess.TimeoutExpired:
            return self._back(half, T("fail.upgrade_late"))
        if done.returncode:
            log.error("数据库升级失败：\n%s", done.stderr)
            return self._back(half, T("fail.upgrade", why=_last(done)))
        return unpack(json.loads(done.stdout.strip().splitlines()[-1]))

    def _finish(self, half: dict[str, Any], **more: Any) -> None:
        """新的起来了，记成现在用的。"""
        now = self.store.generation(half["new"])
        if once := {n: now[n]["version"] for n in half["one_way"] if n in now}:
            write(self.root / "one_way.json", {**read(self.root / "one_way.json", {}), **once})
        self.store.use(half["new"])
        left = self._purge(half)
        self.half_file.unlink()
        # 以后服务自己重启，偶尔起不来的就跳过，不用再等它们都好
        write(self.root / "want.json", {**read(self.root / "want.json", {}), "must": ""})
        cleared = {"purged": not left, "left": left} if half.get("purge") else {}
        self._result(half, state="done", **cleared, stopped=more.get("stopped", 0), took=more.get("took", {}), saved=half["saved"])
        self.store.tidy()
        self._refresh_after()

    def _purge(self, half: dict[str, Any]) -> str:
        """卸掉的已经不在跑了，再删它的数据。删到一半断了，开机收拾时会再来一遍。返回没删成的原因。"""
        if not half.get("purge"):
            return ""
        try:
            done = self._child(f"purge:{','.join(half['purge'])}", half["old"])
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"{type(e).__name__}"
        if done.returncode:
            log.error("数据没有删掉：\n%s", done.stderr)
        return _last(done) if done.returncode else ""

    def _back(self, half: dict[str, Any], why: str) -> None:
        """退回旧的一代。数据库改成旧代码认不得的样子了，就连数据一起退：这时新的还没对外开过，不会丢新写的。

        停不下来、恢复没成、或者新的开过门又起不来的，留着 changing.json，过一会儿再试，这期间不接新的事。"""
        restored = False
        self._doing = None
        if half["step"] == "start" and half["one_way"] and self.store.opened(half["mark"]):
            log.error("%s。新的已经对外开过，不能拿旧备份盖掉新数据，备份是 %s", why, half["saved"])
            why = T("back.opened", why=why)
            return self._result(half, state="failed", why=why, back=False, restored=False, saved=half["saved"])
        if half["step"] in ("upgrade", "start") and half["one_way"]:
            if self._want(None) != "stopped":
                why = T("back.stuck", why=why)
                log.error("%s", why)
                return self._result(half, state="failed", why=why, back=False, restored=False, saved=half["saved"])
            try:
                self.site.restore(half["saved"])
                restored = True
            except Exception:
                log.exception("数据库没有恢复回去。修法：查清上面的原因，用备份 %s 恢复，再重启安装的一方", half["saved"])
                self._want(None, shut=True)
                return self._result(half, state="failed", why=T("back.lost", why=why), back=False, restored=False, saved=half["saved"])
        untouched = half["step"] == "before" and self._is_up(half["old"])  # 还没停过，旧的一直开着，不用重启它
        half["step"] = "stop"  # 数据库已经是旧的样子，再断电也不用再恢复一次
        write(self.half_file, half)
        fine = untouched or self._want(half["old"]) == "up"
        self.half_file.unlink()
        log.error("%s，%s", why, "已回退" if fine else "回退后旧版本仍未启动，请手动检查")
        self._result(half, state="failed", why=why, back=fine, restored=restored, saved=half["saved"])

    def _result(self, half: dict[str, Any], **more: Any) -> None:
        if half["do"] != "boot":  # 开机时自己改表的，不是谁点的
            self.store.tell(**{k: half.get(k) for k in ("id", "do", "name", "version", "more")}, **more, at=int(time.time()))

    # ---------------- 开机和收拾 ----------------

    def recover(self) -> None:
        """上次换到一半断了，照记下的收拾。"""
        half = read(self.half_file)
        if not half:
            return
        if self.store.current == half["new"] and half["new"] != half["old"]:
            return self._finish(half)
        if half["step"] == "start" and (self._is_up(half["new"]) or self._want(half["new"], half["mark"], half["must"]) == "up"):
            return self._finish(half)
        self._back(half, T("fail.cut"))

    def begin(self) -> None:
        if self.half_file.exists():
            self.recover()
        elif (last := self.store.told()).get("state") == "working":  # 下载或核对时断了，什么都还没动
            self.store.tell(**{**last, "state": "failed", "why": T("fail.cut_before"), "back": True, "restored": False})
            if read_slip(self.store.job).get("id") == last.get("id"):
                drop(self.store.job)
        if self.half_file.exists():
            return
        if old := {n: x for n, x in self.store.generation().items() if n in CORE and not usable(n, x["version"])}:
            log.info("镜像里自带的 %s 已经更新，后台更新过的那份不用了", "、".join(old))
            self.store.use(self.store.add({n: x for n, x in self.store.generation().items() if n not in old}))
        now = self.store.current
        try:
            got = self._look_or_built_in()
            now = self.store.current
        except (Refused, OSError, subprocess.TimeoutExpired) as e:
            log.error("服务装不起来：%s。多半是站点升级以后，后台装的插件也要更新", e)
            got = {"pending": False}
        if got["pending"]:  # 站点自己升级了，表也由这里改，一样先备份
            self._switch({"id": "", "do": "boot", "name": "", "version": "", "old": now, "new": now, "one_way": got["one_way"], "must": []}, got)
        elif not self._is_up(now) and self._want(now) != "up":
            log.error("服务起不来，看它的日志")

    def _look_or_built_in(self) -> dict[str, Any]:
        """装不起来，又用着后台更新过的框架或插件管理，就换成镜像自带的再试：那份可能是文件坏了。还不行就照原样。"""
        old = self.store.current
        try:
            return self._look()
        except Refused as e:
            if not (gone := self.store.built_in(CORE)):
                raise
            log.error("服务装不起来：%s。先把后台更新过的 %s 换成镜像里自带的再试", e, "、".join(gone))
            try:
                return self._look()
            except (Refused, OSError, subprocess.TimeoutExpired):
                self.store.use(old)
                raise e from None

    def _read(self, file: Path, dos: Sequence[str]) -> tuple[dict[str, Any], str]:
        """看一张条子，只留认得的几项，每一项都查过写法。返回（条子，哪里不对），看不懂的两样都空。"""
        got = read_slip(file)
        slip = got.get("id")
        if not isinstance(slip, str) or not re.fullmatch(r"[0-9a-f]{16}", slip):
            return {}, ""
        do, name, version, source, at = (got.get(k) for k in ("do", "name", "version", "source", "at"))
        late = "" if isinstance(at, int) and -60 < time.time() - at < FRESH else T("slip.late")
        if do in LINES and do in dos:
            fine = isinstance(name, str) and re.fullmatch(r"[a-z0-9.-]{0,80}", name)
            return ({"id": slip, "do": do, "name": name, "version": ""}, late) if fine else ({"id": slip}, T("slip.wrong"))
        off = got.get("off")  # 哪些停用着，后台直接说，不用为它另起进程去看
        off = {"off": off} if isinstance(off, list) and len(off) < 200 and all(isinstance(x, str) and NAME.fullmatch(x) for x in off) else {}
        if do in SHOPS and do in dos or do == "link" and do in dos:
            url, key = got.get("url", ""), got.get("key", "")
            fine = isinstance(url, str) and len(url) <= 2000 and (do == "link" or isinstance(name, str) and CALLED.fullmatch(name))
            if not fine or do in ("source-add", "author-add") and not is_key(key) or not isinstance(key, str):
                return {"id": slip}, T("slip.key" if fine else "slip.wrong")
            return off | {"id": slip, "do": do, "name": "" if do == "link" else name, "version": "", "source": "", "force": False, "more": [], "url": url, "key": key}, late
        digest, also = got.get("digest", ""), got.get("also", [])
        fine = do in dos and isinstance(name, str) and bool(NAME.fullmatch(name)) and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{0,64}", digest)
        fine = fine and isinstance(also, list) and len(also) < 100 and all(isinstance(x, str) and NAME.fullmatch(x) for x in also)
        if fine and do == "install":
            more, live = got.get("more", []), self.shops.live()
            fine = isinstance(more, list) and len(more) < MANY and not (more and got.get("force")) and all(isinstance(x, dict) and _is_one(x, live) for x in (got, *more))
        if not fine:
            return {"id": slip}, T("slip.wrong")
        ask = off | {"id": slip, "do": do, "name": name, "version": version if do == "install" else "", "source": source}
        ask |= {"digest": digest, "also": also, "force": got.get("force") is True, "purge": do == "remove" and got.get("purge") is True}
        ask["more"] = [{k: x[k] for k in ("name", "version", "source")} for x in got.get("more", [])] if do == "install" else []
        return ask, late

    def _read_job(self) -> dict[str, Any]:
        """取走确认过的条子。写得不对的，编号认得就说一声，认不得就扔掉。"""
        if not self.store.job.is_symlink() and not self.store.job.exists():
            return {}
        ask, why = self._read(self.store.job, ("install", "remove", "bring", *SHOPS, *LINES))
        if ask:
            what = {k: ask[k] for k in ("id", "do", "name", "version") if k in ask}
            self.store.tell(**what, **({"state": "refused", "why": why, "at": int(time.time())} if why else {"state": "working"}))
        else:
            log.warning("已忽略一个无法识别的请求")
        drop(self.store.job)
        return {} if why else ask

    def step(self) -> None:
        if self.half_file.exists():
            return
        if ask := self._read_job():
            try:
                self._shop(ask) if ask["do"] in (*SHOPS, *LINES) else self.change(ask)
            except Exception as e:
                log.exception("%s %s 时出错", ask["do"], ask["name"])
                if self.half_file.exists():
                    self.recover()
                else:
                    what = {k: ask[k] for k in ("id", "do", "name", "version")}
                    self.store.tell(**what, state="failed", why=T("fail.odd", what=type(e).__name__), back=True, restored=False, at=int(time.time()))
        if self.store.wish.is_symlink() or self.store.wish.exists():
            ask, why = self._read(self.store.wish, ("install", "link"))
            drop(self.store.wish)
            if ask and not why:
                self.plan(ask)
        if self.store.look.is_symlink() or self.store.look.exists():
            drop(self.store.look)
            self.refresh()

    def forever(self) -> None:
        try:
            self._safely(self.begin)
            self._safely(self.refresh)
            looked = tried = time.monotonic()
            while not self.done.is_set():
                self._safely(self.step)
                now = time.monotonic()
                if self.half_file.exists() and now - tried > 60:
                    self._safely(self.recover)
                    tried = time.monotonic()
                if now - looked > 6 * 3600:
                    self._tried = -1, {}  # 隔一阵重新试一次，记着的不会一直旧着
                    self._safely(self.refresh)
                    looked = now
                self.done.wait(0.1)
        finally:
            self._lock.close()

    def _safely(self, run: Callable[[], None]) -> None:
        """一次没做成记日志，不让安装的一方退出，也不拖着服务一起停。"""
        try:
            run()
        except Exception:
            log.exception("%s 没做成", run.__name__)


def _is_one(x: Mapping[str, Any], live: Mapping[str, Any]) -> bool:
    """条子上点名要的一个，写法对不对，来源认不认得。"""
    name, version, source = (x.get(k) for k in ("name", "version", "source"))
    return all(isinstance(v, str) for v in (name, version, source)) and bool(NAME.fullmatch(name) and VERSION.fullmatch(version)) and source in live


def _last(done: Any) -> str:
    """报错的最后一行，给后台的人看，全文在日志里。另开的进程单独写了原因的，用它写的，有各种语言。"""
    try:
        return unpack(json.loads(done.stdout.strip().splitlines()[-1]))["why"]
    except (LookupError, TypeError, ValueError, AttributeError):  # 不是框架报的错，或者那一代还是旧版
        pass
    lines = done.stderr.strip().splitlines()
    return lines[-1][:300] if lines else T("fail.silent")


def _loose(target: Item, have: Sequence[Item], plan: Any, replace: Mapping[str, str]) -> list[str]:
    """强制以后，它自己写的哪几条版本范围没对上。"""
    now = {**{x.key: x for x in have}, **{x.key: x for x, _ in plan.items}}
    out = []
    for want in map(wants.parse, target.depends):
        got = now.get(want.project)
        if replace.get(want.project, want.project) == want.project and got and not want.allows(got.version):
            out.append(T("fits.want", want=str(want), have=got.version))
    return out


def _asleep(plan: Any, have: Sequence[Item], off: Sequence[str], replace: Mapping[str, str]) -> list[str]:
    """要用到、装着、却停用着的。装上之前要先打开，不然装好了也用不了。"""
    now = {**{x.key: x for x in have}, **{x.key: x for x, _ in plan.items}}
    out, todo = [], [x for x, _ in plan.items]
    seen = set()
    while todo:
        x = todo.pop()
        if x.key in seen:
            continue
        seen.add(x.key)
        if x.name in off:
            out.append(x.name)
        todo += [now[k] for w in map(wants.parse, x.depends) if (k := replace.get(w.project, w.project)) in now]
    return sorted(out)
