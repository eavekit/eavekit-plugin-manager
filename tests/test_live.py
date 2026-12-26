"""开关马上生效，和管理接口的权限。"""

import json
import time
from types import SimpleNamespace

import pytest
from eavekit import KitError, Plugin, testing
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from eavekit_manager import LiveKit, Manager
from eavekit_manager.child import no_room
from eavekit_manager.store import write


class Shelf(Plugin):
    name, title, protocol, version = "shelf", "书架", "0.1", "0.1.0"
    provides = ("shelf.count",)
    on = {"file.purged": "gone", "site.said": "gone"}
    slots = {"menu.badge": "badge"}

    def __init__(self):
        self.did = []

    def setup(self, kit):
        self.kit = kit
        kit.provide("shelf.count", 3)

    def start(self):
        self.did.append("start")

    def stop(self):
        self.did.append("stop")

    def gone(self, *_):
        self.did.append("heard")

    def badge(self, db, user):
        return 3

    def routers(self):
        api = APIRouter()

        @api.get("/shelf")
        def look(me=self.kit.host.user()):
            return 3

        return [api]


class Reader(Plugin):
    name, title, protocol, version = "reader", "读者", "0.1", "0.1.0"
    needs = ("shelf.count",)


@pytest.fixture
def shelf():
    return Shelf()


@pytest.fixture
def full(host, shelf):
    kit = LiveKit(host, [Manager(), shelf, Reader()])
    kit.keep = 0
    kit.prepare()
    kit.start()
    yield kit
    kit.stop()


@pytest.fixture
def client(full):
    app = FastAPI()
    app.include_router(full.router(), prefix="/api")
    return TestClient(app, headers={"x-can": "manager:use manager:install"})


def test_switch_works_at_once(full, client, shelf, host):
    assert client.get("/api/shelf").json() == 3 and full.service("shelf.count") == 3
    r = client.post("/api/manager/shelf/off")
    assert r.status_code == 409 and "reader" in r.json()["detail"]
    assert client.post("/api/manager/reader/off").json() == {"ok": True}
    assert client.post("/api/manager/shelf/off").json() == {"ok": True}
    assert client.get("/api/shelf").status_code == 503 and full.service("shelf.count") is None and not full.has("shelf.count")
    with host.session() as db:
        assert full.slot("menu.badge", db, None) == []
        full.emit("site.said")
        full.emit("file.purged", db, None)  # 清理类的照样处理
    assert shelf.did == ["start", "stop", "heard"]
    assert client.post("/api/manager/reader/on").status_code == 409  # 它要用的还关着
    client.post("/api/manager/shelf/on")
    assert client.get("/api/shelf").json() == 3 and shelf.did[-1] == "start"
    assert [a[1:3] for a in host.audits] == [("plugin.off", "reader"), ("plugin.off", "shelf"), ("plugin.on", "shelf")]


def test_switches_survive_a_restart_and_reach_other_processes(full, client, host, shelf):
    client.post("/api/manager/reader/off")
    client.post("/api/manager/shelf/off")
    fresh = Shelf()
    other = LiveKit(host, [Manager(), fresh, Reader()])
    other.keep = 0
    other.start()
    assert not other.is_on("shelf") and fresh.did == []
    client.post("/api/manager/shelf/on")
    assert other.is_on("shelf") and fresh.did == ["start"]
    other.stop()
    assert fresh.did == ["start", "stop"]


def test_turning_off_needs_a_fresh_check_and_login_can_be_kept(client, host, shelf):
    host.verified = False
    assert client.post("/api/manager/reader/off").status_code == 428 and client.post("/api/manager/reader/on").status_code == 200
    host.verified = True
    kit = LiveKit(host, [Manager(fixed=("shelf",)), Shelf()])
    kit.prepare()
    app = FastAPI()
    app.include_router(kit.router())
    c = TestClient(app, headers={"x-can": "manager:use manager:install"})
    assert c.post("/manager/shelf/off").status_code == 422 and [p["fixed"] for p in c.get("/manager").json()["plugins"]] == [True, True, True]
    with pytest.raises(ValueError, match="没装的插件"):
        LiveKit(host, [Manager(fixed=("login",))])


def test_off_before_it_was_fixed_comes_back(client, host):
    assert client.post("/api/manager/reader/off").status_code == 200
    kit = LiveKit(host, [Manager(fixed=("reader",)), Shelf(), Reader()])
    kit.start()
    assert kit.is_on("reader")
    kit.stop()


def test_two_people_switch_at_once(full, host):
    """两边都以为还没有这一行。"""
    with host.session() as db:
        full.switch(db, "reader", False)
        full.switch(db, "reader", True)
        db.commit()
    full.refresh()
    assert full.is_on("reader")


def test_manager_stays_on_and_unknown_is_404(client):
    assert client.post("/api/manager/manager/off").status_code == 422
    assert client.post("/api/manager/nobody/off").status_code == 404


def test_without_a_folder_nothing_can_be_installed(client):
    got = client.get("/api/manager").json()
    assert not got["can_install"] and [p["name"] for p in got["plugins"]] == ["eavekit", "manager", "shelf", "reader"]
    assert client.get("/api/manager/available").json()["plugins"] == []
    assert client.post("/api/manager/plan", json={"name": "a", "version": "0.1.0", "source": "main"}).status_code == 404


KEY, MARK = "A" * 43 + "=", "0123-4567-89ab-cdef"


def test_who_can_do_what(kit, host, tmp_path):
    app = FastAPI()
    app.include_router(kit.router())
    nobody, plain, helper, owner = (TestClient(app, headers=h) for h in ({}, {"x-can": ""}, {"x-can": "manager:use"}, {"x-can": "manager:use manager:install"}))
    want, sure = {"name": "notes", "version": "0.1.0", "source": "main"}, {"plan": "0" * 16}
    see = [("GET", "/manager", None), ("GET", "/manager/available", None), ("POST", "/manager/refresh", None),
           ("POST", "/manager/notes/on", None), ("POST", "/manager/notes/off", None)]
    do = [("POST", "/manager/plan", want), ("GET", "/manager/plan", None), ("POST", "/manager/install", sure), ("POST", "/manager/notes/remove", {}),
          ("POST", "/manager/link", {"url": "https://a.example/a.eave"}), ("POST", "/manager/sources", {"name": "远处", "url": "https://a.example", "key": KEY}),
          ("POST", "/manager/sources/main/off", None), ("POST", "/manager/authors", {"name": "某人", "key": KEY}), ("POST", f"/manager/authors/{MARK}/remove", None)]
    for way, path, body in (*see, *do):
        assert nobody.request(way, path, json=body).status_code == 401 and plain.request(way, path, json=body).status_code == 403
    assert all(helper.request(way, path, json=body).status_code == 403 for way, path, body in do) and helper.get("/manager").status_code == 200
    assert nobody.get("/manager/menu").status_code == 401 and plain.get("/manager/menu").status_code == 200 and nobody.get("/manager/files/a/0.1.0/page.js").status_code == 401


def test_only_the_plan_that_was_seen_can_be_installed(kit, host, tmp_path):
    app = FastAPI()
    app.include_router(kit.router())
    owner, job = TestClient(app, headers={"x-can": "manager:use manager:install"}), tmp_path / "ask/job.json"
    (tmp_path / "ask").mkdir(exist_ok=True)
    asked = owner.post("/manager/plan", json={"name": "notes", "version": "0.1.0", "source": "main"}).json()["id"]
    assert owner.post("/manager/install", json={"plan": asked}).status_code == 409  # 还没算好
    plan = {"id": asked, "state": "ready", "name": "notes", "version": "0.1.0", "source": "main",
            "force": False, "versions": [], "opens": [], "digest": "d" * 64, "items": [{"title": "便签", "version": "0.1.0"}],
            "more": [{"name": "mail", "version": "0.1.0", "source": "main"}]}
    write(tmp_path / "plan.json", plan)
    assert owner.post("/manager/install", json={"plan": "1" * 16}).status_code == 409
    host.verified = False
    assert owner.post("/manager/install", json={"plan": asked}).status_code == 428 and not job.exists()
    host.verified = True
    assert owner.post("/manager/install", json={"plan": asked}).status_code == 202
    first = job.read_text()
    assert json.loads(first)["more"] == plan["more"]
    assert json.loads(first)["digest"] == "d" * 64 and host.audits[-1][1:3] == ("plugin.install", "notes") and "便签 0.1.0" in host.audits[-1][3]
    assert owner.post("/manager/install", json={"plan": asked}).status_code == 409 and owner.post("/manager/refresh").status_code == 202
    assert job.read_text() == first  # 后来的、刷新的，都盖不掉先确认的
    for bad in ({"name": "../x"}, {"version": "1"}, {"name": "A"}, {"more": [{"name": "../x"}]}, {"force": True, "more": plan["more"]}, {"more": plan["more"] * 20}):
        assert owner.post("/manager/plan", json={"name": "notes", "version": "0.1.0", "source": "main", **bad}).status_code == 422


def test_a_failed_group_is_told_with_every_name(kit, tmp_path):
    mine = next(p for p in kit.plugins if p.name == "manager")
    last = {"state": "failed", "name": "notes", "why": "mail 坏了", "back": True, "at": time.time()}
    for more, says in (({"more": ["mail"]}, "notes、mail 安装失败，已自动回退：mail 坏了"), ({}, "notes 安装失败，已自动回退：mail 坏了")):
        write(tmp_path / "result.json", {**last, **more})
        assert mine.checks(None) == {"manager last": says}


@pytest.mark.parametrize(("path", "body", "slip"), [
    ("/manager/sources", {"name": "远处", "url": "https://a.example", "key": KEY}, {"do": "source-add", "name": "远处", "url": "https://a.example", "key": KEY}),
    ("/manager/sources/main/on", None, {"do": "source-on", "name": "main"}),
    ("/manager/sources/main/off", None, {"do": "source-off", "name": "main"}),
    ("/manager/sources/远处/remove", None, {"do": "source-drop", "name": "远处"}),
    ("/manager/authors", {"name": "某人", "key": KEY}, {"do": "author-add", "name": "某人", "key": KEY}),
    (f"/manager/authors/{MARK}/remove", None, {"do": "author-drop", "name": MARK, "key": MARK}),
])
def test_where_to_install_from_needs_a_passkey(kit, host, tmp_path, path, body, slip):
    app = FastAPI()
    app.include_router(kit.router())
    owner, job = TestClient(app, headers={"x-can": "manager:use manager:install"}), tmp_path / "ask/job.json"
    (tmp_path / "ask").mkdir(exist_ok=True)
    host.verified = False
    assert owner.post(path, json=body).status_code == 428 and not job.exists()
    host.verified = True
    got = owner.post(path, json=body)
    assert got.status_code == 202
    left = json.loads(job.read_text())
    assert {k: left[k] for k in slip} == slip and left["id"] == got.json()["id"] and host.audits[-1][1] == f"plugin.{slip['do']}"


def test_lines_do_not_need_a_passkey(kit, host, tmp_path):
    """换线路换不了装的是什么，不用验证；只能看的人换不了。"""
    app = FastAPI()
    app.include_router(kit.router())
    owner, looker, job = TestClient(app, headers={"x-can": "manager:use manager:install"}), TestClient(app, headers={"x-can": "manager:use"}), tmp_path / "ask/job.json"
    (tmp_path / "ask").mkdir(exist_ok=True)
    host.verified = False
    assert owner.get("/manager/available").json()["github"] == {"mirror": "auto", "at": 0, "lines": [], "can_test": False}
    for path, body, do in (("/manager/line", {"mirror": "gh-proxy.com"}, "line"), ("/manager/line/test", None, "line-test")):
        assert looker.post(path, json=body).status_code == 403 and not job.exists()
        assert owner.post(path, json=body).status_code == 202 and json.loads(job.read_text())["do"] == do and host.audits[-1][1] == f"plugin.{do}"
        job.unlink()
    assert owner.post("/manager/line", json={"mirror": "../a"}).status_code == 422


def test_only_https_can_be_pasted(kit):
    app = FastAPI()
    app.include_router(kit.router())
    owner = TestClient(app, headers={"x-can": "manager:use manager:install"})
    for url in ("http://a.example/a.eave", "file:///etc/passwd", ""):
        assert owner.post("/manager/link", json={"url": url}).status_code == 422
        assert owner.post("/manager/sources", json={"name": "a", "url": url, "key": KEY}).status_code == 422
    assert owner.post("/manager/sources", json={"name": "a", "url": "https://a.example", "key": "短"}).status_code == 422


def test_broken_ones_are_shown_with_the_reason(host):
    class Bad(Shelf):
        def start(self):
            raise RuntimeError("密钥是 abc")

    kit = LiveKit(host, [Manager(), Bad(), Reader()], tolerate=True)
    kit.prepare()
    kit.start()
    app = FastAPI()
    app.include_router(kit.router())
    got = {p["name"]: p for p in TestClient(app, headers={"x-can": "manager:use"}).get("/manager").json()["plugins"]}
    assert "RuntimeError" in got["shelf"]["why"] and "abc" not in got["shelf"]["why"] and got["reader"]["because"] == "shelf" and got["manager"]["why"] == ""
    with host.session() as db:
        for perms, count in (({"manager:use"}, 2), (set(), 0)):
            assert dict(kit.slot("menu.badge", db, SimpleNamespace(perms=perms)))["manager"] == count
        assert set(dict(kit.ask(db, "monitor.checks")[0])["eavekit"]) == {"eavekit shelf", "eavekit reader"}
    kit.stop()


def test_needs_the_right_kit(host):
    from eavekit import Kit
    with pytest.raises(TypeError, match="LiveKit"):
        Kit(host, [Manager()])
    with pytest.raises(KitError):
        LiveKit(testing.Host(), [Manager()])


def test_room_for_files_is_tried_before_installing(tmp_path):
    class Disk(Plugin):
        name, title, version, protocol, needs = "disk", "网盘", "0.1.0", "0.1", ("storage",)

    host = testing.Site(tmp_path, {"step_up", "storage"})
    kit, new = LiveKit(host, [Manager(), Disk()]), {"disk": {"version": "0.1.0"}}
    room = host.data_dir("disk")
    room.rmdir()
    assert no_room(kit, {}, new) == {} and not room.exists()  # 空的收走，让服务自己建
    assert no_room(kit, {"disk": {"version": "0.0.9"}}, new) == {} and not room.exists()  # 更新时才要放文件的也一样
    (host.data_dir("disk") / "留着").write_text("x")
    assert no_room(kit, {}, new) == {} and [f.name for f in room.iterdir()] == ["留着"]
    host.data_dir = lambda name: tmp_path / "没有这里"
    assert "文件目录不可用" in no_room(kit, {}, new)["disk"]

    def refuse(name):
        raise RuntimeError("先在 config.toml 里写上 data_folder")

    host.data_dir = refuse
    assert "data_folder" in no_room(kit, {}, new)["disk"] and no_room(kit, new, new) == {}  # 装着的不试
    host.engine().dispose()


def test_long_polls_end_when_the_service_stops():
    """挂着等消息的，停的时候马上回 503。已经开始答的让它答完，别的地址不管。"""
    import asyncio

    from eavekit_manager.child import leaving_polls

    async def go(path, speak=False):
        leaving, sent, held = asyncio.Event(), [], []

        async def app(scope, receive, send):
            if speak:
                await send({"type": "http.response.start", "status": 200, "headers": []})
            try:
                await asyncio.sleep(0.3)
            except asyncio.CancelledError:
                held.append("cut")
                raise
            sent.append("end")

        async def send(message):
            sent.append(message.get("status", "body"))

        run = asyncio.ensure_future(leaving_polls(app, ["/transfer/poll"], leaving)({"type": "http", "path": path}, None, send))
        await asyncio.sleep(0.05)
        leaving.set()
        await run
        return sent, held

    assert asyncio.run(go("/api/transfer/poll")) == ([503, "body"], ["cut"])
    assert asyncio.run(go("/transfer/poll", speak=True)) == ([200, "end"], [])
    assert asyncio.run(go("/transfer/peers")) == (["end"], [])


def test_gone_ones_are_not_loaded(host, monkeypatch):
    """卸掉的不接上，问起来算没开着；站点写了必需的不听它的。"""
    monkeypatch.setattr("eavekit_manager.live.mode.gone", frozenset({"reader", "manager", "shelf"}))
    kit = LiveKit(host, [Manager(fixed={"shelf": "站点要用"}), Shelf(), Reader()])
    kit.prepare()
    assert [p.name for p in kit.plugins] == ["manager", "shelf"] and [p.name for p in kit.gone] == ["reader"] and kit.is_on("shelf") and not kit.is_on("reader")
    app = FastAPI()
    app.include_router(kit.router())
    got = TestClient(app, headers={"x-can": "manager:use manager:install"}).get("/manager").json()
    assert {p["name"]: p["needed"] for p in got["plugins"] if "needed" in p}["shelf"] == "站点要用" and [p["name"] for p in got["gone"]] == ["reader"]
