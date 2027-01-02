"""另开的进程，坏插件弄不垮守着的那个：check 试装配，upgrade 升级数据库，purge:名字 删掉卸了的插件的数据，serve 提供服务，closed 只回一页“暂时关着”。"""

import asyncio
import hmac
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

from eavekit import PROTOCOL, VERSION, KitError, i18n
from eavekit.tables import UNDONE, done
from sqlalchemy import delete, event

from .live import load, mode, switches
from .site import HEALTH, site
from .store import Store, read
from .text import T, both, pack, reason


def healthy(app: Any, number: int, store: Store, mark: str = "", must: tuple[str, ...] = (), kit: Any = None, probe: str = "") -> Any:
    """包在站点的应用外面，告诉守着的那个：起来了，是第几代，哪些插件没启动。

    mark 是这次换版本的记号。放进第一个真的请求之前先记到盘上：从这以后用户可能写了新数据，不能再拿旧备份盖掉。
    must 是要起来的，有一个没启动就不开门，好让安装的一方干干净净地退回去。
    probe 是守着的才知道的一串字，没带对的当成普通请求，外面的人看不到有这个地址。"""
    opened = not mark

    async def wrapped(scope: Any, receive: Any, send: Any) -> None:
        nonlocal opened
        if scope["type"] == "lifespan":
            async def told(message: Any) -> None:
                bad = [T("about", title=i18n.about(kit.broken[n].plugin)[0] or n, why=kit.broken[n].why) for n in must if kit and n in kit.broken]
                if message["type"] == "lifespan.startup.complete" and bad:
                    store.fail(mark, both(bad))
                    message = {"type": "lifespan.startup.failed", "message": str(both(bad))}
                await send(message)

            return await app(scope, receive, told)
        asked = scope["type"] == "http" and scope["path"] == HEALTH and hmac.compare_digest(dict(scope["headers"]).get(b"x-eavekit-probe", b""), probe.encode())
        if not asked:
            if not opened:
                store.open(mark)
                opened = True
            return await app(scope, receive, send)
        body = json.dumps({"generation": number, "broken": sorted(kit.broken) if kit else []}).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})

    return wrapped


def leaving_polls(app: Any, polls: Sequence[str], leaving: asyncio.Event) -> Any:
    """包在应用外面：服务要停的时候，挂着等消息的长连接马上回 503，不等它自己到点。不然每次停都要陪它等满 10 秒。

    polls 是插件写明的那几个地址，不含站点加的前缀。已经开始回答的让它答完。"""
    ends = tuple(polls)

    async def wrapped(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not ends or not scope["path"].endswith(ends):
            return await app(scope, receive, send)
        begun = False

        async def told(message: Any) -> None:
            nonlocal begun
            begun = True
            await send(message)

        run, out = asyncio.ensure_future(app(scope, receive, told)), asyncio.ensure_future(leaving.wait())
        try:
            await asyncio.wait({run, out}, return_when=asyncio.FIRST_COMPLETED)
            if not run.done() and not begun:
                run.cancel()
                await asyncio.wait({run})
                if not begun:
                    await send({"type": "http.response.start", "status": 503, "headers": [(b"retry-after", b"1"), (b"cache-control", b"no-store")]})
                    return await send({"type": "http.response.body", "body": b""})
            await run
        finally:
            out.cancel()
            run.cancel()

    return wrapped


async def closed(scope: Any, receive: Any, send: Any) -> None:
    """不能跳过的坏了，又退不回去：只说一声关着，不让请求一直挂着。"""
    if scope["type"] == "http":
        lang = i18n.pick(dict(scope["headers"]).get(b"accept-language", b"").decode("latin-1"), (i18n.SOURCE, "en"))
        head = [(b"content-type", b"text/plain; charset=utf-8"), (b"cache-control", b"no-store"), (b"retry-after", b"60")]
        await send({"type": "http.response.start", "status": 503, "headers": head})
        await send({"type": "http.response.body", "body": T("closed").to(lang).encode()})


def describe(kit: Any) -> dict[str, Any]:
    """安装的一方要知道的：差哪些升级、哪些没启动、每个插件依赖谁。"""
    lack = kit.pending()
    todo = {x.removeprefix(UNDONE) for x in lack}
    mine = {}
    for name in ("manager", *(p.name for p in (*kit.plugins, *getattr(kit, "gone", ())))):  # 装在环境里的，它们要哪几版框架写在安装包里
        try:
            mine[name] = [r for r in metadata.requires(f"eavekit-{name.replace('_', '-')}") or [] if re.match(r"eavekit\b(?!-)", r)]
        except metadata.PackageNotFoundError:
            pass
    every = [*kit.plugins, *(b.plugin for b in kit.broken.values() if b.plugin not in kit.plugins)]
    keep = ("name", "title", "version", "project", "essential", "depends", "suggests", "needs", "uses", "provides")
    def row(p: Any) -> dict[str, Any]:
        return {"requires": mine.get(p.name, [])} | {k: list(v) if isinstance(v := getattr(p, k), tuple | list) else v for k in keep} | {"title": i18n.about(p)[0]}

    return {
        "gone": [row(p) for p in getattr(kit, "gone", ())], "fixed": sorted({*getattr(kit, "fixed", ()), *(p.name for p in every if p.essential)}),
        "off": kit.turned_off(),
        "pending": bool(lack), "framework": VERSION, "protocol": PROTOCOL, "replace": kit.replace, "broken": {n: b.why for n, b in kit.broken.items()},
        "one_way": sorted({p.name for p in kit.plugins for m in p.migrations if m.when == "start" and f"{p.name}:{m.key}" in todo}),
        "plugins": [row(p) for p in every],
    }


def no_room(kit: Any, now: dict[str, Any], new: dict[str, Any]) -> dict[str, str]:
    """要放文件的插件，装之前真的放一个试试，免得装上了才说没地方。只试这次新装和更新的，{插件名: 为什么不行}。"""
    out = {}
    for p in kit.plugins:
        if "storage" not in p.needs or p.name in kit.broken or new.get(p.name) == now.get(p.name):
            continue
        try:
            start = time.time()
            folder = kit.host.data_dir(p.name)
            fresh = folder.stat().st_mtime >= start - 1  # 刚建的
            with tempfile.NamedTemporaryFile(dir=folder) as f:
                f.write(b"ok")
                f.flush()
        except Exception as e:  # 站点自己写的函数，抛什么都可能，原话给站长看
            out[p.name] = T("fail.folder", why=f"{e}")
            continue
        if fresh:
            try:
                folder.rmdir()  # 空的就收走，让服务自己建，两边不是同一个用户时不会写不进去
            except OSError:
                pass  # 以前装过，里面有东西
    return out


def patient(engine: Any, most: str = "2s") -> list[bool]:
    """服务开着时改表，等锁最多等这么久：等着的时候，后台读写这张表的也得跟着排队。等不到就在返回的列表里记一笔，由安装的一方停下服务再做。"""
    busy: list[bool] = []

    @event.listens_for(engine, "connect")
    def limit(conn: Any, _: Any) -> None:
        if engine.dialect.name == "postgresql":
            with conn.cursor() as c:
                c.execute(f"SET lock_timeout = '{most}'")
            conn.commit()

    @event.listens_for(engine, "handle_error")
    def note(ctx: Any) -> None:
        e = ctx.original_exception
        if getattr(e, "sqlstate", "") == "55P03" or engine.dialect.name == "sqlite" and "locked" in str(e):
            busy.append(True)

    return busy


def purge(kit: Any, here: Any, names: Sequence[str]) -> None:
    """删掉这几个插件的表、升级记录和开关，不能恢复。文件和设置放在哪只有站点知道，写了 forget 的由它删。

    kit 是卸之前那一代，这样才知道它有哪些表。"""
    every = {p.name: p for p in (*kit.plugins, *(b.plugin for b in kit.broken.values()))}
    if lost := [n for n in names if n not in every or every[n].metadata is None and n in kit.broken]:
        raise SystemExit(f"{'、'.join(lost)} 的代码无法加载，不知道有哪些数据表")  # i18n: 命令行
    engine = here.owner_engine()
    with engine.begin() as db:
        for name in names:
            if (tables := every[name].metadata) is not None:
                tables.drop_all(db)
            db.execute(delete(done).where(done.c.key.startswith(f"{name}:", autoescape=True)))
            db.execute(delete(switches).where(switches.c.name == name))
    if forget := getattr(here, "forget", None):
        for name in names:
            forget(kit, name)


def main() -> None:
    try:
        run(sys.argv[1])
    except KitError as e:
        if sys.argv[1] in ("check", "upgrade"):  # 原因单独写一行，安装的一方拿得到各种语言的；全文照样在错误输出里
            print(json.dumps(pack({"why": reason(e)})))
        raise


def run(what: str) -> None:
    import uvicorn

    if what == "closed":
        return uvicorn.run(closed, fd=int(sys.argv[2]), log_level="error", lifespan="off", timeout_graceful_shutdown=2)
    module, root, number = sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
    store, here = Store(root), site(module)
    mode.tolerate = True
    mode.force = {n: x["force"] for n, x in store.generation(number).items() if x.get("force")}
    mode.gone = frozenset(store.gone(number))
    kit = here.make_kit(load(store, number), root)
    if what == "check":
        kit.router()
        told = describe(kit)
        told["broken"] |= no_room(kit, store.generation(), store.generation(number))
        print(json.dumps(pack(told)))
    elif what.startswith("purge:"):
        purge(kit, here, what.removeprefix("purge:").split(","))
    elif what == "upgrade":
        engine, busy = here.owner_engine(), []
        if read(root / "changing.json", {}).get("step") == "before":  # 服务还开着
            busy = patient(engine)
        try:
            kit.prepare(engine=engine)
        except Exception as e:
            if busy:
                return print(json.dumps({"broken": {}, "busy": True}))
            if not isinstance(e, KitError) or not kit.broken or e.plugin:  # 有的没升成，别的升好了：是谁写在下面，由安装的一方决定退不退
                raise
        print(json.dumps(pack({"broken": {n: b.why for n, b in kit.broken.items()}})))
    else:
        kit.check()
        leaving = asyncio.Event()

        class Server(uvicorn.Server):
            def handle_exit(self, *what: Any) -> None:
                leaving.set()  # 服务自己每 0.1 秒醒一次，等着的马上就知道
                super().handle_exit(*what)

        app = leaving_polls(here.make_app(kit), kit.polls, leaving)
        app = healthy(app, number, store, sys.argv[6], tuple(filter(None, sys.argv[7].split(","))), kit, os.environ.get("EAVEKIT_PROBE", ""))
        Server(uvicorn.Config(app, fd=int(sys.argv[5]), log_level="warning", timeout_graceful_shutdown=10, lifespan="on")).run()


if __name__ == "__main__":
    main()
