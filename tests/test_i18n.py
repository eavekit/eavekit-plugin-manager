"""中英文：同一份结果，谁看就用谁的语言。安装的一方写的文件，旧版和新版互相读得懂。"""

import json
from pathlib import Path

import pytest
from eavekit import Broken, Plugin, i18n
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_installer import Fake, _paths  # noqa: F401
from test_official import told

from eavekit_manager import LiveKit, Manager
from eavekit_manager.store import read, write
from eavekit_manager.text import T, both, named, pack, reason, unpack, words

CAN = {"x-can": "manager:use manager:install"}
ROOT = Path(__file__).parent.parent


@pytest.fixture
def it(tmp_path, shop):
    shop.put("0.1.0")
    told(shop, i18n={"en": {"title": "Notes", "about": "Keep short notes"}})
    return Fake(tmp_path / "eave", [shop.source])


@pytest.fixture
def ask(host, it):
    """用一种语言去问。"""
    host.languages = ("zh-CN", "en")
    kit = LiveKit(host, [Manager(it.root)])
    kit.prepare()
    app = FastAPI()
    app.include_router(kit.router())
    client = TestClient(app, headers=CAN)
    return lambda lang, path="", how="GET", **more: client.request(how, f"/manager{path}", headers={"accept-language": lang}, **more)


def test_why_it_did_not_start(ask, host):
    """没启动的原因按看的人的语言显示。"""
    class Bad(Plugin):
        name, title, protocol = "bad", "坏的", "0.1"

    kit = LiveKit(host, [Manager()], tolerate=True)
    kit.broken["bad"] = Broken(Bad(), words("请先填写密钥", {"en": "Enter the key first"}))
    app = FastAPI()
    app.include_router(kit.router())
    for lang, why in (("zh-CN", "请先填写密钥"), ("en", "Enter the key first")):
        got = TestClient(app, headers=CAN).get("/manager", headers={"accept-language": lang}).json()["plugins"]
        assert next(p for p in got if p["name"] == "bad")["why"] == why


def test_written_with_both_and_read_back():
    title = words("便签", {"en": "Notes", "zh-CN": "别的"})
    what = {"a": [1, {"why": both([T("about", title=title, why=T("fits.python", want=">=3.14", have="3.12")), T("fail.cut")])}], "b": "照旧", "c": title}
    file = json.loads(json.dumps(pack(what)))
    assert file["a"][1]["why"] == "便签：需要 Python >=3.14，当前为 3.12；操作中断" and file["c"] == "便签"
    got = unpack(file)
    assert "said" not in got and i18n.local(got) == got
    en = i18n.local(got, "en")
    assert en == {"a": [1, {"why": "Notes: Requires Python >=3.14, but this site has 3.12; The operation was interrupted"}], "b": "照旧", "c": "Notes"}
    assert pack(got) == pack(what)  # 读出来再写回去，还是两种语言


@pytest.mark.parametrize("said", [[], [[["x"], {"en": "a"}]], [[["why", "deep"], {"en": "a"}]], [[[], {"en": "a"}]], [[["why"], "a"]], [1], [[["list", 9], {"en": "a"}]]])
def test_odd_files_still_show_chinese(said):
    assert i18n.local(unpack({"why": "原因", "list": [], "said": said}), "en") == {"why": "原因", "list": []}


def test_names_without_english_stay_as_they_are():
    assert type(named({"title": "便签"})) is str and named({"title": "便签", "i18n": {"en": {"title": "x" * 41}}}) == "便签"
    assert str(named({"title": "便签"}, other={"en": {"title": "Notes"}})) == "便签"
    assert i18n.local(named({"title": "便签"}, other={"en": {"title": "Notes"}}), "en") == "Notes"


def test_the_reason_of_an_error_keeps_both():
    assert i18n.local(reason(OSError(T("net.late"))), "en") == "The download timed out" and reason(OSError(2, "没有")) == "[Errno 2] 没有"


def test_the_market_in_either_language(ask, it):
    it.refresh()
    zh, en = (ask(x, "/available").json() for x in ("zh-CN", "en-US,en;q=0.9"))
    assert [(p["title"], p["about"]) for p in zh["plugins"]] == [("便签", "记几条短的")] and [(p["title"], p["about"]) for p in en["plugins"]] == [("Notes", "Keep short notes")]
    row = en["plugins"][0]["i18n"]
    assert row["zh-CN"] == {"title": "便签", "about": "记几条短的"} and row["en"]["title"] == "Notes"  # 两种都能搜
    assert "said" not in en and en["capabilities"]["mail"] != zh["capabilities"]["mail"]


def test_one_plan_read_by_two_people(ask, it):
    it.look()
    zh, en = ask("zh-CN", "/plan").json(), ask("en", "/plan").json()
    assert (zh["items"][0]["title"], zh["items"][0]["why"]) == ("便签", "所选插件") and (en["items"][0]["title"], en["items"][0]["why"]) == ("Notes", "Selected plugin")
    assert zh["digest"] == en["digest"]
    it.look(version="0.9.0")
    assert ask("zh-CN", "/plan").json()["why"] == "来源 main 中没有 notes 0.9.0" and ask("en", "/plan").json()["why"] == "main doesn't have notes 0.9.0"


def test_the_result_and_what_was_rolled_back(ask, it, host):
    it.says = {1: "failed"}
    write(it.store.slips / "failed.json", {"mark": "x", "why": "别的"})
    assert it.slip()["state"] == "failed"
    assert ask("en").json()["last"]["why"] == "The service couldn't start after installation. See the service log for details"
    assert ask("zh-CN").json()["last"]["why"] == "安装后服务启动失败，原因见服务日志" == read(it.root / "result.json")["why"]
    checks = Manager(it.root).checks(None)["manager last"]
    assert checks == "notes 安装失败，已自动回退：安装后服务启动失败，原因见服务日志"
    assert i18n.local(checks, "en") == "Couldn't install notes. Rolled back automatically: The service couldn't start after installation. See the service log for details"


def test_written_by_an_older_one(ask, it):
    """安装的一方还是旧版：只有中文，照样能看。"""
    write(it.root / "result.json", {"id": "x", "state": "failed", "why": "操作中断", "back": True})
    write(it.root / "available.json", {"at": 1, "plugins": [{"name": "notes", "title": "便签", "about": "记几条短的"}], "bad": ["无法连接来源 main"]})
    assert ask("en").json()["last"]["why"] == "操作中断" and ask("en", "/available").json()["bad"] == ["无法连接来源 main"]


def test_installed_ones_use_the_english_of_the_list(ask, it, host):
    got = {p["name"]: p for p in ask("en").json()["plugins"]}
    assert (got["eavekit"]["title"], got["manager"]["title"], got["manager"]["needed"]) == ("EaveKit Framework", "Plugin Manager", "Plugins can't be managed without it")
    assert got["manager"]["i18n"]["zh-CN"]["title"] == "插件管理"
    write(it.root / "available.json", {"plugins": [], "credits": {"manager": {"i18n": {"en": {"title": "别的名字", "keywords": ["addon"]}}}}})
    again = next(p for p in ask("en").json()["plugins"] if p["name"] == "manager")
    assert again["title"] == "Plugin Manager" and again["i18n"]["en"]["keywords"] == ["addon"]  # 插件自己写的优先
    assert ask("en", "/menu").json()["plugins"][0]["title"] == "Plugin Manager"


def test_english_without_the_official_source(host):
    """没连上官方来源：官方插件的说明和标签用自带的英文，别人的照原样。"""
    class Mine(Plugin):
        name, title, protocol, about, tags = "drive", "网盘", "0.1", "存文件", ("文件", "工具")
        project = "eavekit/eavekit-plugin-drive"

    class Other(Plugin):
        name, title, protocol, about, tags = "other", "别的", "0.1", "别人写的", ("别的",)
        project = "someone/eavekit-plugin-drive"

    host.languages = ("zh-CN", "en")
    kit = LiveKit(host, [Manager(), Mine(), Other()])
    kit.prepare()
    app = FastAPI()
    app.include_router(kit.router())
    ask = lambda lang, path="": TestClient(app, headers=CAN).get(f"/manager{path}", headers={"accept-language": lang}).json()
    zh, en = ({p["name"]: p for p in ask(x)["plugins"]} for x in ("zh-CN", "en"))
    assert (zh["drive"]["title"], zh["drive"]["about"]) == ("网盘", "存文件") and en["drive"]["title"] == "Drive" and en["drive"]["about"].startswith("File storage")
    assert (en["other"]["title"], en["other"]["about"]) == ("别的", "别人写的")
    names = ask("en", "/available")["tag_names"]
    assert names["文件"]["en"] == "Files" and all(x in names for p in (Mine, Manager) for x in p.tags)


def test_the_list_wins_over_the_built_in_english(ask, it):
    write(it.root / "available.json", {"plugins": [], "tag_names": {"文件": {"en": "Documents"}}})
    names = ask("en", "/available").json()["tag_names"]
    assert names["文件"]["en"] == "Documents" and next(iter(names)) == "文件" and names["工具"]["en"] == "Tools"


def test_log_in_both_languages(ask, host, monkeypatch):
    """操作日志的说明，中文和以前一字不差，英文跟着存。"""
    said = []
    monkeypatch.setattr(host, "audit", lambda db, user, action, target="", detail="", request=None: said.append((action, str(detail), i18n.local(detail, "en"))))
    key = "A" * 43 + "="
    assert ask("en", "/authors", "POST", json={"name": "me", "key": key}).status_code == 202
    assert said == [("plugin.author-add", f"公钥 {key}", f"Public key {key}")]
    assert i18n.local(T("log.install", plugins=["便签 1.0.0", "邮件 1.0.0"], forced="yes", mark="ab"), "en") == "便签 1.0.0, 邮件 1.0.0, forced, ab"
    assert T("log.install", plugins=["便签 1.0.0", "邮件 1.0.0"], forced="yes", mark="ab") == "便签 1.0.0、邮件 1.0.0，强制安装，ab"
    assert T("log.remove", plugins=["a", "b"], purge="no") == "a、b" and T("log.remove", plugins=["a"], purge="yes") == "a，同时删除数据"


def test_refusals(ask):
    assert ask("en", "/nothing/off", "POST").json()["detail"] == "This plugin isn't installed"
    assert ask("en", "/manager/off", "POST").json()["detail"] == "This plugin can't be disabled because the admin panel needs it"
    assert ask("zh-CN", "/manager/off", "POST").json()["detail"] == "后台必需的插件，不能停用"


def test_passkey_says_it_in_the_language_of_who_asked(ask, host, monkeypatch):
    said = []
    monkeypatch.setattr(host, "step_up", lambda db, request, user, what: said.append(i18n.local(what)))
    body = {"name": "a", "url": "https://a.example", "key": "A" * 43 + "="}
    assert ask("en", "/sources", "POST", json=body).status_code == 202 and said == ["Add source a"]


def test_shared_words_of_the_page():
    """parts.js 各插件一样，它要的几条也要一样多。"""
    import re
    used = set(re.findall(r"t\('(parts\.\w+)'", (ROOT / "web/parts.js").read_text("utf-8")))
    for lang in ("zh-CN", "en"):
        assert {k for k in json.loads((ROOT / f"web/locales/{lang}.json").read_text("utf-8")) if k.startswith("parts.")} == used
