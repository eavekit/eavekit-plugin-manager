"""真的进程、真的重启：装、更新、卸掉，和各种坏法。"""

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from eavekit import VERSION

from eavekit_manager.installer import Installer
from eavekit_manager.runner import Runner
from eavekit_manager.store import read, write

HERE = Path(__file__).parent


class World:
    """安装的一方和守着服务的一方各在一个线程里，服务是真的子进程。"""

    def __init__(self, root: Path, source) -> None:
        self.root, self.source, self.last = root, source, None
        self.begin()

    def begin(self) -> None:
        self.installer = Installer("lab_site", self.root / "eave", [self.source], wait=25)
        self.runner = Runner("lab_site", self.root / "eave", "127.0.0.1", 0, wait=15)
        self.threads = [threading.Thread(target=x.forever) for x in (self.installer, self.runner)]
        for t in self.threads:
            t.start()
        self.web = httpx.Client(base_url=f"http://127.0.0.1:{self.runner.port}", cookies={"key": "owner", "verified": str(time.time())}, timeout=40)
        self.until(lambda: self.web.get("/api/manager/available").json()["at"])

    def end(self) -> None:
        for x in (self.installer, self.runner):
            x.done.set()
        for t in self.threads:
            t.join(30)

    def until(self, what, seconds=40):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if got := what():
                    return got
            except httpx.TransportError:  # 重启那一刻正用着的旧连接会断，和页面一样再问一次
                pass
            time.sleep(0.1)
        raise AssertionError("等太久了")

    def did(self, r) -> dict:
        assert r.status_code == 202, r.text
        slip = r.json()["id"]
        return self.until(lambda: (x := self.web.get("/api/manager").json()["last"]).get("id") == slip and x["state"] != "working" and x)

    def install(self, version: str, name: str = "notes", force: bool = False) -> dict:
        slip = self.web.post("/api/manager/plan", json={"name": name, "version": version, "source": "main", "force": force}).json()["id"]
        plan = self.until(lambda: (x := self.web.get("/api/manager/plan").json()).get("id") == slip and x)
        if plan["state"] == "refused":
            return plan
        return {**self.did(self.web.post("/api/manager/install", json={"plan": slip})), "items": [x["name"] for x in plan["items"]]}

    def remove(self, name: str = "notes", also=()) -> dict:
        return self.did(self.web.post(f"/api/manager/{name}/remove", json={"also": list(also)}))

    def plugins(self) -> dict:
        return {p["name"]: p for p in self.web.get("/api/manager").json()["plugins"]}

    def add(self, text: str) -> None:
        assert self.web.post("/api/notes", json={"text": text}).status_code == 200

    def notes(self) -> tuple[str, list[str]]:
        got = self.web.get("/api/notes").json()
        return got["version"], [r["text"] for r in got["rows"]]


@pytest.fixture
def world(tmp_path, shop, monkeypatch):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))
    paths = [str(HERE), str(HERE.parent / "examples"), str(HERE.parent)]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(paths))
    for name in ("lab_site", "example_site"):
        sys.modules.pop(name, None)
    shop.put("0.1.0", tags=("内容",))
    it = World(tmp_path, shop.source)
    yield it
    it.end()


DROP = 'Migration("drop_text", lambda c: c.execute(text("ALTER TABLE notes_items RENAME COLUMN text TO words")), when="start"),'


def test_install_update_remove_and_back(world, shop):
    assert world.web.get("/api/notes").status_code == 404
    got = world.install("0.1.0")
    assert got["state"] == "done" and got["saved"]
    here, there = world.plugins(), world.web.get("/api/manager/available").json()["plugins"][0]
    assert [here["notes"][k] for k in ("about", "tags")] == [there[k] for k in ("about", "tags")] == ["记几条短的", ["内容"]]
    assert here["manager"]["about"] and here["eavekit"]["about"]
    assert here["notes"]["icon"] == there["icon"] != ""
    world.add("第一条")
    assert world.notes() == ("0.1.0", ["第一条"])
    menu = world.web.get("/api/manager/menu").json()["plugins"]
    assert menu[1]["title"] == "便签" and menu[1]["web"].startswith("/manager/files/notes/0.1.0-") and menu[1]["web"].endswith("/page.js")
    page = world.web.get("/api" + menu[1]["web"])
    assert "便签 0.1.0" in page.text and "immutable" in page.headers["cache-control"] and page.headers["content-type"].startswith("text/javascript")
    assert world.web.get("/api" + menu[1]["web"].replace("page.js", "%2e%2e/plugin.json")).status_code == 404

    shop.put("0.2.0", column=', Column("pinned", Integer)')
    missed, stop = [], threading.Event()

    def knock():
        with httpx.Client(base_url=world.web.base_url, cookies={"key": "owner"}, timeout=40) as c:
            while not stop.is_set():
                try:
                    if (code := c.get("/api/notes").status_code) != 200:
                        missed.append(code)
                except httpx.HTTPError as e:
                    missed.append(repr(e))
                time.sleep(0.02)

    t = threading.Thread(target=knock)
    t.start()
    got = world.install("0.2.0")
    stop.set()
    t.join()
    assert got["state"] == "done" and world.notes() == ("0.2.0", ["第一条"])
    assert len([m for m in missed if isinstance(m, int)]) == 0, missed  # 重启那一刻正在传的连接可能断，但不会回错误
    assert world.install("0.1.0")["state"] == "done" and world.notes() == ("0.1.0", ["第一条"])  # 只加过列，能装回旧版
    assert world.remove()["state"] == "done" and world.web.get("/api/notes").status_code == 404
    assert world.install("0.2.0")["state"] == "done" and world.notes() == ("0.2.0", ["第一条"])  # 数据还在


def test_bad_versions_go_back(world, shop):
    world.install("0.1.0")
    world.add("要留着")
    shop.put("0.2.0", start='raise RuntimeError("起不来")')
    got = world.install("0.2.0")
    assert got["state"] == "failed" and got["back"] and not got["restored"] and world.notes() == ("0.1.0", ["要留着"])
    shop.put("0.2.1", steps='Migration("bad", lambda c: c.execute(text("SELECT * FROM nowhere"))),')
    got = world.install("0.2.1")
    assert got["state"] == "failed" and "数据库升级" in got["why"] and world.notes() == ("0.1.0", ["要留着"])
    shop.put("0.2.2", steps=DROP, start='raise RuntimeError("改完表起不来")')
    got = world.install("0.2.2")
    assert got["state"] == "failed" and got["restored"] and world.notes() == ("0.1.0", ["要留着"])
    shop.put("0.2.3", top='raise RuntimeError("一引用就出错")')
    got = world.install("0.2.3")
    assert got["state"] == "refused" and "引用时出错：RuntimeError" in got["why"] and world.notes() == ("0.1.0", ["要留着"])


def test_what_is_written_after_a_live_backup_survives(world, shop, monkeypatch):
    """服务开着时备份，备份以后、停下以前有人写了一条，接着换坏了：退回以后那条还在。"""
    world.install("0.1.0")
    world.add("备份以前")
    site = world.installer.site
    backup, extra = site.backup, 'Column("extra", String(20))'
    monkeypatch.setattr(site, "live_backup", True, raising=False)
    monkeypatch.setattr(site, "backup", lambda: (backup(), world.add("备份以后"))[0])
    shop.put("0.2.0", column=f", {extra}", start='raise RuntimeError("起不来")')
    got = world.install("0.2.0")
    assert got["state"] == "failed" and got["back"] and not got["restored"] and world.notes() == ("0.1.0", ["备份以前", "备份以后"])
    shop.put("0.2.1", column=f", {extra}")
    got = world.install("0.2.1")
    assert got["state"] == "done" and world.notes() == ("0.2.1", ["备份以前", "备份以后", "备份以后"])
    assert "stop" not in got["took"] and {"backup", "restart"} <= {*got["took"]}


def test_one_way_versions_cannot_go_back(world, shop):
    world.install("0.1.0")
    shop.put("0.2.0", steps='Migration("mark", lambda c: None, when="start"),')
    assert world.install("0.2.0")["state"] == "done"
    got = world.install("0.1.0")
    assert got["state"] == "refused" and "不能直接回退" in got["why"]
    rows = {p["version"]: p["problems"] for p in world.web.get("/api/manager/available").json()["plugins"]}
    assert rows["0.2.0"] == [] and rows["0.1.0"]


def test_forged_slips_do_nothing(world, shop, tmp_path):
    """后台被攻破时能写的只有条子。"""
    slips = tmp_path / "eave/ask"

    def slip(**what):
        (slips / "job.json").write_text(json.dumps({"id": secrets.token_hex(8), "at": int(time.time()), **what}))
        time.sleep(1)

    slip(do="install", name="../../x", version="0.1.0", source="main")
    slip(do="install", name="notes", version="0.1.0", source="https://evil.example")
    slip(do="install", name="notes", version="0.1.0/../..", source="main")
    slip(do="remove", name="manager")
    slip(do="shell", name="x")
    (slips / "job.json").unlink(missing_ok=True)
    (slips / "job.json").symlink_to("/etc/passwd")
    time.sleep(0.6)
    (slips / "job.json").unlink(missing_ok=True)
    (slips / "job.json").write_text("[" * 100000)
    time.sleep(0.6)
    (slips / "job.json").mkdir()
    (slips / "refresh.json").mkdir()
    time.sleep(0.6)
    assert not (slips / "job.json").exists() and not (slips / "refresh.json").exists()
    assert world.web.get("/api/manager").json()["last"]["state"] == "refused" and not list((tmp_path / "eave/plugins").iterdir())
    assert all(t.is_alive() for t in world.threads)


def test_half_done_change_is_cleaned_up_at_boot(world, shop, tmp_path):
    world.install("0.1.0")
    world.add("要留着")
    saved = world.installer.site.backup()
    world.end()
    import sqlite3
    with sqlite3.connect(tmp_path / "data/site.db") as db:  # 改到一半断电
        db.execute("ALTER TABLE notes_items RENAME COLUMN text TO words")
    now = world.installer.store.current
    half = {"id": "h", "do": "install", "name": "notes", "version": "0.2.0", "old": now, "new": now + 1, "step": "upgrade",
            "one_way": ["notes"], "saved": saved, "mark": "x", "must": ["notes"]}
    (tmp_path / "eave/changing.json").write_text(json.dumps(half))
    world.begin()
    assert world.notes() == ("0.1.0", ["要留着"])  # 收拾完才开门，一开门数据就是对的
    world.until(lambda: world.web.get("/api/manager").json()["last"].get("why") == "操作中断")


def test_crashed_service_comes_back(world):
    world.runner.child.kill()

    world.until(lambda: world.web.get("/api/manager").status_code == 200)



def test_a_group_and_a_bad_start(world, shop):
    """真的进程：带着依赖一起装，一个起不来就整组退回，门没开过。"""
    shop.put("0.1.0", name="mail")
    shop.put("0.2.0", depends=("eavekit/eavekit-plugin-mail",))
    got = world.install("0.2.0")
    assert got["state"] == "done" and got["items"] == ["mail", "notes"]
    world.add("要留着")
    now = world.plugins()
    assert now["mail"]["auto"] and now["mail"]["users"] == ["notes"] and now["notes"]["lone"] == ["mail"]
    assert world.web.post("/api/manager/mail/remove", json={}).status_code == 409
    shop.put("0.2.0", name="mail", start='raise RuntimeError("邮件起不来")')
    shop.put("0.3.0", depends=("eavekit/eavekit-plugin-mail >=0.2",), steps=DROP)
    got = world.install("0.3.0")
    assert got["state"] == "failed" and got["back"] and got["restored"] and world.notes() == ("0.2.0", ["要留着"])
    assert world.plugins()["mail"]["version"] == "0.1.0" and world.plugins()["mail"]["why"] == ""
    assert world.remove("notes", ["mail"])["state"] == "done" and list(world.plugins()) == ["eavekit", "manager"]


def test_forced_ones_run_and_say_so(world, shop):
    shop.put("0.2.0", protocol="0.9")
    assert "协议 0.9" in world.install("0.2.0")["why"]
    got = world.install("0.2.0", force=True)
    assert got["state"] == "done", got
    assert world.notes()[0] == "0.2.0" and world.plugins()["notes"]["forced"]


def test_a_service_that_cannot_start_leaves_a_word(world):
    """不能跳过的坏了又退不回去：来的人马上看到一句话，不会一直转圈。"""
    write(world.runner.root / "want.json", {"id": "bad", "run": 99999, "mark": "", "must": "no-such-plugin"})
    (world.runner.root / "generations/99999.json").write_text("{坏的")
    got = world.until(lambda: (r := world.web.get("/", timeout=30)).status_code == 503 and r)
    assert "暂时不可用" in got.text


def test_the_framework_is_updated_too(world, shop):
    """守着的和管安装的还用自带的那份，只有服务换成新的。坏了能退，不支持的先停着。"""
    ours = "eavekit>=0.1.12,<0.1.90"
    shop.put("0.1.1", requires=(ours,))
    shop.put("0.1.0", name="mail", requires=("eavekit>=0.1.12,<0.2",))
    assert world.install("0.1.1")["state"] == "done" and world.install("0.1.0", "mail")["state"] == "done"
    world.add("要留着")
    shop.put_framework("0.1.98", spoil="\nraise RuntimeError('新框架是坏的')\n")
    got = world.install("0.1.98", "eavekit")
    assert got["state"] == "refused" and "新框架是坏的" in got["why"] and world.notes() == ("0.1.1", ["要留着"])

    shop.put_framework("0.1.99")
    slip = world.web.post("/api/manager/plan", json={"name": "eavekit", "version": "0.1.99", "source": "main"}).json()["id"]
    plan = world.until(lambda: (x := world.web.get("/api/manager/plan").json()).get("id") == slip and x)
    assert [x["name"] for x in plan["items"]] == ["eavekit"] and [x["name"] for x in plan["stops"]] == ["notes"] and "<0.1.90" in plan["stops"][0]["why"]
    got = world.did(world.web.post("/api/manager/install", json={"plan": slip}))
    now = world.plugins()
    assert got["state"] == "done" and now["eavekit"]["version"] == "0.1.99" and now["eavekit"]["here"]
    assert "需要框架 >=0.1.12,<0.1.90，当前为 0.1.99" in now["notes"]["why"] and now["mail"]["why"] == ""
    assert world.web.get("/api/notes").status_code in (404, 503) and world.web.post("/api/manager/eavekit/remove", json={}).status_code == 422

    shop.put("0.1.2", requires=("eavekit>=0.1.95",))  # 出了支持的新版，更新它就回来了，数据还在
    assert world.install("0.1.2")["state"] == "done" and world.notes() == ("0.1.2", ["要留着"])


def test_back_to_the_built_in_framework(world, shop):
    """换回旧镜像之前跑的命令：去掉后台更新过的框架，插件和数据不动。"""
    def command():
        return subprocess.run([sys.executable, "-m", "eavekit_manager", "built-in", str(world.root / "eave")], capture_output=True, text=True)

    shop.put("0.1.0", tags=("内容",))
    shop.put_framework("0.1.98")
    assert world.install("0.1.0")["state"] == "done" and world.install("0.1.98", "eavekit")["state"] == "done"
    world.add("要留着")
    assert command().returncode != 0 and "正在运行" in command().stderr
    world.end()
    write(world.root / "eave/changing.json", {})
    assert command().returncode != 0
    (world.root / "eave/changing.json").unlink()
    assert "换回镜像里自带的了" in command().stdout and "不用换" in command().stdout
    now = read(world.root / "eave/generations" / f"{read(world.root / 'eave/current.json')}.json")
    assert list(now) == ["notes"] and read(world.root / "eave/want.json")["run"] == read(world.root / "eave/current.json")
    world.begin()
    assert world.notes() == ("0.1.0", ["要留着"]) and world.plugins()["eavekit"]["version"] == VERSION


def test_a_plugin_brings_the_framework_it_needs(world, shop):
    shop.put_framework("0.1.97")
    shop.put("0.2.0", requires=("eavekit>=0.1.97",))
    got = world.install("0.2.0")
    assert got["state"] == "done" and got["items"] == ["eavekit", "notes"] and world.plugins()["eavekit"]["version"] == "0.1.97"


def test_updates_do_not_quietly_break_others(world, shop):
    """真的进程：邮件更新以后便签启动出错，整组退回；强制装过的不挡别人；停用着的先打开。"""
    shop.put("0.1.0", name="mail")
    shop.put("0.2.0", depends=("eavekit/eavekit-plugin-mail",), start='assert self.kit.service("mail.version") != "0.2.0", "不认得新邮件"')
    assert world.install("0.2.0")["state"] == "done"
    shop.put("0.2.0", name="mail")
    got = world.install("0.2.0", "mail")
    assert got["state"] == "failed" and got["back"] and world.plugins()["mail"]["version"] == "0.1.0" and world.notes()[0] == "0.2.0"

    shop.put("0.3.0", depends=("eavekit/eavekit-plugin-mail >=0.9",))
    got = world.install("0.3.0", force=True)
    assert got["state"] == "done", got
    shop.put("0.1.0", name="clock")
    shop.put("0.1.1", name="mail")
    for name, version in (("clock", "0.1.0"), ("mail", "0.1.1")):
        got = world.install(version, name)
        assert got["state"] == "done", got

    assert world.web.post("/api/manager/notes/off").status_code == 200 and world.web.post("/api/manager/mail/off").status_code == 200
    shop.put("0.1.0", name="books", depends=("eavekit/eavekit-plugin-mail",))
    assert world.install("0.1.0", "books")["state"] == "done" and world.plugins()["mail"]["on"] and not world.plugins()["notes"]["on"]
    assert world.web.get("/_eavekit/health").status_code == 404


def test_built_in_ones_can_go_and_come_back(tmp_path, shop, monkeypatch):
    """内置的也能卸：不加载、接口没有了，重启和换新镜像都不自己回来，能从市场装回来，数据还在。选了删数据才删。"""
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(HERE), str(HERE.parent / "examples"), str(HERE.parent)]))
    monkeypatch.setenv("LAB_OWN", "diary,weekly,hints")
    for name in ("lab_site", "example_site"):
        sys.modules.pop(name, None)
    shop.put("0.1.0", depends=("eavekit/eavekit-plugin-diary >=0.1",))
    it = World(tmp_path, shop.source)
    try:
        web, count = it.web, lambda: it.web.get("/api/diary").json()["rows"]
        web.post("/api/diary")
        got = it.plugins()
        assert got["diary"]["needed"] == "" and got["diary"]["users"] == ["weekly"] and got["diary"]["helps"] == ["提示"] and got["manager"]["needed"]
        r = web.post("/api/manager/diary/remove", json={})
        assert r.status_code == 409 and "weekly" in r.json()["detail"] and web.post("/api/manager/manager/remove", json={}).status_code == 422
        assert it.remove("weekly")["state"] == "done" and it.remove("diary")["state"] == "done"
        now = web.get("/api/manager").json()
        assert {"diary", "weekly"}.isdisjoint(p["name"] for p in now["plugins"])
        assert {p["name"] for p in now["gone"]} == {"diary", "weekly"} and web.get("/api/diary").status_code == 404
        assert "依赖内置插件 日记" in it.install("0.1.0")["why"]
        it.end()
        it.begin()  # 换了镜像，两边都重新起
        assert "diary" not in it.plugins()
        assert it.did(it.web.post("/api/manager/weekly/bring"))["state"] == "done"  # 它必须要日记，一起回来
        assert {"diary", "weekly"} <= it.plugins().keys() and count() == 1
        assert it.install("0.1.0")["state"] == "done" and it.remove("notes")["state"] == "done" and it.remove("weekly")["state"] == "done"
        got = it.did(it.web.post("/api/manager/diary/remove", json={"purge": True}))
        assert got["state"] == "done" and got["purged"] and (tmp_path / "data/forgot-diary").exists()
        assert it.did(it.web.post("/api/manager/diary/bring"))["state"] == "done" and count() == 0
        assert it.web.post("/api/diary").status_code == 200 and count() == 1
        assert it.web.post("/api/manager/diary/bring").status_code == 404
    finally:
        it.end()
