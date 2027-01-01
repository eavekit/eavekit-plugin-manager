"""粘贴安装命令：官方的只认官方来源，别人的先读仓库里写的来源，第一次要信任，公钥换了要说。"""

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from make import Shop
from test_installer import Fake
from test_shops import FAR, Web, _paths, do, far, join, paste, public, put  # noqa: F401

from eavekit_manager import command, net
from eavekit_manager.bundle import Refused
from eavekit_manager.shops import LINK, mark
from eavekit_manager.store import read

REPO = "someone/eavekit-plugin-notes"


@pytest.fixture
def web(far):  # noqa: F811
    out = Web()
    out.asked = []
    serve(out, far)
    return out


@pytest.fixture
def it(tmp_path, shop, web):
    shop.put("0.1.0", name="mail", project="eavekit/eavekit-plugin-mail")
    shop.put("0.2.0", name="mail", project="eavekit/eavekit-plugin-mail")
    out = Fake(tmp_path / "eave", [shop.source])
    out.shops.get = web
    out.refresh()
    return out


@pytest.fixture
def far(tmp_path):  # noqa: F811
    shop = Shop(tmp_path / "far")
    shop.put("0.1.0", project=REPO)
    shop.put("0.2.0", project=REPO)
    return shop


def serve(web, far):  # noqa: F811
    web.update({f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()})


def tell(web, far, home=REPO, **more):  # noqa: F811
    """在仓库根目录放一个 eavekit-plugin.json。"""
    told = {"format": 1, "name": "notes", "title": "便签", "about": "记", "authors": ["someone"], "repository": f"https://github.com/{home}",
            "source": {"name": "someone", "url": FAR, "key": public(far.key)}, **more}
    web[f"https://raw.githubusercontent.com/{home}/HEAD/eavekit-plugin.json"] = json.dumps(told).encode()


def welcome(it, author):
    """和页面一样：移除旧来源、添加来源、信任作者。"""
    if author.get("drop"):
        assert do(it, "source-drop", author["drop"])["state"] == "done"
    if x := author.get("shop"):
        assert do(it, "source-add", x["name"], url=x["url"], key=x["key"])["state"] == "done"
    assert do(it, "author-add", "某人", key=author["key"])["state"] == "done"


@pytest.mark.parametrize(("text", "want"), [
    ("drive", ("", "drive", "", False)),
    ("  EaveKit   Install  Drive@1.2.3 ", ("", "Drive", "1.2.3", False)),
    ("eavekit/drive", ("", "drive", "", False)),
    ("EAVEKIT/eavekit-plugin-drive@v1.2.3", ("", "eavekit-plugin-drive", "1.2.3", False)),
    ("https://github.com/eavekit/eavekit-plugin-drive", ("", "eavekit-plugin-drive", "", True)),
    ("eavekit install https://GitHub.com/Some-One/a.b.git", ("Some-One", "a.b", "", True)),
    ("eavekit install someone/notes@0.1.0", ("someone", "notes", "0.1.0", False)),
])
def test_ways_to_write_it(text, want):
    assert command.parse(text) == want


@pytest.mark.parametrize("text", ["", "eavekit install", "rm -rf /", "drive; reboot", "drive && ls", "$(id)", "a/b/c", "drive@latest", "http://github.com/a/b", "../x", "a/..",
                                  "网盘", "pip install x", "drive\nnotes", "https://a.example/ b", "`id`", "eavekit install --force drive"])
def test_anything_else_is_an_error(text):
    with pytest.raises(Refused, match="无法识别"):
        command.parse(text)


@pytest.mark.parametrize("text", ["https://a.example/x.eave", "https://github.com/a/b/releases/tag/v1", "https://github.com/a/b/releases/latest"])
def test_links_stay_links(text):
    assert command.parse(text) == command.parse(f"eavekit install {text}") == text


@pytest.mark.parametrize("text", ["mail", "eavekit install mail", "eavekit/mail", "EaveKit/eavekit-plugin-mail", "https://github.com/eavekit/eavekit-plugin-mail/"])
def test_official_ones(it, web, text):
    web.asked.clear()
    got = paste(it, text)
    assert got["state"] == "ready" and (got["name"], got["version"], got["source"]) == ("mail", "0.2.0", "main") and got["depends"] == []
    assert not any("github" in u for u in web.asked)
    assert paste(it, f"{text.rstrip('/')}@0.1.0")["version"] == "0.1.0"


def test_official_ones_are_never_looked_up_elsewhere(it, far, web):  # noqa: F811
    """后台加的来源里叫什么、写什么项目，都不算官方。"""
    far.put("0.3.0", name="clock", project="eavekit/eavekit-plugin-clock")
    serve(web, far)
    join(it, "远处", public(far.key))
    tell(web, far, "eavekit/clock")
    web.asked.clear()
    for text in ("clock", "eavekit/clock", "https://github.com/eavekit/eavekit-plugin-clock", "notes"):
        assert "官方来源中没有" in paste(it, text)["why"]
    assert not any("github" in u for u in web.asked)
    assert "没有 9.9.9 版，最新版为 0.2.0" in paste(it, "mail@9.9.9")["why"]


def test_already_there(it):
    got = paste(it, "mail")
    assert it.slip(name="mail", version="0.2.0", digest=got["digest"])["state"] == "done"
    assert "无需重新安装" in paste(it, "mail")["why"]


@pytest.mark.parametrize("text", ["someone/notes", "Someone/EaveKit-Plugin-Notes", f"https://github.com/{REPO}"])
def test_from_a_new_author(it, far, web, text):  # noqa: F811
    tell(web, far)
    web[f"https://raw.githubusercontent.com/Someone/EaveKit-Plugin-Notes/HEAD/{command.FILE}"] = web[f"https://raw.githubusercontent.com/{REPO}/HEAD/{command.FILE}"]
    got = paste(it, text)
    who = got["author"]
    assert got["state"] == "refused" and (who["mark"], who["repository"]) == (mark(public(far.key)), f"https://github.com/{REPO}")
    assert who["shop"] == {"name": "someone", "url": FAR, "key": public(far.key)} and (who["drop"], who["was"], who["known"]) == ("", [], False)
    assert who["plugin"] == {"title": who["plugin"]["title"], "version": "0.2.0", "depends": []}
    assert "someone" not in it.shops.every()  # 没确认，什么都不留
    welcome(it, who)
    got = paste(it, text)
    assert got["state"] == "ready" and (got["source"], got["version"]) == ("someone", "0.2.0")
    assert it.slip(source="someone", version="0.2.0", digest=got["digest"])["state"] == "done"


def test_only_from_github_itself(it, far, web):  # noqa: F811
    """这个文件没有签名，不能从镜像拿。raw 连不上时问 GitHub 的接口。"""
    tell(web, far)
    raw = f"https://raw.githubusercontent.com/{REPO}/HEAD/{command.FILE}"
    data, real = web[raw], it.shops.get

    def blocked(url, *a, **k):
        if url.startswith("https://raw."):
            web.asked.append(url)
            raise OSError("连接超时")
        return real(url, *a, **k)

    it.shops.get = blocked
    web.asked.clear()
    web[f"https://api.github.com/repos/{REPO}/contents/{command.FILE}"] = data
    assert paste(it, REPO)["author"]["shop"]["url"] == FAR
    assert {u.split("/")[2] for u in web.asked if command.FILE in u} == {"raw.githubusercontent.com", "api.github.com"}

    def dead(url, *a, **k):
        raise OSError("连接超时")

    it.shops.get = dead
    assert "在“来源”中手动添加" in paste(it, REPO)["why"]


def test_the_full_name_goes_first(it, far, web):  # noqa: F811
    tell(web, far)
    web["https://api.github.com/repos/someone/notes"] = b"{}"  # 有这个仓库，只是不是插件
    assert "仓库 someone/notes 中没有" in paste(it, "someone/notes")["why"]
    tell(web, far, "someone/notes")
    assert "没有这个插件" in paste(it, "someone/notes")["why"]  # 照完整的那个，来源里写的是另一个仓库
    assert "没有找到仓库 someone/x 或 someone/eavekit-plugin-x" in paste(it, "someone/x")["why"]


@pytest.mark.parametrize(("more", "why"), [
    ({"source": None}, "没有提供安装来源"), ({"repository": "https://github.com/other/eavekit-plugin-notes"}, "其他仓库"), ({"format": 2}, "格式不正确"),
    ({"name": "../x"}, "格式不正确"), ({"source": {"name": "a", "url": "http://a.example", "key": "x"}}, "来源格式不正确"), ({"source": []}, "来源格式不正确"),
    ({"name": "mail"}, "没有这个插件"), ({"name": "manager"}, "不能安装"),
])
def test_a_bad_file(it, far, web, more, why):  # noqa: F811
    tell(web, far, **more)
    assert why in paste(it, REPO)["why"]


def test_not_even_json(it, web):
    for data in (b"<html>", b"[]", b"[" * 60_000, b"null"):
        web[f"https://raw.githubusercontent.com/{REPO}/HEAD/{command.FILE}"] = data
        assert "格式不正确" in paste(it, REPO)["why"]


def test_the_list_is_signed_by_someone_else(it, far, web):  # noqa: F811
    tell(web, far, source={"name": "someone", "url": FAR, "key": public(Ed25519PrivateKey.generate())})
    got = paste(it, REPO)
    assert got["state"] == "refused" and "author" not in got


def test_the_key_changed(it, far, web):  # noqa: F811
    join(it, "someone", public(far.key))
    old, far.key = far.key, Ed25519PrivateKey.generate()
    far.put("0.3.0", project=REPO)
    serve(web, far)
    tell(web, far)
    who = paste(it, REPO)["author"]
    assert who["was"] == [mark(public(old))] and (who["drop"], who["shop"]["name"], who["known"]) == ("someone", "someone", False)
    welcome(it, who)
    assert paste(it, REPO)["state"] == "ready" and it.shops.every()["someone"].key == public(far.key)


def test_the_key_changed_after_installing(it, far, web):  # noqa: F811
    tell(web, far)
    join(it, "someone", public(far.key))
    assert it.slip(source="someone", version="0.1.0")["state"] == "done"
    far.key = Ed25519PrivateKey.generate()
    far.put("0.3.0", project=REPO)
    serve(web, far)
    tell(web, far)
    got = paste(it, REPO)
    assert "公钥已变更" in got["why"] and "author" not in got


def test_known_already(it, far, web):  # noqa: F811
    """来源加过的直接用，停用的要先打开；作者信任过、来源没加过的，只要添加来源。"""
    tell(web, far)
    join(it, "远处", public(far.key))
    assert paste(it, REPO)["source"] == "远处"
    do(it, "source-off", "远处")
    assert "已停用" in paste(it, REPO)["why"]
    do(it, "source-drop", "远处")
    assert paste(it, REPO)["author"]["known"] is True
    do(it, "source-add", "someone", url=f"{FAR}/other", key=public(Ed25519PrivateKey.generate()))
    assert paste(it, REPO)["author"]["shop"]["name"] == "someone-2"  # 重名的换一个


def test_a_repository_without_the_file(it, far, web):  # noqa: F811
    """以前能贴的仓库地址照旧：没有这个文件，就去发布页找插件包。"""
    put(web, far, "v0.1.0")
    do(it, "author-add", "某人", key=public(far.key))
    for text in ("https://github.com/someone/notes", "eavekit install https://github.com/someone/notes@0.1.0"):
        got = paste(it, text)
        assert got["state"] == "ready" and got["source"] == LINK, got
    assert read(it.root / "plan.json")["by"]["name"] == "某人"


def test_missing_is_told_apart():
    assert issubclass(net.Missing, OSError)
