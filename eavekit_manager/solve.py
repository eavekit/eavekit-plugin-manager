"""装一个或几个插件，要一起装、一起更新哪些。只算，不下载，也不动磁盘。

依赖只认项目名和版本范围。凑不齐就停下，说清是谁要的、缺哪一个，不猜，也不自动换别家的。"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from eavekit import wants

from .boot import CORE, usable
from .bundle import FRAMEWORK, Refused, fits, framework_want, speaks
from .text import T, both, named

SITE = "site"  # 写在站点里的，不归这里管。框架和插件管理自己例外，镜像里总有一份，后台能换成更新的


@dataclass(frozen=True)
class Item:
    """一个插件的一个版本：装着的，或者来源里有的。"""

    name: str
    version: str
    source: str
    title: str = ""
    project: str = ""
    depends: tuple[str, ...] = ()
    suggests: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    takes: tuple[str, ...] = ()  # 要用的能力，必须的和可选的都算
    essential: bool = False
    by: str = field(default="", compare=False)  # 签名的公钥
    place: str = field(default="", compare=False)  # 来源给人看的名字
    row: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)  # 清单里的那一行，装着的是空的

    @classmethod
    def of(cls, told: Mapping[str, Any], source: str, place: str = "", by: str = "") -> "Item":
        lists = {k: tuple(told.get(k, ())) for k in ("depends", "suggests", "provides")}
        if ours := framework_want(told):
            lists["depends"] += (ours,)
        takes = (*told.get("needs", ()), *told.get("uses", ()))
        return cls(told["name"], told["version"], source, named(told), told.get("project", ""), **lists, takes=takes,
                   essential=bool(told.get("essential")), place=place, by=by, row=told)

    @property
    def key(self) -> str:
        return self.project or self.name  # 早先装着的可能没写项目名，别人也就依赖不到它

    @property
    def shop(self) -> str:
        return self.place or self.source

    @property
    def called(self) -> str:
        return self.title or self.name


@dataclass(frozen=True)
class Plan:
    items: list[tuple[Item, str]]  # 按先后：要装的，和为什么
    suggests: list[str]  # 装了更好、现在没有的项目
    stops: dict[str, tuple[str, str]] = field(default_factory=dict)  # 更新框架以后会停的：{插件名: (为什么, 因为哪个插件)}
    unsure: list[str] = field(default_factory=list)  # 没写明支不支持新框架的插件名


def solve(target: Item, have: Iterable[Item], offers: Iterable[Item], replace: Mapping[str, str], prefer: Mapping[str, str], force: bool = False,
          protocol: Sequence[int] = (0, 1), more: Sequence[Item] = ()) -> Plan:
    """have 是装着的，offers 是各个来源里的，more 是和 target 一起点的。force 放过 target 自己写的依赖版本范围，别人对它的要求不放过。"""
    old = {x.key: x for x in have}
    by_name = {x.name: x for x in old.values()}
    # 动手前就没对上的（强制装过、本来就没启动的）不算这次的错，不然一个坏了，谁都更新不了
    before = {(x.key, x.version, str(w)) for x in old.values() for w in map(wants.parse, x.depends) if not _met(w, old, replace)}
    shelf: dict[str, list[Item]] = {}
    for x in offers:
        shelf.setdefault(x.key, []).append(x)
    chosen = {x.key: x for x in (target, *more)}
    for x in chosen.values():
        _same_plugin(x, by_name)
    forced = target if force else None
    picks, why, seen = dict(chosen), dict.fromkeys(chosen, T("why.chosen")), set()
    while True:
        state = frozenset((k, x.version, x.source) for k, x in picks.items())
        if state in seen:
            raise Refused(T("solve.conflict", plugins=[T("named", title=x.called, version=x.version) for x in picks.values()]))
        seen.add(state)
        now = {**old, **picks}
        asked: dict[str, list[tuple[Item, wants.Want]]] = {}
        for x in now.values():
            for want in map(wants.parse, x.depends):
                instead = replace.get(want.project, want.project)
                if instead != wants.SITE and (x.key, x.version, str(want)) not in before:
                    asked.setdefault(instead, []).append((x, want if instead == want.project else wants.Want(instead)))
        short = next((k for k, them in asked.items() if any(not _fine(now.get(k), x, w, forced) for x, w in them)), None)
        if short is None:
            break
        picks[short] = _choose(short, asked[short], now.get(short), old.get(short), chosen, forced, shelf, prefer, replace, protocol)
        why[short] = T("why.needed", plugins=list(dict.fromkeys(x.called for x, _ in asked[short] if x.key in picks)))
        _same_plugin(picks[short], by_name)
    order = _in_order(chosen, {**old, **picks}, replace)
    items = [(picks[k], why[k]) for k in order if k in picks]  # 中途挑过、最后用不上的，这里就没有了
    after = {**old, **{x.key: x for x, _ in items}}
    miss = [str(w) for x, _ in items for w in map(wants.parse, x.suggests) if replace.get(w.project, w.project) not in (*after, wants.SITE)]
    return Plan(items, list(dict.fromkeys(miss)))


def _fine(got: Item | None, who: Item, want: wants.Want, forced: Item | None) -> bool:
    return got is not None and (want.allows(got.version) or who == forced)


def _met(want: wants.Want, now: Mapping[str, Item], replace: Mapping[str, str]) -> bool:
    instead = replace.get(want.project, want.project)
    return instead == wants.SITE or instead in now and (instead != want.project or want.allows(now[instead].version))


def _same_plugin(x: Item, by_name: Mapping[str, Item]) -> None:
    there = by_name.get(x.name)
    if there and there.project and x.project and there.project != x.project:
        raise Refused(T("solve.same_name", name=x.name, mine=there.project, other=x.project))
    if there and there.source not in (SITE, x.source):
        raise Refused(T("solve.other_source", name=x.name, mine=there.shop, other=x.shop))


def _choose(project: str, asked: list[tuple[Item, wants.Want]], got: Item | None, old: Item | None, chosen: Mapping[str, Item],
            forced: Item | None, shelf: Mapping[str, list[Item]], prefer: Mapping[str, str], replace: Mapping[str, str], protocol: Sequence[int]) -> Item:
    said = T("solve.needs", all=[T("solve.need", title=x.called, want=str(w)) for x, w in asked])
    if project in chosen:
        raise Refused(T("solve.chosen", needs=said, version=chosen[project].version))
    core = bool(got or old) and (got or old).name in CORE  # type: ignore[union-attr]
    if old and old.source == SITE and not core:
        raise Refused(T("solve.built_in", needs=said, version=old.version))
    source = old.source if old and old.source != SITE else prefer.get(project)
    offers = [x for x in shelf.get(project, []) if source in (None, x.source)]
    if len({x.source for x in offers}) > 1:
        raise Refused(T("solve.many_sources", sources=sorted({x.shop for x in offers}), project=project))
    if core:
        offers = [x for x in offers if usable(x.name, x.version)]
    rules = [w for x, w in asked if x != forced]
    fit = [x for x in offers if all(w.allows(x.version) for w in rules)]
    if old:
        fit = [x for x in fit if wants.number(x.version) >= wants.number(old.version)]  # 不为了别人把它换旧
    if not fit:
        there = sorted({x.version for x in offers}, key=wants.number) or [T("none")]
        raise Refused(T("solve.no_version", needs=said, have=there, old=old.version if old else "", installed=bool(old)))
    fit.sort(key=lambda x: wants.number(x.version), reverse=True)
    good = next((x for x in fit if not sum(fits(x.row, protocol), [])), None)
    if good is None:
        raise Refused(T("solve.unfit", needs=said, title=fit[0].called, version=fit[0].version, why=both(sum(fits(fit[0].row, protocol), []))))
    for first in (k for k, v in replace.items() if v == project):  # 站点指定的替代，要真的顶得上
        lost = sorted({what for x in shelf.get(first, []) for what in x.provides} - set(good.provides))
        if lost:
            raise Refused(T("solve.replace", project=project, first=first, lost=lost))
    return good


def _circle(titles: Sequence[str]) -> str:
    way = titles[0]
    for x in titles[1:]:
        way = T("solve.then", first=way, then=x)
    return T("solve.circle", way=way)


def _in_order(first: Iterable[str], now: Mapping[str, Item], replace: Mapping[str, str]) -> list[str]:
    """从要装的那个往下走，被依赖的在前。"""
    out: list[str] = []
    path: list[str] = []

    def visit(key: str) -> None:
        if key in out:
            return
        if key in path:
            raise Refused(_circle([now[k].called for k in (*path[path.index(key):], key)]))
        path.append(key)
        for want in map(wants.parse, now[key].depends):
            if (instead := replace.get(want.project, want.project)) in now:
                visit(instead)
        path.pop()
        out.append(key)

    for key in first:
        visit(key)
    return out


def move_framework(target: Item, have: Iterable[Item], offers: Iterable[Item], replace: Mapping[str, str], down: Iterable[str] = ()) -> Plan:
    """换框架。和装插件不一样：有的插件还不支持也能换，它们先停着，事先说清楚。有配套新版的一起更新。down 是本来就没启动的，不挡也不算。"""
    down = set(down)
    old = {x.key: x for x in have if x.key != target.key and x.name not in down}
    new_protocol = tuple(map(int, target.row["protocol"].split(".")))
    shelf: dict[tuple[str, str], list[Item]] = {}
    for x in offers:
        shelf.setdefault((x.key, x.source), []).append(x)
    picks: dict[str, Item] = {}
    stops: dict[str, tuple[str, str]] = {}
    unsure = []
    for key, x in old.items():
        mine = next((w for w in map(wants.parse, x.depends) if w.project == FRAMEWORK), None)
        spoken = speaks(asked, new_protocol) if (asked := x.row.get("protocol")) else True  # 强制装过的可能对不上，换了框架就不再放过它
        if mine is None and spoken:
            unsure.append(x.name)
        elif not spoken or not mine.allows(target.version):
            newer = [y for y in shelf.get((key, x.source), [])
                     if wants.number(y.version) > wants.number(x.version) and _takes(y, target) and not sum(fits(y.row, new_protocol), [])]
            if newer:
                picks[key] = max(newer, key=lambda y: wants.number(y.version))
            else:
                want = str(mine).removeprefix(FRAMEWORK).strip() if spoken else asked
                stops[x.name] = (T("stops.framework" if spoken else "stops.protocol", want=want, version=target.version), "")
    while True:  # 一起换新的那几个，自己的依赖和别人对它们的要求也要对得上，对不上就留在原来的版本，先停着
        now = {**{k: x for k, x in old.items() if x.name not in stops}, **{k: x for k, x in picks.items() if x.name not in stops}, target.key: target}
        bad = next(((x, w) for x in now.values() for w in map(wants.parse, x.depends) if not _met(w, now, replace)), None)
        if bad is None:
            break
        x, w = bad
        instead = replace.get(w.project, w.project)
        there = next((y for y in old.values() if y.key == instead), None)
        stops[x.name] = (T("stops.need", want=str(w)), there.name if there and there.name in stops else "")
        picks.pop(x.key, None)
    for x in old.values():
        if x.name in stops and (x.essential or {"login", "safety"} & set(x.provides) or x.source == SITE):
            raise Refused(T("stops.built_in" if x.source == SITE else "stops.needed", title=x.called, why=stops[x.name][0]))
    items = [(target, T("why.update")), *((x, T("why.framework", version=target.version)) for x in picks.values() if x.name not in stops)]
    return Plan(items, [], stops, unsure)


def _takes(x: Item, target: Item) -> bool:
    return all(w.allows(target.version) for w in map(wants.parse, x.depends) if w.project == FRAMEWORK)


def unused(gone: str, have: Iterable[Item], auto: Iterable[str], replace: Mapping[str, str]) -> list[str]:
    """去掉 gone 以后，当初顺带装上、现在没人用的，返回名字。"""
    left, auto = {x.key: x for x in have if x.name != gone}, set(auto)
    out: list[str] = []
    while True:
        used = {replace.get(w.project, w.project) for x in left.values() for w in map(wants.parse, x.depends)}
        taken = {what for x in left.values() for what in x.takes}
        lone = next((x for x in left.values() if x.name in auto and x.key not in used and not taken & set(x.provides)), None)
        if lone is None:
            return out
        out.append(lone.name)
        del left[lone.key]
