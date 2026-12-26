"""另开的进程，坏插件弄不垮守着的那个：check 试装配，upgrade 升级数据库，serve 提供服务，closed 只回一页“暂时关着”。"""

import hmac
import json
import os
import re
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path
from typing import Any

from eavekit import PROTOCOL, VERSION, KitError

from .live import load, mode
from .site import HEALTH, site
from .store import Store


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
                if message["type"] == "lifespan.startup.complete" and (bad := [f"{kit.broken[n].plugin.title or n}：{kit.broken[n].why}" for n in must if n in kit.broken]):
                    store.fail(mark, "；".join(bad))
                    message = {"type": "lifespan.startup.failed", "message": "；".join(bad)}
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


async def closed(scope: Any, receive: Any, send: Any) -> None:
    """不能跳过的坏了，又退不回去：只说一声关着，不让请求一直挂着。"""
    if scope["type"] == "http":
        head = [(b"content-type", b"text/plain; charset=utf-8"), (b"cache-control", b"no-store"), (b"retry-after", b"60")]
        await send({"type": "http.response.start", "status": 503, "headers": head})
        await send({"type": "http.response.body", "body": "后台暂时不可用。原因和处理方法请查看服务器日志。".encode()})


def describe(kit: Any) -> dict[str, Any]:
    """安装的一方要知道的：差哪些升级、哪些没启动、每个插件依赖谁。"""
    lack = kit.pending()
    todo = {x.removeprefix("没做步骤 ") for x in lack}
    mine = {}
    for name in ("manager", *(p.name for p in kit.plugins)):  # 装在环境里的，它们要哪几版框架写在安装包里
        try:
            mine[name] = [r for r in metadata.requires(f"eavekit-{name.replace('_', '-')}") or [] if re.match(r"eavekit\b(?!-)", r)]
        except metadata.PackageNotFoundError:
            pass
    every = [*kit.plugins, *(b.plugin for b in kit.broken.values() if b.plugin not in kit.plugins)]
    keep = ("name", "title", "version", "project", "essential", "depends", "suggests", "needs", "uses", "provides")
    return {
        "off": kit.turned_off(),
        "pending": bool(lack), "framework": VERSION, "protocol": PROTOCOL, "replace": kit.replace, "broken": {n: b.why for n, b in kit.broken.items()},
        "one_way": sorted({p.name for p in kit.plugins for m in p.migrations if m.when == "start" and f"{p.name}:{m.key}" in todo}),
        "plugins": [{"requires": mine.get(p.name, [])} | {k: list(v) if isinstance(v := getattr(p, k), tuple | list) else v for k in keep} for p in every],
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
            out[p.name] = f"文件目录不可用：{e}"
            continue
        if fresh:
            try:
                folder.rmdir()  # 空的就收走，让服务自己建，两边不是同一个用户时不会写不进去
            except OSError:
                pass  # 以前装过，里面有东西
    return out


def main() -> None:
    what = sys.argv[1]
    import uvicorn

    if what == "closed":
        return uvicorn.run(closed, fd=int(sys.argv[2]), log_level="error", lifespan="off", timeout_graceful_shutdown=2)
    module, root, number = sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
    store, here = Store(root), site(module)
    mode.tolerate = True
    mode.force = {n: x["force"] for n, x in store.generation(number).items() if x.get("force")}
    kit = here.make_kit(load(store, number), root)
    if what == "check":
        kit.router()
        told = describe(kit)
        told["broken"] |= no_room(kit, store.generation(), store.generation(number))
        print(json.dumps(told))
    elif what == "upgrade":
        try:
            kit.prepare(engine=here.owner_engine())
        except KitError as e:
            if not kit.broken or e.plugin:  # 有的没升成，别的升好了：是谁写在下面，由安装的一方决定退不退
                raise
        print(json.dumps({"broken": {n: b.why for n, b in kit.broken.items()}}))
    else:
        kit.check()
        uvicorn.run(healthy(here.make_app(kit), number, store, sys.argv[6], tuple(filter(None, sys.argv[7].split(","))), kit, os.environ.get("EAVEKIT_PROBE", "")),
                    fd=int(sys.argv[5]), log_level="warning", timeout_graceful_shutdown=10, lifespan="on")


if __name__ == "__main__":
    main()
