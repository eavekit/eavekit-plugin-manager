"""能随时开关插件的 Kit。关掉以后接口回 503，菜单、位置、定时任务和能力都没有了；清理类的事件照样处理，免得重新打开时留下失效的编号。"""

import importlib
import logging
import sys
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from eavekit import VERSION, Kit, KitError, Plugin, Refuse, i18n, wants
from eavekit.site import absent
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Boolean, Column, MetaData, String, Table, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from .boot import CORE
from .bundle import FRAMEWORK, framework_want
from .store import Store
from .text import T

log = logging.getLogger("eavekit.manager")
meta = MetaData()
switches = Table("manager_switches", meta, Column("name", String(40), primary_key=True), Column("on", Boolean, nullable=False))


@dataclass
class Mode:
    """这个进程怎么装。由 child.py 在建 Kit 之前写好；站点自己跑的，照平时的来。"""

    tolerate: bool = False
    force: dict[str, str] = field(default_factory=dict)
    gone: frozenset[str] = frozenset()  # 在后台卸掉的内置插件


mode = Mode()


def load(store: Store, number: int | None = None) -> list[Plugin]:
    """装这一代的插件。每个版本的代码在自己的文件夹里，只把用到的那个放进引用路径。

    引用不了的，换成一个占位的：接上时报错，站点允许跳过就跳过它。"""
    out = []
    for name, which in store.generation(number).items():
        if name in CORE:  # 框架和插件管理自己，boot.py 已经放好了
            continue
        home, told = store.home(name, which), store.about(name, which)
        sys.path.insert(0, str(home / "py"))
        try:
            ours = framework_want(told)
            if ours and not wants.parse(ours).allows(VERSION) and which.get("force") != f"{which['version']}@{VERSION}":
                why = T("load.framework", name=name, want=ours.removeprefix(FRAMEWORK).strip(), have=VERSION)
                raise KitError(why, name)
            module, _, kind = told["module"].partition(":")
            plugin = getattr(importlib.import_module(module), kind)()
            if (plugin.name, plugin.version) != (name, which["version"]):
                why = T("load.other", name=name, version=which["version"], found=f"{plugin.name} {plugin.version}")
                raise KitError(why, name)
        except Exception as e:  # noqa: BLE001
            plugin = absent(told, e)
        out.append(plugin)
    return out


class LiveKit(Kit):
    keep = 1.0  # 隔多久看一次开关。几个进程各看各的，最多晚这么久
    names: Callable[[Plugin], tuple[str, str]] = staticmethod(i18n.about)  # 插件给人看的名称和说明，插件管理会换成也认清单里的英文

    def __init__(self, host: Any, plugins: Iterable[Plugin] = (), provide: Any = None, replace: Any = None, *,
                 tolerate: bool | None = None, skippable: Collection[str] = (), force: Mapping[str, str] | None = None) -> None:
        """和 Kit 一样。tolerate 不写的，用插件管理守着的服务会跳过坏插件，别的地方照旧严格。"""
        self._off: set[str] = set()
        self.fixed = {"manager"}  # 不能关的，站点用 Manager(folder, fixed=...) 加
        self._seen, self._running = 0.0, False
        self._looking = threading.RLock()  # 开关时插件的 start、stop 里可能又来问
        self._homes: dict[Any, str] = {}  # 接口的函数 → 插件名
        plugins = list(plugins)
        must = {n for p in plugins if p.name == "manager" for n in getattr(p, "fixed", ())}
        self.gone = [p for p in plugins if p.name in mode.gone and p.name not in must and not p.essential]  # 卸掉的：不接上，只留着名字和简介，好装回来
        plugins = [p for p in plugins if p not in self.gone]
        super().__init__(host, plugins, provide, replace, tolerate=mode.tolerate if tolerate is None else tolerate, skippable=skippable, force={**mode.force, **(force or {})})

    # ---------------- 开着哪些 ----------------

    def is_on(self, name: str) -> bool:
        if self._running and time.monotonic() - self._seen > self.keep and self._looking.acquire(blocking=False):
            try:
                self._look()
            finally:
                self._looking.release()
        return name not in self._off and all(p.name != name for p in self.gone)

    def live(self) -> list[Plugin]:
        return [p for p in super().live() if self.is_on(p.name)]

    def gives(self, name: str) -> bool:
        who = self.owner(name)
        return super().gives(name) and (who is None or self.is_on(who.name))

    def turned_off(self) -> list[str]:
        """停用着的，马上去库里看一次。库还没升级过的，当成都开着。"""
        try:
            with Session(self.host.engine()) as db:
                return sorted({r.name for r in db.execute(select(switches)) if not r.on} - self.fixed)
        except SQLAlchemyError:
            return []

    def _look(self) -> None:
        self._seen = time.monotonic()
        try:
            with Session(self.host.engine()) as db:
                off = {r.name for r in db.execute(select(switches)) if not r.on} - self.fixed  # 后来才写进 fixed 的，原来关着也打开
        except Exception:  # noqa: BLE001
            return log.exception("读不到插件的开关，先照原来的")
        turned, self._off = off ^ self._off, off
        ours = [p for p in self.plugins if self._running and p.name in turned and p.name not in self.broken]  # 被依赖的在前
        for p in [*(p for p in reversed(ours) if p.name in off), *(p for p in ours if p.name not in off)]:  # 停的先停依赖别人的，开的先开被依赖的
            try:
                (p.stop if p.name in off else p.start)()
            except Exception:  # noqa: BLE001
                log.exception("插件 %s 开关时出错", p.name)

    def refresh(self) -> None:
        """开关提交以后调，这个进程马上生效，别的进程一秒内生效。"""
        with self._looking:
            self._look()

    def start(self) -> None:
        self._look()
        super().start()
        self._running = True

    def stop(self, patience: float = 30) -> None:
        self._running = False
        super().stop(patience)

    def called(self, plugins: Iterable[Plugin]) -> list[str]:
        return [self.names(p)[0] or p.name for p in plugins]

    # ---------------- 开关 ----------------

    def users_of(self, name: str) -> list[str]:
        """哪些开着的插件必须有它。"""
        it = next((p for p in self.plugins if p.name == name), None)
        return [p.name for p in self.live() if it and p is not it and self._leans_on(p, it)]

    def along(self, name: str, off: Collection[str] | None = None) -> list[Plugin]:
        """停用它时要一起停用的：开着的插件里必须有它的，和必须有这些插件的，一直找到底。off 是停用着的，不给就照这个进程知道的。"""
        on = [p for p in self.plugins if p.name not in self.broken and (self.is_on(p.name) if off is None else p.name not in off)]
        found, todo = {name}, [p for p in self.plugins if p.name == name]
        while todo:
            it = todo.pop()
            more = [p for p in on if p.name not in found and self._leans_on(p, it)]
            found |= {p.name for p in more}
            todo += more
        return [p for p in on if p.name in found and p.name != name]

    def keeps(self, name: str, off: Collection[str] | None = None) -> list[Plugin]:
        """依赖它的插件里，哪些是后台必需的。有的话它就不能停用。"""
        return [p for p in self.along(name, off) if p.name in self.fixed or p.essential]

    def lacks(self, plugin: Plugin, off: Collection[str] | None = None) -> list[str]:
        """它必须有的插件里，哪些关着。"""
        return sorted(p.name for p in self.plugins if p is not plugin and self._leans_on(plugin, p) and (not self.is_on(p.name) if off is None else p.name in off))

    def may_switch(self, name: str, on: bool, also: Collection[str] = (), off: Collection[str] | None = None) -> None:
        """能不能开关，不能的抛 HTTPException。also 是确认过要一起停用的，和现在的情况不一样就不行。"""
        plugin = next((p for p in self.plugins if p.name == name), None)
        if plugin is None:
            raise Refuse(T("plugin_none"), 404)
        if name in self.fixed:
            raise Refuse(T("turn.fixed"), 422)
        if on:
            if lack := self.lacks(plugin, off):
                raise Refuse(T("turn.lacks", plugins=self.called(p for p in self.plugins if p.name in lack)), 409)
            return
        if kept := self.keeps(name, off):
            raise Refuse(T("turn.kept", plugins=self.called(kept)), 422)
        users = self.along(name, off)
        if {p.name for p in users} != set(also):
            changed = T("turn.changed" if also else "turn.confirm")
            raise Refuse(T("turn.along", plugins=self.called(users), then=changed) if users else changed, 409)

    def switch(self, db: Session, name: str, on: bool, also: Collection[str] = ()) -> None:
        """不提交。停用时，also 要正好是 along() 里的那些，它们一起停用。"""
        self._put(db, "manager", True)  # 占住这一行，几个人同时开关的排队，不然会留下开着、依赖却停用了的。它本来就停不了
        off = {r.name for r in db.execute(select(switches)) if not r.on} - self.fixed
        self.may_switch(name, on, also, off)
        for one in (name, *(() if on else also)):
            self._put(db, one, on)

    @staticmethod
    def _put(db: Session, name: str, on: bool) -> None:
        put = update(switches).where(switches.c.name == name).values(on=on)
        if not db.execute(put).rowcount:
            try:
                with db.begin_nested():
                    db.execute(insert(switches).values(name=name, on=on))
            except IntegrityError:  # 两个人同时点
                db.execute(put)

    # ---------------- 接口 ----------------

    def _check_route(self, p: Plugin, route: Any) -> None:
        super()._check_route(p, route)
        self._homes[route.endpoint] = p.name

    def router(self) -> APIRouter:
        def gate(asked: HTTPConnection) -> None:
            if not self.is_on(self._homes[asked.scope["endpoint"]]):
                lang = i18n.pick(asked.headers.get("accept-language", ""), self.host.languages)  # 框架定下语言在这之后
                raise HTTPException(503, T("turn.off").to(lang))

        out = APIRouter()
        out.include_router(super().router(), dependencies=[Depends(gate)])
        return out
