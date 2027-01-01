"""内置的官方来源：不用写地址和公钥，连不上换备用地址，公钥只往后换，站点自己写的来源照旧。"""

import json
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from make import Shop
from test_installer import Fake
from test_shops import FAR, Web, do, paste, public, seen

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
