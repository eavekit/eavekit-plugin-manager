"""后台里的插件管理：看装着哪些、开关、装新的、更新、卸掉。

它只能看安装的一方写好的清单、开关插件、留一张条子；真正动手的是 installer.py，那边自己核对签名。"""

import re
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Annotated, Literal

from eavekit import CAPABILITIES, VERSION, Permission, Plugin, icon, wants, written
from fastapi import APIRouter, HTTPException, Request
from fastapi import Path as Path_
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import shots
from .boot import CORE, usable
from .bundle import FRAMEWORK
from .live import LiveKit, meta
from .solve import Item, unused
from .store import MANY, Store, read, write

__all__ = ["LiveKit", "Manager"]


class One(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    source: str = Field(max_length=40)


class Which(One):
    force: bool = False
    more: list[One] = Field(default=[], max_length=MANY - 1)


class Sure(BaseModel):
    plan: str = Field(pattern=r"^[0-9a-f]{16}$")


class Shop(BaseModel):
    name: str = Field(pattern=r"^[\w.-]{1,40}$")
    url: str = Field(max_length=2000, pattern=r"^https://")
    key: str = Field(pattern=r"^[A-Za-z0-9+/]{43}=$")


class Author(BaseModel):
    name: str = Field(pattern=r"^[\w.-]{1,40}$")
    key: str = Field(pattern=r"^[A-Za-z0-9+/]{43}=$")


class Link(BaseModel):
    url: str = Field(min_length=1, max_length=2000)  # 也可以是 eavekit install 那样的命令，认写法的是安装的一方


class Line(BaseModel):
    mirror: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,79}$")


class Also(BaseModel):
    also: list[str] = Field(default=[], max_length=50)
    purge: bool = False


class Along(BaseModel):
    also: list[str] = Field(default=[], max_length=200)


class Manager(Plugin):
    name = "manager"
    title = "插件管理"
    tags = ("后台",)
    protocol = "0.1"
    version = "0.9.5"
    project = "eavekit/eavekit-plugin-manager"
    essential = True
    needs = ("step_up",)
    metadata = meta
    slots = {"menu.badge": "badge", "monitor.checks": "checks"}
    permissions = (Permission("manager:use", "查看、启用和停用插件", "插件管理"), Permission("manager:install", "安装、更新和卸载插件", "插件管理"))

    def __init__(self, folder: Path | None = None, fixed: Iterable[str] = ()) -> None:
        """folder 是放插件的文件夹，不给就只能开关，不能在后台装。fixed 是不能关、也不能卸的，例如登录；写成 {名字: 为什么}，原因就显示在页面上。"""
        self.store, self.fixed = Store(folder) if folder else None, {self.name, *fixed}
        self._reasons = {self.name: "缺少它将无法管理插件", **(fixed if isinstance(fixed, Mapping) else {})}

    def setup(self, kit):
        if not isinstance(kit, LiveKit):
            raise TypeError("用插件管理的站点，把 Kit 换成 eavekit_manager.LiveKit")
        self.kit = kit
        kit.fixed = self.fixed
        if lost := self.fixed - {p.name for p in kit.plugins}:
            raise ValueError(f"fixed 里写了没装的插件 {'、'.join(sorted(lost))}")

    def _here(self) -> dict:
        return self.store.generation() if self.store else {}

    def _web(self, name: str) -> str:
        """这个插件的页面从哪里加载，没有页面的是空的。"""
        got = self._here().get(name)
        return f"/manager/files/{name}/{self.store.folder(got)}/page.js" if got and (self.store.home(name, got) / "web/page.js").is_file() else ""

    def _every(self) -> list[Plugin]:
        """接上的，和没接上的。"""
        return [*self.kit.plugins, *(b.plugin for b in self.kit.broken.values() if b.plugin not in self.kit.plugins)]

    def _lone(self, name: str) -> list[str]:
        """卸掉它以后没人用的，只算当初顺带装上的。"""
        here = self._here()
        have = [Item(p.name, p.version, "", project=p.project, depends=tuple(p.depends), provides=tuple(p.provides),
                     takes=(*p.needs, *p.uses)) for p in self._every()]
        return unused(name, have, [n for n, x in here.items() if x.get("auto")], self.kit.replace)

    def _needed(self, p: Plugin) -> str:
        """为什么不能卸，能卸的是空的。"""
        return self._reasons.get(p.name) or "后台运行必需" if p.name in self.kit.fixed or p.essential else ""

    def _helps(self, p: Plugin) -> list[str]:
        """没有它也能用、但会少些功能的，返回标题。必须有它的在 users_of。"""
        users = self.kit.users_of(p.name)
        return [x.title or x.name for x in self.kit.live() if x is not p and x.name not in users
                and ({*x.uses} & {*p.provides} or p.project and p.project in {w.project for w in wants.of(x, "suggests")})]

    def badge(self, db, user) -> int:
        return len(self.kit.broken) if self.kit.host.can(user, "manager:use") else 0

    def checks(self, db) -> dict[str, str]:
        """没启动的由框架报；这里报最近一天没装成、退回了的。"""
        last = self.store.told() if self.store else {}
        if last.get("state") != "failed" or time.time() - last.get("at", 0) > 86_400:
            return {}
        every = "、".join([str(last.get("name")), *(last.get("more") or [])])
        return {"manager last": f"{every} 安装失败，{'已自动回退' if last.get('back') else '自动回退失败，请在服务器上处理'}：{last['why']}"}

    def _free(self) -> Store:
        """能不能接新的安装。"""
        if not self.store:
            raise HTTPException(404, "此站点未启用在线安装")
        state = self.store.told().get("state")
        if (self.store.root / "changing.json").exists() and state != "working":
            raise HTTPException(409, "上一次操作未完成，请先按提示处理后再安装")
        if state == "working":
            raise HTTPException(409, "正在处理插件，请等待完成")
        return self.store

    def _ask(self, db, me, request, action: str, what: str, detail: str, opens, **slip) -> dict:
        """what 是要请人验证身份的那句话，空的就不用验证。"""
        store, host = self._free(), self.kit.host
        if what:
            host.step_up(db, request, me, what)
        host.audit(db, me, action, slip["name"], detail, request)
        order = {p.name: n for n, p in enumerate(self.kit.plugins)}
        for name in sorted(opens, key=lambda n: order.get(n, -1)):  # 要用到的停用着，先打开；被依赖的在前
            self.kit.switch(db, name, True)
            host.audit(db, me, "plugin.on", name, "", request)
        db.commit()
        self.kit.refresh()
        if not (slip := store.ask(**slip)):
            raise HTTPException(409, "上一项操作尚未完成，请稍候")
        return {"id": slip}

    def routers(self):
        kit, host = self.kit, self.kit.host
        api = APIRouter(prefix="/manager")
        use, change, db_ = host.user("manager:use"), host.user("manager:use", "manager:install"), host.db()

        @api.get("/menu")
        def menu(me=host.user()):
            """开着的插件和它们的页面从哪里加载，前端打开时问一次"""
            return {"plugins": [{"name": p.name, "title": p.title, "web": self._web(p.name)} for p in kit.live()]}

        @api.get("")
        def installed(me=use):
            """装着的、开着没有、哪些没启动和为什么、谁在用它，和上一次安装的结果"""
            here, broken = self._here(), kit.broken

            def one(p):
                b, mine = broken.get(p.name), here.get(p.name, {})
                about, tags = written.about(p)
                if p.name in here:  # 在后台装的不是安装包，简介在它的 plugin.json 里
                    about = about or self.store.about(p.name, mine).get("about", "")
                return {"name": p.name, "title": p.title, "project": p.project, "about": about, "tags": tags,
                        "version": p.version, "on": kit.is_on(p.name), "icon": icon.of(p), "here": p.name in here,
                        "source": mine.get("source", ""), "auto": bool(mine.get("auto")),
                        "forced": p.name in kit.forced, "essential": p.essential, "fixed": p.name in kit.fixed, "users": kit.users_of(p.name),
                        "along": [x.name for x in kit.along(p.name)], "keeps": [x.name for x in kit.keeps(p.name)],
                        "lone": self._lone(p.name) if p.name in here else [],
                        "needed": self._needed(p), "helps": self._helps(p), "why": b.why if b else "", "because": b.because if b else ""}

            def core(row):
                """插件管理自己和框架：镜像里总有一份，后台能换成更新的，不能关也不能卸。"""
                mine = here.get(row["name"], {})
                fresh = bool(mine) and usable(row["name"], mine["version"])
                return {**row, "core": True, "needed": row.get("needed") or "后台运行必需", "here": fresh, "source": mine["source"] if fresh else "", "lone": []}

            blank = {"on": True, "icon": "", "auto": False, "forced": False, "essential": True, "fixed": True, "users": [], "along": [], "keeps": [], "why": "", "because": ""}
            eaves = {"name": "eavekit", "title": "屋檐框架", "project": FRAMEWORK, "about": "加载和运行插件的基础框架",
                     "tags": [], "version": VERSION, **blank, "icon": icon.of(Plugin())}
            rows = [core(eaves), *(core(one(p)) if p.name == self.name else one(p) for p in self._every())]
            last = self.store.told() if self.store else {}
            def away(p):
                """卸掉的内置插件，市场里能装回来。"""
                about, tags = written.about(p)
                keep = ("name", "title", "version", "project", "depends", "needs", "uses", "provides")
                return {k: list(v) if isinstance(v := getattr(p, k), tuple | list) else v for k in keep} | {"about": about, "tags": tags, "icon": icon.of(p)}

            return {"plugins": rows, "gone": [away(p) for p in kit.gone], "can_install": self.store is not None, "last": last, "framework": VERSION}

        @api.get("/available")
        def available(me=use):
            """各个来源里有什么、能不能装，各种能力的说法，和 GitHub 走哪条线路。安装的一方定时去看，这里只读它写好的"""
            nothing = {"at": 0, "plugins": [], "bad": [], "sources": [], "authors": [], "credits": {}, "tag_names": {}}
            road = read(self.store.root / "roads.json", {}) if self.store else {}
            line = {"mirror": road.get("mirror", "auto"), "at": road.get("at", 0), "lines": road.get("lines", []), "can_test": bool(road.get("last"))}
            return {**(read(self.store.root / "available.json", nothing) if self.store else nothing), "github": line, "capabilities": CAPABILITIES}

        @api.post("/refresh", status_code=202)
        def refresh(me=use):
            """马上再看一遍来源"""
            if self.store:
                write(self.store.look, {})
            return {"ok": True}

        @api.post("/plan", status_code=202)
        def plan(body: Which, me=change):
            """想装这一版，`more` 是要一起装的另外几个：先算出要一起动哪些。作者没信任过的，单子里有 `author`。

            算好以后 `GET /manager/plan` 的 `id` 就是返回的这个"""
            if body.more and body.force:
                raise HTTPException(422, "强制安装每次只能选择一个插件")
            return {"id": self._free().plan(do="install", off=kit.turned_off(), **body.model_dump())}

        @api.post("/link", status_code=202)
        def link(body: Link, me=change):
            """贴一条安装命令，或 .eave、GitHub 发布页的地址：找到要装的是哪一版，再和 `/plan` 一样算单子。命令只认写法，不会运行"""
            return {"id": self._free().plan(do="link", off=kit.turned_off(), url=body.url)}

        def shop(db, me, request, do: str, what: str, name: str, detail: str = "", **more) -> dict:
            return self._ask(db, me, request, f"plugin.{do}", what, detail, (), do=do, name=name, **more)

        @api.post("/sources", status_code=202)
        def add_source(body: Shop, request: Request, me=change, db=db_):
            """加一个来源，要刚验证过身份。只是能看到里面的插件，作者另外信任"""
            return shop(db, me, request, "source-add", f"添加来源 {body.name}", body.name, f"{body.url}，公钥 {body.key}", url=body.url, key=body.key)

        @api.post("/sources/{name}/{turn}", status_code=202)
        def change_source(name: Annotated[str, Path_(pattern=r"^[\w.-]{1,40}$")], turn: Literal["on", "off", "remove"], request: Request, me=change, db=db_):
            """打开、停用、去掉一个来源，要刚验证过身份。装好的插件不动，只是看不到新版"""
            do, says = {"on": ("source-on", "启用"), "off": ("source-off", "停用"), "remove": ("source-drop", "移除")}[turn]
            return shop(db, me, request, do, f"{says}来源 {name}", name)

        @api.post("/authors", status_code=202)
        def add_author(body: Author, request: Request, me=change, db=db_):
            """登记一个作者的公钥，以后这个人签过名的都能装，要刚验证过身份"""
            return shop(db, me, request, "author-add", f"信任作者 {body.name}", body.name, f"公钥 {body.key}", key=body.key)

        @api.post("/authors/{mark}/remove", status_code=202)
        def drop_author(mark: Annotated[str, Path_(pattern=r"^[0-9a-f]{4}(-[0-9a-f]{4}){3}$")], request: Request, me=change, db=db_):
            """不再认这个作者，要刚验证过身份。`mark` 是公钥的指纹。装好的插件不动，只是不能再装、再更新"""
            return shop(db, me, request, "author-drop", f"取消信任作者 {mark}", mark, key=mark)

        @api.post("/line", status_code=202)
        def line(body: Line, request: Request, me=change, db=db_):
            """GitHub 上的东西走哪条线路：`auto` 自动、`direct` 直连，或镜像的代号。不用验证身份，它换不了装的是什么"""
            return self._ask(db, me, request, "plugin.line", "", "", (), do="line", name=body.mirror)

        @api.post("/line/test", status_code=202)
        def test_lines(request: Request, me=change, db=db_):
            """从服务器把每条线路测一遍，几秒到十几秒"""
            return self._ask(db, me, request, "plugin.line-test", "", "", (), do="line-test", name="")

        @api.get("/plan")
        def planned(me=change):
            """最近算出来的单子"""
            return self.store.planned() if self.store else {}

        @api.post("/install", status_code=202)
        def install(body: Sure, request: Request, me=change, db=db_):
            """照单子装，要刚验证过身份。返回以后几秒内会重启"""
            got = self._free().planned()
            if got.get("id") != body.plan or got.get("state") != "ready":
                raise HTTPException(409, "安装计划已更新，请重新确认")
            every = "、".join(f"{x['title']} {x['version']}" for x in got["items"])
            opens = [x["name"] for x in got["opens"]]
            slip = {k: got[k] for k in ("name", "version", "source", "force", "digest")} | {"more": got.get("more", [])}
            detail = f"{every}{'，强制安装' if got['versions'] else ''}，{got['digest'][:12]}"
            return self._ask(db, me, request, "plugin.install", f"安装 {every}", detail, opens, do="install", **slip)

        @api.post("/{name}/remove", status_code=202)
        def remove(name: str, body: Also, request: Request, me=change, db=db_):
            """卸掉，数据留着，要刚验证过身份。`also` 是一起清掉的，只能是当初顺带装上、现在没人用的"""
            every = {p.name: p for p in self._every()}
            if name not in every and name not in self._here():
                raise HTTPException(404, "插件未安装")
            if kept := sorted(n for n in {name, *body.also} if n in CORE or n in every and self._needed(every[n])):
                raise HTTPException(422, f"{'、'.join(kept)} 是后台必需的插件，不能卸载")
            if users := kit.users_of(name):
                raise HTTPException(409, f"{'、'.join(users)} 依赖此插件，请先卸载或停用这些插件")
            if set(body.also) - set(self._lone(name)):
                raise HTTPException(409, "要一并卸载的插件正在被使用")
            every = "、".join([name, *body.also])
            return self._ask(db, me, request, "plugin.remove", f"卸载 {every}{' 并删除数据' if body.purge else ''}", f"{every}{'，同时删除数据' if body.purge else ''}", (),
                             do="remove", name=name, also=body.also, purge=body.purge)

        @api.post("/{name}/bring", status_code=202)
        def bring(name: str, request: Request, me=change, db=db_):
            """把卸掉的内置插件装回来，要刚验证过身份。没删过的数据接着用"""
            if name not in {p.name for p in kit.gone}:
                raise HTTPException(404, "没有卸载过此内置插件")
            return self._ask(db, me, request, "plugin.bring", f"安装 {name}", name, (), do="bring", name=name)

        def turn(name: str, on: bool, request: Request, me, db, also: Iterable[str] = ()):
            also = sorted(set(also))
            if not on:
                kit.refresh()
                kit.may_switch(name, on, also)  # 先看能不能停，免得白验证一次身份
                host.step_up(db, request, me, f"停用插件 {'、'.join([name, *also])}")
            kit.switch(db, name, on, also)  # 拿到锁再核对一遍，这次为准
            host.audit(db, me, f"plugin.{'on' if on else 'off'}", name, f"一起停用 {'、'.join(also)}" if also else "", request)
            for x in also:
                host.audit(db, me, "plugin.off", x, f"依赖 {name}，一起停用", request)
            db.commit()
            kit.refresh()
            return {"ok": True}

        @api.post("/{name}/on")
        def on(name: str, request: Request, me=use, db=db_):
            """打开，马上生效"""
            return turn(name, True, request, me, db)

        @api.post("/{name}/off")
        def off(name: str, request: Request, body: Along | None = None, me=use, db=db_):
            """停用，马上生效，数据留着，要刚验证过身份。`also` 是确认过要一起停用的，要和 `GET /manager` 里它的 `along` 一样，不一样回 409，什么都不动"""
            return turn(name, False, request, me, db, body.also if body else ())

        @api.get("/shots/{name}")
        def shot(name: str, me=use):
            """市场里的截图。名字就是内容的指纹，可以一直缓存"""
            if not self.store or not shots.CALLED.fullmatch(name) or not (file := self.store.root / "shots" / name).is_file():
                raise HTTPException(404, "图片不存在")
            kind = {"webp": "image/webp", "png": "image/png", "jpg": "image/jpeg"}[name[65:]]
            return FileResponse(file, media_type=kind, headers={"cache-control": "private, max-age=31536000, immutable", "x-content-type-options": "nosniff"})

        @api.get("/files/{name}/{folder}/{path:path}")
        def files(name: str, folder: str, path: str, me=host.user()):
            """插件的前端文件。地址里有版本和哈希，内容不会变，可以一直缓存"""
            got = self._here().get(name)
            if not got or self.store.folder(got) != folder or not kit.is_on(name) or not re.fullmatch(r"[\w./-]+\.(js|css|svg|png|webp|woff2|json)", path):
                raise HTTPException(404, "文件不存在")
            root = (self.store.home(name, got) / "web").resolve()
            file = (root / path).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                raise HTTPException(404, "文件不存在")
            kind = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".json": "application/json", ".woff2": "font/woff2"}.get(file.suffix)
            return FileResponse(file, media_type=kind, headers={"cache-control": "private, max-age=31536000, immutable", "x-content-type-options": "nosniff"})

        return [api]
