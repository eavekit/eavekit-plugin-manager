"""最小的站点，带插件管理。SQLite，登录是假的：打开就是站长，装插件时弹一个框当作通行密钥。

    python examples/try.py        准备一个本机的来源，把站点跑起来，照它说的打开网址

真的站点要换掉登录、数据库和备份，见 README 的「安装和开关」。
"""

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

from eavekit import Host
from eavekit.tables import on_sqlite
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from eavekit_manager import LiveKit, Manager

HERE, DATA = Path(__file__).parent, Path(os.environ.get("EXAMPLE_DATA", "example-data"))
PREFIX = "/api"


class Me:
    id = 1


class Site(Host):
    capabilities = frozenset({"step_up"})
    languages = ("zh-CN", "en")  # 开着哪些语言，每次请求按 Accept-Language 选

    def __init__(self):
        self._engine = owner_engine()

    def engine(self):
        return self._engine

    def session(self):
        return Session(self._engine)

    def db(self):
        def get():
            with self.session() as db:
                yield db

        return Depends(get)

    def user(self, *perms):
        def who(request: Request):
            if request.cookies.get("key") != "owner":
                raise HTTPException(401, "请先登录")
            return Me()

        return Depends(who)

    def can(self, user, perm):
        return True

    def step_up(self, db, request, user, what):
        if time.time() - float(request.cookies.get("verified") or 0) > 300:
            raise HTTPException(428, "要再验证一次身份")


# ---------------------------------------------------------------- 给 eavekit_manager 的五样


def owner_engine():
    DATA.mkdir(parents=True, exist_ok=True)
    return on_sqlite(create_engine(f"sqlite:///{DATA / 'site.db'}"))


def make_kit(plugins, folder):
    return LiveKit(Site(), [Manager(folder), *plugins])


def make_app(kit):
    @asynccontextmanager
    async def life(app):
        kit.start()
        yield
        kit.stop()

    app = FastAPI(lifespan=life)
    app.include_router(kit.router(), prefix=PREFIX)
    app.get("/")(page)
    app.get("/shell/{name:path}")(shell)
    return app


def backup() -> str:
    name = f"{time.time_ns()}.db"
    (DATA / "backups").mkdir(exist_ok=True)
    with sqlite3.connect(DATA / "site.db") as a, sqlite3.connect(DATA / "backups" / name) as b:
        a.backup(b)
    return name


def restore(name: str) -> None:
    for extra in ("-wal", "-shm"):
        (DATA / f"site.db{extra}").unlink(missing_ok=True)
    shutil.copyfile(DATA / "backups" / name, DATA / "site.db")


# ---------------------------------------------------------------- 页面外壳

IMPORTS = json.dumps({"imports": {"vue": "/shell/vue.js", "eavekit-web": "/shell/eavekit-web.js", "eavekit-web/i18n.js": "/shell/i18n.js"}})
# import map 用哈希放行，不用开内联脚本
ALLOW = f"'sha256-{base64.b64encode(hashlib.sha256(IMPORTS.encode()).digest()).decode()}'"
POLICY = f"default-src 'none'; script-src 'self' {ALLOW}; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
FILES = {
    "shell.js": HERE / "shell.js", "shell.css": HERE / "shell.css",
    "index.js": HERE.parent / "web/index.js", "page.js": HERE.parent / "web/page.js", "parts.js": HERE.parent / "web/parts.js", "page.css": HERE.parent / "web/page.css",
    "text.js": HERE.parent / "web/text.js", **{f"locales/{x}.json": HERE.parent / f"web/locales/{x}.json" for x in ("zh-CN", "en")},
    "vue.js": Path(os.environ.get("EXAMPLE_VUE", HERE / "vue.js")), "eavekit-web.js": Path(os.environ.get("EXAMPLE_WEB", HERE / "eavekit-web.js")),
    "i18n.js": Path(os.environ.get("EXAMPLE_I18N", HERE / "i18n.js")),
}


def page():
    out = HTMLResponse(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>屋檐小样</title>
<link rel="stylesheet" href="/shell/shell.css"><div id="app"></div>
<script type="importmap">{IMPORTS}</script><script type="module" src="/shell/shell.js"></script></html>""", headers={"content-security-policy": POLICY})
    out.set_cookie("key", "owner", httponly=True, samesite="strict")
    return out


def shell(name: str):
    if name not in FILES or not FILES[name].is_file():
        raise HTTPException(404)
    kind = {"css": "text/css", "json": "application/json"}.get(name.rpartition(".")[2], "text/javascript")
    return FileResponse(FILES[name], media_type=kind, headers={"cache-control": "no-cache"})
