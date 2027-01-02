"""安装的一方在各种时候断掉、碰到各种坏东西。守着的和另开的进程换成假的，一步一步来。"""

import http.client
import json
import secrets
import sys
import time
import zipfile
from types import SimpleNamespace

import pytest
from eavekit import PROTOCOL, VERSION, KitError, i18n
from make import Shop

from eavekit_manager import bundle, child
from eavekit_manager.bundle import Refused, Source, fetch, publish
from eavekit_manager.child import healthy
from eavekit_manager.installer import Installer, _last
from eavekit_manager.runner import Runner
from eavekit_manager.site import HEALTH
from eavekit_manager.store import Store, read, write
from eavekit_manager.text import words


class Fake(Installer):
    """want 记下请过什么；says 是守着的怎么答。"""

    def __init__(self, root, sources, **more):
        super().__init__("lab_site", root, sources, **more)
        self.asked, self.says, self.one_way, self.upgrade, self.did = [], {}, [], 0, []
        self.busy, self.away, self.must_stay, self.stuck = [], [], [], False
        self.fixed, self.replace, self.bad, self.bad_at, self.off = [], {}, [], ("check", "upgrade"), []
        self.site = SimpleNamespace(backup=lambda: self.did.append("backup") or "b1", restore=lambda b: self.did.append(f"restore {b}"))

    def _want(self, run, mark="", must=(), shut=False):
        self.asked.append(run)
        self.must = must
        return self.says.get(run, "stopped" if run is None else "up")

    def _child(self, what, number):
        self.did.append(f"{what} {number}")
        mine = [self.store.about(n, x) for n, x in self.store.generation(number).items()]
        bad = {n: f"{n} 坏了" for n in self.bad if any(p["name"] == n for p in [*mine, *self.fixed])}
        out = {"pending": number != self.store.current, "one_way": self.one_way, "framework": VERSION, "protocol": PROTOCOL, "replace": self.replace}
        out |= {"gone": self.away, "fixed": self.must_stay}
        out |= {"off": self.off, "plugins": [*self.fixed, *mine], "broken": bad if what in self.bad_at else {}, "busy": what == "upgrade" and bool(self.busy and self.busy.pop())}
        code = self.upgrade if what == "upgrade" else int(self.stuck and what.startswith("purge"))
        return SimpleNamespace(returncode=code, stdout=json.dumps(out), stderr="坏了")

    def look(self, name="notes", version="0.1.0", source="main", force=False, more=()):
        """后台先要一张单子。"""
        one = {"name": name, "version": version, "source": source, "force": force, "more": [*more]}
        write(self.store.wish, {"id": secrets.token_hex(8), "at": int(time.time()), "do": "install", **one})
        self.step()
        return self.store.planned()

    def slip(self, **what):
        """看过单子，确认，照它做。没有能用的单子就随便填一个指纹。"""
        ask = {"do": "install", "name": "notes", "version": "0.1.0", "source": "main", "force": False, **what}
        if ask["do"] == "install" and "digest" not in what and not self.half_file.exists():
            got = self.look(**{k: ask[k] for k in ("name", "version", "source", "force")}, more=ask.get("more", ()))
            if got.get("state") == "refused" and "at" not in what:
                return got
            ask["digest"] = got.get("digest", "")
            self.did.clear()
        write(self.store.job, {"id": secrets.token_hex(8), "at": int(time.time()), **ask})
        self.step()
        return self.store.told()

    def boot(self):
        """死了，换一个新的来。"""
        self._lock.close()
        fresh = Fake(self.root, list(self.sources.values()))
        fresh.says, fresh.fixed = self.says, self.fixed
        fresh.begin()
        return fresh


@pytest.fixture(autouse=True)
def _paths(monkeypatch, tmp_path):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))


@pytest.fixture
def it(tmp_path, shop):
    shop.put("0.1.0")
    return Fake(tmp_path / "eave", [shop.source])


def test_the_plain_way(it):
    assert it.slip()["state"] == "done" and it.asked == [None, 1] and it.did == ["check 1", "backup", "upgrade 1"] and it.store.current == 1
    assert it.store.about("notes", it.store.generation()["notes"])["version"] == "0.1.0" and not it.half_file.exists()


def test_each_generation_is_tried_once(it, shop):
    """试一次要好几秒：同一代只试一次。后台没说哪些停用着的，才为它再看。"""
    it._look()
    it.did.clear()
    write(it.store.wish, {"id": "a" * 16, "at": int(time.time()), "do": "install", "name": "notes", "version": "0.1.0", "source": "main", "off": []})
    it.step()
    assert it.did == [] and it.store.planned()["state"] == "ready"
    it.look()
    assert it.did == ["check 0"]


def test_what_was_already_broken_is_looked_at_again(it):
    """记着的说都好好的，其实后来坏了：再看一次，不怪到新装的头上。"""
    it.fixed = [{"name": "old", "version": "0.1.0", "title": "旧的", "project": "", "essential": False, "depends": [], "suggests": [], "provides": [], "requires": []}]
    it._look()
    it.bad = ["old"]
    digest = it.look()["digest"]
    it._tried = (0, {**it._tried[1], "broken": {}})
    assert it.slip(digest=digest)["state"] == "done"


def test_additive_ones_are_done_before_the_short_stop(it, shop):
    """站点说服务开着也能备份：先备份、升级，再换。一直没停过的，出了事也不用重启它。"""
    it.site.live_backup = True
    got = it.slip()
    assert got["state"] == "done" and it.asked == [1] and it.did == ["check 1", "backup", "upgrade 1"]
    assert got["took"].keys() == {"check", "backup", "upgrade", "restart"} and read(it.root / "took.json") == got["took"]
    shop.put("0.2.0")
    it.asked, it.upgrade = [], 1
    write(it.root / "want.json", {"id": "w", "run": 1})
    write(it.store.slips / "runner.json", {"id": "w", "state": "up"})
    got = it.slip(version="0.2.0")
    assert got["state"] == "failed" and got["back"] and it.asked == [] and it.store.current == 1 and not it.half_file.exists()
    it.upgrade, it.one_way = 0, ["notes"]  # 旧版受不了的，照旧先停
    assert it.slip(version="0.2.0")["state"] == "done" and it.asked == [None, 3] and it.did[:3] == ["check 3", "backup", "upgrade 3"]


def test_a_failed_live_one_never_puts_the_backup_back(it, shop):
    """开着备份的：备份以后别人写的评论不能丢。退回只换代码，不恢复数据库。"""
    it.site.live_backup, it.says = True, {1: "failed"}
    got = it.slip()
    assert got["state"] == "failed" and got["back"] and not got["restored"] and it.asked == [1, 0]
    assert it.did == ["check 1", "backup", "upgrade 1"]


def test_a_table_in_use_is_upgraded_after_stopping(it):
    """等不到锁，就先停下再升级，不让后台一直排队。"""
    it.site.live_backup, it.busy = True, [True]
    assert it.slip()["state"] == "done" and it.asked == [None, 1] and it.did == ["check 1", "backup", "upgrade 1", "upgrade 1"]


def test_died_before_the_stop(it):
    it.slip()
    write(it.half_file, {"id": "a", "do": "install", "name": "notes", "version": "0.2.0", "old": 1, "new": 2, "one_way": [],
                         "step": "before", "saved": None, "mark": "m", "must": ["notes"]})
    fresh = it.boot()
    assert None not in fresh.asked and fresh.store.current == 1 and fresh.store.told()["back"] and not fresh.half_file.exists()


def test_steps_are_told_while_working(it, monkeypatch):
    told, tell = [], it.store.tell
    monkeypatch.setattr(it.store, "tell", lambda **what: told.append(what) or tell(**what))
    it.slip()
    assert [x.get("step") for x in told] == [None, "check", "stop", "backup", "upgrade", "restart", None] and told[-1]["state"] == "done"


# ---------------------------------------------------------------- 断在各处


def test_died_after_the_new_one_opened_keeps_new_data(it, shop, monkeypatch):
    it.slip()
    shop.put("0.2.0")
    it.one_way = ["notes"]
    monkeypatch.setattr(it, "_finish", lambda *a, **k: (_ for _ in ()).throw(SystemExit))
    with pytest.raises(SystemExit):
        it.slip(version="0.2.0")
    assert it.store.current == 1 and read(it.half_file)["step"] == "start"
    fresh = it.boot()
    assert fresh.store.current == 2 and not any(d.startswith("restore") for d in fresh.did) and fresh.store.told()["state"] == "done"
    assert read(it.root / "one_way.json") == {"notes": "0.2.0"}


@pytest.mark.parametrize("step, restored", [("stop", False), ("upgrade", True), ("start", True)])
def test_died_before_it_opened_goes_back(it, step, restored):
    it.slip()
    it.says = {2: "failed"}
    write(it.half_file, {"id": "a", "do": "install", "name": "notes", "version": "0.2.0", "old": 1, "new": 2, "one_way": ["notes"],
                         "step": step, "saved": "b1", "mark": "m", "must": ["notes"]})
    fresh = it.boot()
    assert ("restore b1" in fresh.did) == restored and fresh.store.current == 1 and fresh.asked[-1] == 1 and not fresh.half_file.exists()
    got = fresh.store.told()
    assert got["state"] == "failed" and got["back"] and got["restored"] == restored
    if restored:
        assert fresh.asked.index(None) < len(fresh.asked) - 1  # 先停下，再恢复，再开旧的


def test_never_restores_under_a_running_service(it):
    it.slip()
    it.says = {None: "", 2: "failed"}
    half = {"id": "a", "do": "install", "name": "notes", "version": "0.2.0", "old": 1, "new": 2, "one_way": ["notes"],
                         "step": "start", "saved": "b1", "mark": "m", "must": ["notes"]}
    write(it.half_file, half)
    fresh = it.boot()
    assert fresh.half_file.exists() and not any(d.startswith("restore") for d in fresh.did) and not fresh.store.told()["back"]
    assert fresh.slip(version="0.1.0")["version"] == "0.2.0"  # 没收拾完，不接新的
    fresh.says = {2: "failed"}
    fresh.recover()
    assert "restore b1" in fresh.did and not fresh.half_file.exists() and fresh.store.told()["back"]


def test_opened_once_is_never_covered_by_the_old_backup(it):
    """整机重启时新的恰好起不来，可它上次开过门，用户写过数据。"""
    it.slip()
    it.says = {2: "failed"}
    write(it.half_file, {"id": "a", "do": "install", "name": "notes", "version": "0.2.0", "old": 1, "new": 2, "one_way": ["notes"],
                         "step": "start", "saved": "b1", "mark": "m", "must": ["notes"]})
    it.store.open("m")
    fresh = it.boot()
    assert fresh.half_file.exists() and not any(d.startswith("restore") for d in fresh.did) and 1 not in fresh.asked
    assert "曾启动过" in fresh.store.told()["why"] and not fresh.store.told()["back"]
    fresh.says = {}
    fresh.recover()  # 修好了，往前走完
    assert fresh.store.current == 2 and fresh.store.told()["state"] == "done"


def test_the_door_is_noted_before_the_first_real_request(it):
    import asyncio

    seen = []

    async def app(scope, receive, send):
        seen.append((scope["type"], it.store.opened("m2")))

    wrapped = healthy(app, 2, it.store, "m2", probe="p")

    async def nothing(*_):
        pass

    for scope in ({"type": "lifespan"}, {"type": "http", "path": HEALTH, "headers": [(b"x-eavekit-probe", b"p")]}, {"type": "http", "path": HEALTH, "headers": []}):
        asyncio.run(wrapped(scope, nothing, nothing))
    assert seen == [("lifespan", False), ("http", True)]


def test_failed_restore_is_kept_for_later(it):
    it.slip()
    it.says = {2: "failed"}
    write(it.half_file, {"id": "a", "do": "install", "name": "notes", "version": "0.2.0", "old": 1, "new": 2, "one_way": ["notes"],
                         "step": "upgrade", "saved": "b1", "mark": "m", "must": ["notes"]})

    def broken(_):
        raise OSError("盘满了")

    it.site.restore = broken
    it.recover()
    assert it.half_file.exists() and not it.store.told()["back"] and it.asked[-1] is None  # 服务停着，不拿改了一半的库开门


def test_died_while_downloading_is_told(it):
    slip = {"id": "0" * 16, "do": "install", "name": "notes", "version": "0.1.0"}
    it.store.tell(**slip, state="working")
    write(it.store.job, {**slip, "at": int(time.time()), "source": "main"})
    fresh = it.boot()
    got = fresh.store.told()
    assert got["state"] == "failed" and "未做任何更改" in got["why"] and not fresh.store.job.exists()


def test_site_upgrade_is_backed_up_too(it, monkeypatch):
    monkeypatch.setattr(it, "_check", lambda n: {"pending": True, "one_way": [], "broken": {}, "plugins": [], "framework": VERSION, "protocol": PROTOCOL})
    it.begin()
    assert it.did == ["backup", "upgrade 0"] and it.asked == [None, 0] and it.store.told() == {}


def test_runner_waits_for_the_cleanup(it, tmp_path):
    write(it.root / "want.json", {"id": "old", "run": 1})
    write(it.half_file, {})
    runner = Runner("lab_site", it.root, "127.0.0.1", 0)
    opened = []
    runner.start = lambda n, mark="", must="": opened.append(n) or True
    runner.step()
    assert opened == []
    write(it.root / "want.json", {"id": "new", "run": 1})
    runner.step()
    assert opened == [1] and read(it.store.slips / "runner.json") == {"id": "new", "state": "up", "broken": []}
    runner.sock.close()


def test_only_one_installer_per_folder(it, shop):
    with pytest.raises(SystemExit, match="已经有"):
        Installer("lab_site", it.root, [shop.source])


# ---------------------------------------------------------------- 坏东西


def test_odd_slips_never_stop_it(it):
    one = {"name": "mail", "version": "0.1.0", "source": "main"}
    for bad in ({"id": "\ud800"}, {"id": 1}, {"id": "../../x"}):
        write_raw(it, {"id": "0" * 16, "at": int(time.time()), "do": "install", "name": "notes", "version": "0.1.0", "source": "main", **bad})
        assert it.store.told() == {} and not it.store.job.exists()
    for bad in ({"name": "\ud800"}, {"version": "\ud800"}, {"version": 1}, {"source": ["main"]}, {"do": "shell"}, {"source": "other"},
                {"more": "x"}, {"more": ["x"]}, {"more": [{"name": "mail", "version": "0.1.0", "source": "other"}]}, {"more": [one] * 20}, {"more": [one], "force": True}):
        got = write_raw(it, {"id": secrets.token_hex(8), "at": int(time.time()), "do": "install", "name": "notes", "version": "0.1.0", "source": "main", **bad})
        assert got["why"] == "请求格式错误"
    it.store.job.mkdir()
    it.step()
    assert not it.store.job.exists() and it.did == []


def write_raw(it, what):
    it.store.job.write_text(json.dumps(what))
    it.step()
    return it.store.told()


def test_old_confirmations_expire(it):
    assert "已过期" in it.slip(at=int(time.time()) - 3600)["why"] and "已过期" in it.slip(at=int(time.time()) + 3600)["why"] and it.did == []
    slip = {"id": secrets.token_hex(8), "do": "install", "name": "notes", "version": "0.1.0", "source": "main"}
    assert write_raw(it, slip)["state"] == "refused"
    store = Store(it.root)
    write(store.job, {**slip, "at": int(time.time()) - 3600})
    assert store.ask(do="remove", name="notes")  # 作废的不挡后来的


def test_broken_downloads_are_reasons_not_crashes(it, monkeypatch):
    class Half:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, _):
            raise http.client.IncompleteRead(b"x")

    monkeypatch.setattr(bundle.urllib.request, "urlopen", lambda *a, **k: Half())
    with pytest.raises(OSError):
        fetch("https://example.com")
    assert "无法连接来源" in it.look()["why"]
    it.refresh()
    assert read(it.root / "available.json")["bad"] == ["无法连接来源 main"]


def test_anything_unexpected_is_told(it, monkeypatch):
    monkeypatch.setattr(it, "_next", lambda ask: 1 / 0)
    got = it.slip()
    assert got["state"] == "failed" and "ZeroDivisionError" in got["why"] and got["back"]


def test_bad_requirements_are_caught_when_publishing(shop, tmp_path):
    name = shop.put("0.1.0")
    file = shop.folder / name
    with zipfile.ZipFile(file) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["plugin.json"] = json.dumps({**json.loads(parts["plugin.json"]), "requires": ["fastapi >>> 1"], "version": "0.2.0"}).encode()
    with zipfile.ZipFile(shop.folder / "notes-0.2.0.eave", "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    with pytest.raises(Refused, match="依赖格式错误"):
        publish(shop.folder, shop.key)


def test_same_version_from_another_source_is_other_code(it, tmp_path):
    it.slip()
    first = it.store.home("notes", it.store.generation()["notes"])
    (tmp_path / "b").mkdir()
    other = Shop(tmp_path / "b")
    other.put("0.1.0", notes="另一家的")
    source = other.source
    it.sources["b"] = Source("b", source.url, source.key)
    assert "如需更换来源请先卸载" in it.slip(source="b")["why"]
    it.slip(do="remove")
    assert it.slip(source="b")["state"] == "done"
    second = it.store.home("notes", it.store.generation()["notes"])
    assert first != second and read(second / "plugin.json")["notes"] == "另一家的"


def test_half_unpacked_is_done_again(it, shop):
    it.slip()
    which = it.store.generation()["notes"]
    code = it.store.home("notes", which) / "py/eavekit_notes/__init__.py"
    whole = code.read_bytes()
    code.write_bytes(whole[:50])
    it.slip(do="remove")
    it.slip()
    assert code.read_bytes() == whole


# ---------------------------------------------------------------- 一组一起装


@pytest.fixture
def pair(it, shop):
    """便签 0.2.0 要用邮件。"""
    shop.put("0.1.0", name="mail")
    shop.put("0.2.0", depends=("eavekit/eavekit-plugin-mail >=0.1",), suggests=("eavekit/eavekit-plugin-clock",))
    return it


def test_a_group_goes_in_together(pair):
    plan = pair.look(version="0.2.0")
    assert [(x["name"], x["version"], x["from"], x["why"]) for x in plan["items"]] == [("mail", "0.1.0", "", "便签 的依赖"), ("notes", "0.2.0", "", "所选插件")]
    assert plan["suggests"] == ["eavekit/eavekit-plugin-clock"] and plan["versions"] == []
    assert pair.slip(version="0.2.0")["state"] == "done" and pair.did.count("backup") == 1 and pair.asked == [None, 1] and pair.must == ["mail", "notes"]
    now = pair.store.generation()
    assert now["mail"]["auto"] and not now["notes"]["auto"]
    assert "一并卸载" in pair.slip(do="remove", name="mail", also=["notes"])["why"]
    assert pair.slip(do="remove", also=["mail"])["state"] == "done" and pair.store.generation() == {}


def test_several_chosen_go_in_once(pair, shop):
    shop.put("0.1.0", name="clock")
    more = [{"name": n, "version": "0.1.0", "source": "main"} for n in ("clock", "mail")]
    plan = pair.look(version="0.2.0", more=more)
    assert [(x["name"], x["why"]) for x in plan["items"]] == [("mail", "所选插件"), ("notes", "所选插件"), ("clock", "所选插件")] and plan["more"] == more
    assert pair.slip(version="0.2.0", more=more)["state"] == "done" and pair.did.count("backup") == 1 and pair.asked == [None, 1]
    assert not any(x["auto"] for x in pair.store.generation().values())  # 都是自己点的，不算顺带


def test_several_chosen_are_all_or_nothing(pair, shop):
    shop.put("0.3.0", name="clock", protocol="0.9")
    mail, clock = ({"name": n, "version": v, "source": "main"} for n, v in (("mail", "0.1.0"), ("clock", "0.3.0")))
    assert "协议 0.9" in pair.look(more=[mail, clock])["why"]
    assert "只能选择一个" in pair.look(more=[{"name": "notes", "version": "0.2.0", "source": "main"}])["why"]
    assert "没有 nope" in pair.look(more=[{**mail, "name": "nope"}])["why"]
    pair.bad = ["mail"]
    got = pair.slip(more=[mail])
    assert got["state"] == "refused" and "mail 坏了" in got["why"] and pair.store.current == 0
    pair.bad_at = ("upgrade",)
    got = pair.slip(more=[mail])
    assert (got["state"], got["name"], got["more"]) == ("failed", "notes", ["mail"]) and pair.store.current == 0


def test_the_framework_goes_alone(it, shop):
    from eavekit_manager.boot import built_in
    a, b, c = built_in("eavekit").split(".")
    shop.put_framework(new := f"{a}.{b}.{int(c) + 1}")
    assert "单独更新" in it.look(more=[{"name": "eavekit", "version": new, "source": "main"}])["why"]


def test_a_chosen_one_is_not_swept_up(pair):
    pair.slip(version="0.2.0")
    pair.slip(name="mail")  # 自己又点了一次，就不算顺带的了
    assert not pair.store.generation()["mail"]["auto"]
    assert "正在被使用" in pair.slip(do="remove", also=["mail"])["why"]


def test_the_plan_must_still_be_the_same(pair, shop):
    seen = pair.look(version="0.2.0")["digest"]
    shop.put("0.1.1", name="mail")  # 看完单子以后，来源有了更新的邮件
    got = pair.slip(version="0.2.0", digest=seen)
    assert got["state"] == "refused" and "不一致" in got["why"] and pair.store.current == 0


@pytest.mark.parametrize("where, state", [("check", "refused"), ("upgrade", "failed")])
def test_one_bad_member_takes_the_whole_group_back(pair, where, state):
    pair.bad, pair.bad_at = ["mail"], (where,)
    got = pair.slip(version="0.2.0")
    assert got["state"] == state and "mail 坏了" in got["why"] and pair.store.current == 0


def test_those_already_broken_do_not_block_others(pair):
    pair.fixed = [{"name": "old", "version": "0.1.0", "title": "旧的", "project": "", "essential": False, "depends": [], "suggests": [], "provides": [], "requires": []}]
    pair.bad = ["old"]
    assert pair.slip()["state"] == "done"


def test_force_is_only_for_versions_and_is_written_down(it, shop):
    shop.put("0.3.0", protocol="0.9", requires=("eavekit>=9",))
    assert "协议 0.9" in it.look(version="0.3.0")["why"]
    plan = it.look(version="0.3.0", force=True)
    assert len(plan["versions"]) == 2 and it.slip(version="0.3.0", force=True)["state"] == "done"
    assert it.store.generation()["notes"]["force"] == f"0.3.0@{VERSION}"
    shop.put("0.4.0", requires=("nothing-here",))
    assert "未安装" in it.look(version="0.4.0", force=True)["why"]
    assert "force" not in it.store.generation() and it.look(force=True)["versions"] == []  # 本来就对得上的，不算强制


def test_what_the_site_has_is_left_alone(it):
    it.fixed = [{"name": "notes", "version": "0.0.1", "title": "便签", "project": "", "essential": False, "depends": [], "suggests": [], "provides": [], "requires": []}]
    assert "是内置插件" in it.look()["why"]


def test_becoming_essential_is_pointed_out(it, shop):
    it.slip()
    shop.put("0.2.0", essential=True)
    [x] = it.look(version="0.2.0")["items"]
    assert x["essential"] and x["now_essential"] and x["from"] == "0.1.0"


def test_the_door_stays_shut_when_a_new_one_did_not_start(it):
    import asyncio

    sent = []

    async def app(scope, receive, send):
        await send({"type": "lifespan.startup.complete"})

    async def send(message):
        sent.append(message["type"])

    note = SimpleNamespace(title="便签", about="")
    for broken in ({}, {"notes": SimpleNamespace(why=words("坏了", {"en": "It broke"}), plugin=note)}, {"other": SimpleNamespace(why="x", plugin=note)}):
        asyncio.run(healthy(app, 2, it.store, "m", ("notes",), SimpleNamespace(broken=broken))({"type": "lifespan"}, None, send))
    assert sent == ["lifespan.startup.complete", "lifespan.startup.failed", "lifespan.startup.complete"] and not it.store.opened("m")
    why = it.store.failed("m")
    assert why == "便签：坏了" and i18n.local(why, "en") == "便签: It broke"
    write(it.store.slips / "failed.json", {"mark": "m", "why": "旧版写的"})
    assert it.store.failed("m") == "旧版写的" == i18n.local(it.store.failed("m"), "en")
    write(it.store.slips / "failed.json", {"mark": "m", "why": "乱写的", "other": {"en": ["x"] * 2000}})
    assert len(i18n.local(it.store.failed("m"), "en")) == 1000


def test_reason_from_the_other_process(capsys, monkeypatch):
    """另开的进程报的错，写一行有各种语言的；旧版没有这一行，照样看错误输出。"""
    def bad(what):
        raise KitError(words("缺能力", {"en": "Missing"}))

    monkeypatch.setattr(child, "run", bad)
    monkeypatch.setattr(sys, "argv", ["child", "check"])
    with pytest.raises(KitError):
        child.main()
    why = _last(SimpleNamespace(stdout=capsys.readouterr().out, stderr="eavekit.errors.KitError: 缺能力"))
    assert why == "缺能力" and i18n.local(why, "en") == "Missing"
    for out in ("", "随便一行", "[]", '{"broken": {}}'):
        assert _last(SimpleNamespace(stdout=out, stderr="一\n二")) == "二"


def test_the_page_says_who_did_not_start(pair):
    pair.says = {1: "failed"}
    want = pair._want

    def says(run, mark="", must=(), shut=False):
        if run == 1:
            pair.store.fail(mark, "便签：连不上")
        return want(run, mark, must, shut)

    pair._want = says
    assert "便签：连不上" in pair.slip()["why"] and pair.store.failed("别的") == ""


def test_not_too_often(it):
    it.an_hour = 2
    assert it.slip()["state"] == "done" and it.slip(do="remove")["state"] == "done"
    got = it.slip()
    assert got["state"] == "refused" and "已操作 2 次" in got["why"] and "分钟后重试" in got["why"]
    write(it.root / "times.json", [time.time() - 4000, time.time() - 3700])
    assert it.slip()["state"] == "done"


def test_what_was_refused_does_not_count(it, shop):
    it.an_hour = 1
    it.bad = ["notes"]
    got = it.slip()
    assert got["state"] == "refused" and "便签：notes 坏了" in got["why"]
    (it.root / "times.json").write_text("坏了")
    it.bad = []
    assert it.slip()["state"] == "done" and "已操作 1 次" in it.slip(do="remove")["why"]


def test_a_spoiled_framework_gives_way_to_the_built_in_one(it, monkeypatch):
    now = {"eavekit": {"version": "0.1.99", "source": "main", "sha256": "a" * 64}}
    monkeypatch.setattr("eavekit_manager.installer.usable", lambda *_: True)
    it.store.use(it.store.add(now))
    child = it._child
    it._child = lambda what, number: SimpleNamespace(returncode=1, stdout="", stderr="文件坏了") if "eavekit" in it.store.generation(number) else child(what, number)
    it.begin()
    assert it.store.generation() == {} and it.asked[-1] == it.store.current
    it.store.use(it.store.add(now))
    mine = it.store.current
    it._child = lambda what, number: SimpleNamespace(returncode=1, stdout="", stderr="别的坏了")
    it.begin()
    assert it.store.current == mine  # 换了也不行，就不是它的事，照原样


def test_the_site_may_run_the_risky_part_elsewhere(it, monkeypatch):
    ran = []
    it.site.run_child = lambda what, number: ran.append((what, number)) or Fake._child(it, what, number)
    assert Installer._child(it, "check", 0).returncode == 0 and ran == [("check", 0)]


def test_a_newer_image_wins_over_what_was_updated_here(it):
    now = {"eavekit": {"version": VERSION, "source": "main", "sha256": "a" * 64}, "manager": {"version": "0.2.9", "source": "main", "sha256": "b" * 64}}
    it.store.use(it.store.add(now))
    it.begin()
    assert it.store.generation() == {} and it.store.current == 2


def test_breaking_someone_who_was_fine_goes_back(pair, shop):
    """更新邮件，用它的便签起不来：不能还说装好了。"""
    pair.slip(version="0.2.0")
    shop.put("0.1.1", name="mail")
    pair.says = {2: "failed"}
    got = pair.slip(name="mail", version="0.1.1")
    assert got["state"] == "failed" and got["back"] and pair.store.current == 1
    pair.says = {}
    pair.slip(name="mail", version="0.1.1")
    assert pair.must == ["mail", "notes"] and read(pair.root / "want.json", {}).get("must", "") == ""


def test_those_the_service_said_were_down_are_not_waited_for(pair, shop):
    pair.slip(version="0.2.0")
    write(pair.store.slips / "runner.json", {"id": "x", "state": "up", "broken": ["notes"]})
    shop.put("0.1.1", name="mail")
    assert pair.slip(name="mail", version="0.1.1")["state"] == "done" and pair.must == ["mail"]


def test_a_sleeping_dependency_is_pointed_out(pair):
    pair.slip(name="mail")
    pair.off = ["mail"]
    assert pair.look(version="0.2.0")["opens"] == [{"name": "mail", "title": "邮件"}]


@pytest.mark.parametrize("drawn", ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><script/></svg>', 7])
def test_icons_are_cleaned_again_when_read(it, shop, monkeypatch, drawn):
    """清单是别人写的，写给后台之前再过滤一遍，不对的当没有。"""
    monkeypatch.setattr(bundle, "picture", lambda _: drawn)
    shop.publish()
    it.refresh()
    assert [p["icon"] for p in read(it.root / "available.json")["plugins"]] == [""]


# ---------------------------------------------------------------- 内置的插件


def own(name, **more):
    return {"name": name, "version": "0.1.0", "title": name, "project": f"eavekit/eavekit-plugin-{name}", "essential": False, "depends": [], "suggests": [],
            "needs": [], "provides": [], "requires": [], **more}


def test_built_in_ones_stay_gone(it, shop):
    it.fixed = [own("diary"), own("login")]
    it.must_stay = ["login"]
    assert "不能卸载" in it.slip(do="remove", name="login")["why"] and "未安装" in it.slip(do="remove", name="nope")["why"]
    assert it.slip(do="remove", name="diary")["state"] == "done" and it.store.gone() == ["diary"]
    it.fixed, it.away = [own("login")], [own("diary")]
    it._tried = (-1, {})
    assert it.slip()["state"] == "done" and it.store.gone() == ["diary"]  # 装别的，卸掉的不回来
    assert it.store.built_in(["notes"]) == ["notes"] and it.store.gone() == ["diary"]
    assert it.slip(do="bring", name="diary")["state"] == "done" and it.store.gone() == []
    assert "无需重新安装" in it.slip(do="bring", name="login")["why"]


def test_data_goes_only_after_it_stopped(it):
    """先换上没有它的那一代，再删数据；删到一半断了，开机再删一遍；删不掉如实说。"""
    it.slip()
    got = it.slip(do="remove", purge=True)
    assert got["purged"] and it.did.index("purge:notes 1") > it.did.index("backup") and it.asked[-1] == 2
    it.slip()
    write(it.half_file, {"id": "a", "do": "remove", "name": "notes", "version": "", "old": 3, "new": 4, "one_way": [],
                         "step": "start", "saved": "b1", "mark": "m", "must": [], "purge": ["notes"]})
    it.store.add({})
    fresh = it.boot()
    assert "purge:notes 3" in fresh.did and fresh.store.told()["purged"]
    fresh.slip()
    fresh.stuck = True
    got = fresh.slip(do="remove", purge=True)
    assert got["state"] == "done" and not got["purged"] and got["left"] == "坏了"
    assert "purge:notes 5" in fresh.did
