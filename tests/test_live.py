"""开关马上生效，和管理接口的权限。"""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from eavekit import KitError, Plugin, testing
from eavekit.tables import on_sqlite
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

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
    assert r.status_code == 409 and r.json()["detail"] == "读者 依赖此插件，也会被一起停用，请确认后再停用"
    assert client.post("/api/manager/reader/off").json() == {"ok": True}
    assert client.post("/api/manager/shelf/off").json() == {"ok": True}
    assert client.get("/api/shelf").status_code == 503 and full.service("shelf.count") is None and not full.has("shelf.count")
    with host.session() as db:
        assert full.slot("menu.badge", db, None) == []
        full.emit("site.said")
        full.emit("file.purged", db, None)  # 清理类的照样处理
    assert shelf.did == ["start", "stop", "heard"]
    assert client.post("/api/manager/reader/on").json()["detail"] == "此插件依赖 书架，请先启用"
    client.post("/api/manager/shelf/on")
    assert client.get("/api/shelf").json() == 3 and shelf.did[-1] == "start"
    assert [a[1:3] for a in host.audits] == [("plugin.off", "reader"), ("plugin.off", "shelf"), ("plugin.on", "shelf")]


class Club(Plugin):
    """依赖读者，读者又依赖书架。"""

    name, title, protocol, version = "club", "书友会", "0.1", "0.1.0"
    project, depends = "x/club", ("x/reader",)

    def __init__(self, did):
        self.did = did

    def start(self):
        self.did.append("club start")

    def stop(self):
        self.did.append("club stop")


class Listed(Reader):
    project = "x/reader"


@pytest.fixture
def chain(host, shelf):
    kit = LiveKit(host, [Manager(), Club(shelf.did), Listed(), shelf])
    kit.keep = 0
    kit.prepare()
    kit.start()
    yield kit
    kit.stop()


@pytest.fixture
def chained(chain):
    app = FastAPI()
    app.include_router(chain.router())
    return TestClient(app, headers={"x-can": "manager:use"})


def _rows(client):
    return {p["name"]: p for p in client.get("/manager").json()["plugins"]}


def test_those_leaning_on_it_go_off_together_once_confirmed(chain, chained, host, shelf):
    """依赖算到底；没确认、确认的不全，什么都不动。"""
    rows = _rows(chained)
    assert sorted(rows["shelf"]["along"]) == ["club", "reader"] and rows["shelf"]["users"] == ["reader"] and rows["shelf"]["keeps"] == []
    assert rows["reader"]["along"] == ["club"] and rows["club"]["along"] == []
    for body in (None, {}, {"also": ["reader"]}, {"also": ["club", "reader", "manager"]}):
        r = chained.post("/manager/shelf/off", json=body)
        assert r.status_code == 409 and "读者" in r.json()["detail"] and "书友会" in r.json()["detail"]
    assert all(chain.is_on(n) for n in ("shelf", "reader", "club")) and host.audits == []
    shelf.did.clear()
    assert chained.post("/manager/shelf/off", json={"also": ["club", "reader", "club"]}).status_code == 200
    assert not any(chain.is_on(n) for n in ("shelf", "reader", "club")) and shelf.did == ["club stop", "stop"]  # 先停依赖别人的
    assert [a[1:4] for a in host.audits] == [
        ("plugin.off", "shelf", "一起停用 club、reader"), ("plugin.off", "club", "依赖 shelf，一起停用"), ("plugin.off", "reader", "依赖 shelf，一起停用")]
    assert all(p["along"] == [] for p in _rows(chained).values())


def test_what_was_confirmed_must_still_be_true(chain, chained, host):
    """看过以后，别人停了或者又打开了依赖它的：不照旧的做。"""
    chained.post("/manager/club/off")
    r = chained.post("/manager/shelf/off", json={"also": ["club", "reader"]})
    assert r.status_code == 409 and r.json()["detail"] == "读者 依赖此插件，也会被一起停用，依赖情况已变化，请重新确认" and chain.is_on("shelf")
    chained.post("/manager/club/on")
    assert chained.post("/manager/shelf/off", json={"also": ["reader"]}).status_code == 409 and chain.is_on("reader")
    chained.post("/manager/reader/off", json={"also": ["club"]})
    assert chained.post("/manager/shelf/off", json={"also": ["club", "reader"]}).json()["detail"] == "依赖情况已变化，请重新确认"
    assert chained.post("/manager/shelf/off").status_code == 200


def test_another_process_changed_it_just_now(chain, chained, host):
    """这个进程还没看到别人刚改的，真正动手时照库里的核对。"""
    chained.post("/manager/club/off")
    chain.keep = 1e9
    with host.session() as db:
        chain._put(db, "club", True)
        db.commit()
    assert not chain.is_on("club")
    with host.session() as db, pytest.raises(HTTPException) as e:
        chain.switch(db, "shelf", False, ["reader"])
    assert e.value.status_code == 409 and "书友会" in e.value.detail


def test_two_people_at_the_same_moment(chain, chained, host):
    """一个正在打开依赖它的，还没提交；另一个来停它，要等前一个做完再核对，不会留下开着、依赖却停用了的。"""
    chained.post("/manager/club/off")
    got, apart = [], on_sqlite(create_engine(host.engine().url))  # 测试的站点只有一条连接，另一个人要用自己的

    def other():
        with Session(apart) as db:
            try:
                chain.switch(db, "shelf", False, ["reader"])
                db.commit()
                got.append(200)
            except HTTPException as e:
                got.append(e.status_code)

    with host.session() as db:
        chain.switch(db, "club", True)
        late = threading.Thread(target=other)
        late.start()
        late.join(0.5)
        assert got == []  # 等着
        db.commit()
    late.join(10)
    apart.dispose()
    chain.refresh()
    assert got == [409] and chain.is_on("shelf") and chain.is_on("club")


def test_confirming_comes_before_the_passkey_and_names_everyone(chained, host, monkeypatch):
    said = []
    monkeypatch.setattr(host, "step_up", lambda db, request, user, what: said.append(what))
    assert chained.post("/manager/shelf/off").status_code == 409 and said == []
    assert chained.post("/manager/shelf/off", json={"also": ["reader", "club"]}).status_code == 200 and said == ["停用插件 shelf、club、reader"]


def test_what_a_fixed_one_leans_on_cannot_go_off(host, shelf):
    """隔着一层也不行，确认了也不行。"""
    class Vital(Club):
        essential = True

    for plugins in ([Manager(fixed=("club",)), Club([]), Listed(), shelf], [Manager(), Vital([]), Listed(), shelf]):
        kit = LiveKit(host, plugins)
        kit.prepare()
        app = FastAPI()
        app.include_router(kit.router())
        c = TestClient(app, headers={"x-can": "manager:use"})
        assert _rows(c)["shelf"]["keeps"] == ["club"]
        for body in (None, {"also": ["club", "reader"]}):
            r = c.post("/manager/shelf/off", json=body)
            assert r.status_code == 422 and "书友会 依赖此插件，且为后台必需" in r.json()["detail"] and kit.is_on("shelf")


def test_installing_wakes_a_whole_chain(chain, chained, host):
    """一起停用过的，安装时要用到：被依赖的先打开，不会卡在先后上。"""
    chained.post("/manager/shelf/off", json={"also": ["club", "reader"]})
    mine = next(p for p in chain.plugins if p.name == "manager")
    mine._free = lambda: SimpleNamespace(ask=lambda **_: "n1")
    with host.session() as db:
        assert mine._ask(db, None, None, "plugin.install", "", "", ["club", "reader", "shelf"], name="x") == {"id": "n1"}
    assert all(chain.is_on(n) for n in ("shelf", "reader", "club"))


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


def test_only_https_sources_can_be_added(kit):
    app = FastAPI()
    app.include_router(kit.router())
    owner = TestClient(app, headers={"x-can": "manager:use manager:install"})
    assert owner.post("/manager/link", json={"url": ""}).status_code == owner.post("/manager/link", json={"url": "a" * 2001}).status_code == 422
    for url in ("http://a.example/a.eave", "file:///etc/passwd", ""):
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
