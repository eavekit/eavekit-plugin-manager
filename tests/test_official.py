"""内置的官方来源：不用写地址和公钥，连不上换备用地址，公钥只往后换，站点自己写的来源照旧。"""

import base64
import json
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from make import Shop
from test_installer import Fake
from test_shops import FAR, Web, do, join, paste, public, seen

from eavekit_manager import __main__, official
from eavekit_manager.bundle import publish, sign
from eavekit_manager.store import read, write

PROXY = "https://ghproxy.net/"


@pytest.fixture(autouse=True)
def _paths(monkeypatch, tmp_path):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))


@pytest.fixture
def spare(monkeypatch, tmp_path):
    """官方来源，和备用的那把钥匙。"""
    out = Shop(tmp_path / "official")
    out.spare = Ed25519PrivateKey.generate()
    monkeypatch.setattr(official, "KEYS", (public(out.key), public(out.spare)))
    out.put("0.1.0")
    out.put_framework("0.1.99")
    return out


@pytest.fixture
def net():
    out = Web()
    out.asked = []
    return out


def up(net, shop, *homes):
    """把来源放到这几个地址。"""
    for home in homes or (official.URL, official.BACKUP):
        net.update({f"{home}/{f.name}": f.read_bytes() for f in shop.folder.iterdir() if f.is_file()})


def start(tmp_path, net, *sources, name="eave", **more):
    it = Fake(tmp_path / name, [*sources], built_in=official.source(), **more)
    it.shops.get = net
    it.shops.roads.measure = lambda *_: 1
    it.refresh()
    return it


def test_it_is_there_without_any_setting(tmp_path, spare, net):
    up(net, spare)
    it = start(tmp_path, net)
    plugins, sources = seen(it)
    assert plugins == {("main", "notes"), ("main", "eavekit")}  # 框架也能从这里更新
    one = sources["main"]
    assert (one["title"], one["url"], one["written"], one["state"]) == ("官方来源", official.URL, True, "ok")
    assert it.slip()["state"] == "done" and it.store.generation()["notes"]["source"] == "main"
    assert not any(official.BACKUP in x for x in net.asked)


def test_it_can_be_turned_off_but_not_dropped(tmp_path, spare, net):
    up(net, spare)
    it = start(tmp_path, net)
    assert "只能停用" in do(it, "source-drop", "main")["why"]
    assert do(it, "source-off", "main")["state"] == "done" and seen(it)[0] == set()
    assert do(it, "source-on", "main")["state"] == "done" and seen(it)[0]


def test_nothing_changes_before_there_is_a_key(tmp_path, monkeypatch, net):
    monkeypatch.setattr(official, "KEYS", ())
    it = start(tmp_path, net)
    assert official.source() is None and seen(it) == (set(), {}) and net.asked == []


def test_real_keys_are_well_formed():
    from eavekit_manager.shops import is_key

    assert all(map(is_key, official.KEYS)) and len(set(official.KEYS)) == len(official.KEYS)


def test_a_source_of_the_site_called_main_takes_its_place(tmp_path, spare, net, shop):
    up(net, spare)
    shop.put("0.2.0")
    it = start(tmp_path, net, shop.source)
    assert it.shops.built_in == "" and net.asked == [] and seen(it)[0] == {("main", "notes")}
    assert it.slip(version="0.2.0")["state"] == "done"
    write(it.root / "serials.json", {"main": 500})  # 以前自己签到了第 500 份
    it._lock.close()
    spare.put("0.3.0")
    up(net, spare)
    it = start(tmp_path, net)  # 从配置文件里去掉，就换成内置的，装着的接着更新
    assert seen(it)[1]["main"]["state"] == "ok" and it.slip(version="0.3.0")["state"] == "done"


def test_one_added_in_the_page_called_main_stays(tmp_path, spare, net):
    far = Shop(tmp_path / "far")
    far.put("0.1.0", name="mail")
    net.update({f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir()})
    (tmp_path / "eave").mkdir()
    write(tmp_path / "eave/sources.json", {"added": [{"name": "main", "url": FAR, "key": public(far.key)}], "off": [], "authors": {public(far.key): "main"}})
    it = start(tmp_path, net)
    assert seen(it)[0] == {("main", "mail")} and "main" not in it.sources  # 也没有因为重名变得更可信


def test_the_sites_own_source_comes_first(tmp_path, spare, net, shop):
    spare.put("0.1.0", name="mail")
    up(net, spare)
    shop.put("0.2.0")
    mine = replace(shop.source, name="ours")
    it = start(tmp_path, net, mine)
    assert seen(it)[0] == {("ours", "notes"), ("main", "mail"), ("main", "eavekit")}
    other = start(tmp_path, net, mine, name="two", prefer={"eavekit/eavekit-plugin-notes": "main"})
    assert ("main", "notes") in seen(other)[0]


def test_the_backup_address_and_mirrors(tmp_path, spare, net):
    up(net, spare, official.BACKUP)
    it = start(tmp_path, net)
    assert seen(it)[1]["main"]["state"] == "ok" and it.slip()["state"] == "done"
    assert f"{official.URL}/notes-0.1.0.eave" in net.asked and f"{official.BACKUP}/notes-0.1.0.eave" in net.asked
    net.clear()
    up(net, spare, PROXY + official.BACKUP)  # 两个地址都连不上，只有镜像通
    net.asked.clear()
    it = start(tmp_path, net, name="two")
    assert seen(it)[1]["main"]["state"] == "ok" and it.slip()["state"] == "done"


def resign(shop, key, serial):
    """换一把钥匙，从第几份接着签。"""
    file = shop.folder / "index.json"
    file.write_text(json.dumps({**json.loads(file.read_text("utf-8")), "serial": serial - 1}), "utf-8")
    publish(shop.folder, key)


# ---------------------------------------------------------------- 官网镜像


def offline(net):
    """除了清单，Pages 上的都取不到。"""
    for x in [x for x in net if x.startswith(official.URL) and "/index." not in x]:
        del net[x]


def went(net, name):
    return [x.removesuffix(name) for x in net.asked if x.endswith(name)]


def test_the_mirror_is_not_asked_when_the_rest_is_fine(tmp_path, spare, net):
    up(net, spare, official.URL, official.BACKUP, official.MIRROR)
    it = start(tmp_path, net)
    it.shops.roads.measure = lambda *_: 100_000
    assert it.slip()["state"] == "done" and not any(x.startswith(official.MIRROR) for x in net.asked)
    offline(net)
    it.slip(do="remove")
    assert it.slip()["state"] == "done" and not any(x.startswith(official.MIRROR) for x in net.asked)  # GitHub 的线路够快，先走它


def test_the_mirror_comes_before_slow_lines(tmp_path, spare, net):
    up(net, spare, official.URL, official.BACKUP, official.MIRROR)
    it = start(tmp_path, net)  # 每条都测得只有每秒 1 字节
    offline(net)
    net.asked.clear()
    assert it.slip()["state"] == "done" and went(net, "/notes-0.1.0.eave") == [official.URL, official.MIRROR]


def test_the_mirror_alone_is_enough(tmp_path, spare, net):
    up(net, spare, official.MIRROR)
    it = start(tmp_path, net)
    assert seen(it)[1]["main"]["state"] == "ok" and it.slip()["state"] == "done"


def boom(*_):
    raise OSError("连接超时")


@pytest.mark.parametrize("what", [None, b"<html>502</html>", b"", b"PK altered", boom])
def test_a_bad_mirror_changes_nothing(tmp_path, spare, net, what):
    """没开通、给一页报错、给空的、给改过的、连不上：换下一条，一小时内不再先问它，也不怪到 GitHub 的线路上。"""
    up(net, spare)
    it = start(tmp_path, net)
    offline(net)
    web = it.shops.get

    def get(url, *a, **k):
        if url.startswith(official.MIRROR) and what is not None:
            net.asked.append(url)
            return what() if callable(what) else what
        return web(url, *a, **k)

    it.shops.get = get
    net.asked.clear()
    assert it.slip()["state"] == "done"
    tried = went(net, "/notes-0.1.0.eave")
    assert tried[:2] == [official.URL, official.MIRROR] and len(tried) == 3
    assert "官网镜像" not in it.shops.roads._rest
    it.slip(do="remove")
    net.asked.clear()
    assert it.slip()["state"] == "done" and official.MIRROR not in went(net, "/notes-0.1.0.eave")


def test_a_bad_list_on_the_mirror(tmp_path, spare, net):
    """Pages 连不上，镜像上是旧的、过期的、改过的、别人签的：用 GitHub 上那份；一份好的都没有，就说没看成，装着的不动。"""
    up(net, spare)
    old = {f.name: f.read_bytes() for f in spare.folder.glob("index.*")}
    spare.put("0.2.0")
    up(net, spare, official.BACKUP)
    it = start(tmp_path, net)
    assert it.slip()["state"] == "done"
    for name in old:
        del net[f"{official.URL}/{name}"]
    it.refresh()  # 看到了第二版那份
    other = Shop(tmp_path / "other")
    other.put("0.9.0")
    index = json.loads((spare.folder / "index.json").read_bytes())
    late = json.dumps({**index, "until": 1}).encode()
    bad = [old, {"index.json": b"<html>", "index.sig": b"<html>"}, {"index.json": late, "index.sig": base64.b64encode(spare.key.sign(late))},
           {"index.json": late, "index.sig": (spare.folder / "index.sig").read_bytes()}, {f.name: f.read_bytes() for f in other.folder.glob("index.*")}]
    for files in bad:
        net.update({f"{official.MIRROR}/{n}": x for n, x in files.items()})
        it.refresh()
        assert seen(it)[1]["main"]["state"] == "ok"
        assert {p["version"] for p in read(it.root / "available.json")["plugins"] if p["name"] == "notes"} == {"0.1.0", "0.2.0"}
    for name in old:
        del net[f"{official.BACKUP}/{name}"]
    for files in bad:
        net.update({f"{official.MIRROR}/{n}": x for n, x in files.items()})
        it.refresh()
        assert seen(it)[1]["main"]["state"] == "bad" and "notes" in it.store.generation()


def test_the_mirror_cannot_hold_things_up(tmp_path, spare, net):
    """再慢也有上限：一份清单 5 秒，一个文件 20 秒。"""
    up(net, spare, official.BACKUP, official.MIRROR)
    it = start(tmp_path, net)
    web, waits = it.shops.get, {}

    def get(url, headers=None, most=0, seconds=None, least=None):
        if url.startswith(official.MIRROR):
            waits.setdefault("list" if "/index." in url else "file", []).append(seconds)
        return web(url)

    it.shops.get = get
    it.refresh()
    assert it.slip()["state"] == "done" and max(waits["list"]) <= 5 and max(waits["file"]) <= 20


def test_no_mirror_when_it_is_empty(tmp_path, spare, net, monkeypatch):
    monkeypatch.setattr(official, "MIRROR", "")
    up(net, spare, official.BACKUP)
    it = start(tmp_path, net)
    assert it.slip()["state"] == "done" and {x.split("/")[2] for x in net.asked} <= {"eavekit.github.io", "raw.githubusercontent.com", "ghproxy.net", "gh-proxy.com", "ghfast.top"}


# ---------------------------------------------------------------- 谁写的


def told(shop, top=None, /, **more):
    """官方的清单在签名以前补上作者，和 awesome-eavekit 一样。"""
    file = shop.folder / "index.json"
    got = json.loads(file.read_bytes())
    body = json.dumps({**got, **(top or {}), "plugins": [r | more for r in got["plugins"]]}).encode()
    file.write_bytes(body)
    (shop.folder / "index.sig").write_bytes(base64.b64encode(shop.key.sign(body)))


def test_authors_come_from_the_official_list(tmp_path, spare, net):
    spare.put("0.1.0", authors=("impostor",), name="mail")
    told(spare, authors=["muyangplus", "other"])
    up(net, spare)
    it = start(tmp_path, net)
    row = next(p for p in read(it.root / "available.json")["plugins"] if p["name"] == "mail")
    want = {"authors": ["muyangplus", "other"], "repository": "https://github.com/eavekit/eavekit-plugin-mail", "kind": "official"}
    assert {k: row[k] for k in want} == want and row["trusted"] is True and it.look(name="mail")["credits"]["mail"] == want
    it.slip(name="mail")
    assert read(it.root / "available.json")["credits"]["mail"] == {**want, "listed": True, "stranger": False, "tags": [], "i18n": {}}
    net.clear()  # 来源看不成了，还记得
    it.refresh()
    assert read(it.root / "available.json")["credits"]["mail"]["authors"] == want["authors"]


def test_tags_and_other_languages_come_from_the_official_list(tmp_path, spare, net):
    """装着的也照清单。写得不对的那一项不要，来源看不成了还记得。"""
    spare.put("0.1.0", name="mail")
    i18n = {"zh-CN": {"keywords": ["邮箱"]}, "en": {"title": "Mail", "about": "Sends email", "keywords": ["smtp", 1, "x" * 41]}, "EN": {"title": "x"}, "ja": "x"}
    told(spare, {"tag_names": {"通知": {"en": "Notifications", "坏": "x"}, "坏": 1}}, tags=["通知"], i18n=i18n)
    up(net, spare)
    it = start(tmp_path, net)
    want = {"zh-CN": {"keywords": ["邮箱"]}, "en": {"title": "Mail", "about": "Sends email", "keywords": ["smtp"]}}
    row = next(p for p in read(it.root / "available.json")["plugins"] if p["name"] == "mail")
    assert (row["tags"], row["i18n"]) == (["通知"], want)
    it.slip(name="mail")
    for _ in range(2):
        got = read(it.root / "available.json")
        assert (got["credits"]["mail"]["tags"], got["credits"]["mail"]["i18n"], got["tag_names"]) == (["通知"], want, {"通知": {"en": "Notifications"}})
        net.clear()
        it.refresh()


@pytest.mark.parametrize("told_, want", [(["zh-CN", "en"], ["zh-CN", "en"]), (None, []), ("en", []), (["en", "en"], ["en"]), (["en", 1], []), (["<b>"], [])])
def test_languages_come_from_the_list(tmp_path, spare, net, told_, want):
    """以前的清单没有，写得不对的当成没写，插件照样列出来。"""
    spare.put("0.1.0", name="mail")
    told(spare, languages=told_)
    up(net, spare)
    it = start(tmp_path, net)
    assert next(p for p in read(it.root / "available.json")["plugins"] if p["name"] == "mail")["languages"] == want


def test_only_the_official_list_names_tags(tmp_path, spare, net):
    up(net, spare)
    far = Shop(tmp_path / "far")
    far.put("0.1.0", name="mail")
    told(far, {"tag_names": {"官方": {"en": "Official"}}})
    up(net, far, FAR)
    it = start(tmp_path, net)
    join(it, "远处", public(far.key))
    assert read(it.root / "available.json")["tag_names"] == {}


def test_others_cannot_pass_as_official(tmp_path, spare, net):
    """名字、项目、作者照抄官方的，也没有“已审核”。"""
    told(spare, authors=["muyangplus"])
    up(net, spare)
    far = Shop(tmp_path / "far")
    far.put("0.1.0", name="mail", authors=("muyangplus",))
    told(far, kind="official", trusted=True)
    up(net, far, FAR)
    it = start(tmp_path, net)
    join(it, "远处", public(far.key))
    row = next(p for p in read(it.root / "available.json")["plugins"] if p["source"] == "远处")
    assert (row["kind"], row["authors"]) == ("other", ["muyangplus"])
    assert it.slip(name="mail", source="远处")["state"] == "done"
    got = read(it.root / "available.json")["credits"]["mail"]
    assert got == {"authors": ["muyangplus"], "repository": "https://github.com/eavekit/eavekit-plugin-mail", "kind": "other", "listed": False, "stranger": False}


def test_the_sites_own_source_is_neither(tmp_path, spare, net, shop):
    up(net, spare)
    shop.put("0.1.0", name="mail")
    it = start(tmp_path, net, replace(shop.source, name="ours"))
    it.slip(name="mail", source="ours")
    got = read(it.root / "available.json")["credits"]
    assert (got["mail"]["kind"], got["mail"]["authors"]) == ("site", []) and it.shops.called("ours") == "ours"


@pytest.mark.parametrize("who, want", [(("a", "b-c", "a"), ["a", "b-c"]), (("@a",), []), ("a", []), (("a/../b",), []), (("a" * 40,), []), ((1,), []), ((), [])])
def test_authors_are_github_names(who, want):
    from eavekit_manager.credit import people, wrote

    assert people(who) == want and wrote(f"class A:\n    authors = {who!r}\n", "A") == want
    assert wrote("class A:\n    authors = open('x')\n", "A") == wrote("class A(", "A") == []


def test_after_the_spare_key_the_first_is_never_trusted_again(tmp_path, spare, net):
    resign(spare, spare.key, 10**9)  # 泄露的钥匙签了一份序号很大的
    up(net, spare)
    it = start(tmp_path, net)
    assert it.slip()["state"] == "done"
    resign(spare, spare.spare, 5)
    up(net, spare)
    it.refresh()
    assert seen(it)[1]["main"]["state"] == "ok" and it.shops.every()["main"].key == public(spare.spare)
    assert public(spare.key) not in it.shops.trusted()

    resign(spare, spare.key, 2 * 10**9)
    up(net, spare)
    for again in (it, None):
        if again is None:  # 重启以后也记得
            it._lock.close()
            again = start(tmp_path, net)
        again.refresh()
        assert seen(again)[1]["main"]["state"] == "bad" and "签名无效" in seen(again)[1]["main"]["why"]


def test_the_newest_key_wins_over_a_bigger_serial(tmp_path, spare, net):
    """直连都不通，镜像各给各的：有一家还拿着泄露的那把签的。"""
    resign(spare, spare.key, 10**9)
    up(net, spare, PROXY + official.BACKUP)
    resign(spare, spare.spare, 5)
    up(net, spare, "https://gh-proxy.com/" + official.BACKUP)
    it = start(tmp_path, net)
    assert it.shops.every()["main"].key == public(spare.spare)


def test_an_older_list_or_another_key_is_refused(tmp_path, spare, net):
    up(net, spare)
    old = dict(net)
    spare.publish()
    up(net, spare)
    it = start(tmp_path, net)
    net.update(old)
    it.refresh()
    assert "更旧" in seen(it)[1]["main"]["why"]
    resign(spare, Ed25519PrivateKey.generate(), 100)
    up(net, spare)
    it.refresh()
    assert "签名无效" in seen(it)[1]["main"]["why"]


def test_a_link_signed_with_the_official_key(tmp_path, spare, net):
    up(net, spare)
    it = start(tmp_path, net)
    data = (spare.folder / "notes-0.1.0.eave").read_bytes()
    net.update({f"{FAR}/x.eave": data, f"{FAR}/x.eave.sig": sign(data, spare.key)})
    assert paste(it, f"{FAR}/x.eave")["by"]["name"] == "官方来源"


@pytest.mark.parametrize("text, there", [(None, True), ("", True), ("official = false", False)])
def test_the_config_file_decides(tmp_path, spare, monkeypatch, text, there):
    from eavekit_manager import installer

    got = {}

    class Stop(Exception):
        pass

    def take(site, root, sources, **more):
        got.update(more, sources=sources)
        raise Stop

    monkeypatch.setattr(installer, "Installer", take)
    line = ["eavekit_manager", "install", str(tmp_path), "lab_site"]
    if text is not None:
        (tmp_path / "s.toml").write_text(text)
        line += ["--config", str(tmp_path / "s.toml")]
    monkeypatch.setattr("sys.argv", line)
    with pytest.raises(Stop):
        __main__.main()
    assert got["sources"] == [] and bool(got["built_in"]) is there


def test_the_key_is_written_down(tmp_path, spare, net):
    resign(spare, spare.spare, 5)
    up(net, spare)
    it = start(tmp_path, net)
    assert read(it.root / "official.json") == public(spare.spare)
