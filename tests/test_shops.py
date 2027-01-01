"""在后台加的来源、贴的链接：尚未受信任的人签的不装，内网的地址不连。网上的东西换成一张表，网址对着内容。"""

import base64
import datetime
import http.server
import json
import secrets
import socket
import ssl
import threading
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from make import Shop
from test_installer import Fake

from eavekit_manager import net
from eavekit_manager.bundle import Refused, Source, sign, signed
from eavekit_manager.shops import LINK, Shops, mark
from eavekit_manager.store import read, write

FAR = "https://shop.example"
HUB = "https://api.github.com/repos/someone/notes/releases"


def public(key):
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


class Web(dict):
    def __call__(self, url, headers=None, most=0, seconds=None, least=None):
        self.asked.append(url)
        if url not in self:
            raise OSError("回了 404")
        return self[url]


@pytest.fixture(autouse=True)
def _paths(monkeypatch, tmp_path):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))


@pytest.fixture
def far(tmp_path):
    """别人的来源。"""
    shop = Shop(tmp_path / "far")
    shop.put("0.1.0")
    return shop


@pytest.fixture
def web(far):
    out = Web({f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()})
    out.asked = []
    return out


@pytest.fixture
def it(tmp_path, shop, web):
    shop.put("0.1.0", name="mail")
    out = Fake(tmp_path / "eave", [shop.source])
    out.shops.get = web
    out.refresh()
    return out


def do(it, what, name, **more):
    write(it.store.job, {"id": secrets.token_hex(8), "at": int(time.time()), "do": what, "name": name, **more})
    it.step()
    return it.store.told()


def join(it, name, key, url=FAR):
    """加来源，再信任它的作者。"""
    assert do(it, "source-add", name, url=url, key=key)["state"] == do(it, "author-add", name, key=key)["state"] == "done"


def paste(it, url):
    write(it.store.wish, {"id": secrets.token_hex(8), "at": int(time.time()), "do": "link", "url": url})
    it.step()
    return it.store.planned()


def seen(it):
    got = read(it.root / "available.json")
    return {(p["source"], p["name"]) for p in got["plugins"]}, {s["name"]: s for s in got["sources"]}


def put(web, far, tag="v1", asset=7, version="0.1.0"):
    """在 GitHub 上发一版。"""
    data = next(far.folder.glob(f"notes-{version}*.eave")).read_bytes()
    told = json.dumps({"assets": [{"name": "notes.eave", "id": asset}, {"name": "notes.eave.sig", "id": asset + 1}]}).encode()
    web.update({f"{HUB}/latest": told, f"{HUB}/tags/{tag}": told, f"{HUB}/assets/{asset}": data, f"{HUB}/assets/{asset + 1}": sign(data, far.key)})
    return data


# ---------------------------------------------------------------- 来源


def test_add_a_source_then_install_from_it(it, far):
    key = public(far.key)
    assert do(it, "source-add", "远处", url=f"{FAR}/", key=key)["state"] == "done" and it.asked == []  # 服务没停过
    plugins, sources = seen(it)
    assert ("远处", "notes") in plugins and sources["远处"]["state"] == "ok" and sources["远处"]["at"] and not sources["远处"]["written"]
    assert sources["main"]["written"] and sources["main"]["url"] == ""  # 服务器上的路径不给页面
    got = it.look(source="远处")  # 加了来源不等于信任作者，头一次装时才问
    assert got["state"] == "refused" and got["author"]["key"] == key and got["author"]["mark"] == mark(key) and got["author"]["source"] == "远处" and "kind" not in got["author"]
    assert it.slip(source="远处")["state"] == "refused" and "notes" not in it.store.generation() and not sources["远处"]["trusted"]
    assert do(it, "author-add", "某人", key=key)["state"] == "done"
    assert it.slip(source="远处")["state"] == "done" and it.store.generation()["notes"]["source"] == "远处"


def test_what_was_trusted_before_stays_trusted(it, far):
    """以前加来源时一并信任了的，照旧。"""
    write(it.root / "sources.json", {"added": [{"name": "远处", "url": FAR, "key": public(far.key)}], "off": [], "authors": {public(far.key): "远处"}})
    it.refresh()
    assert seen(it)[1]["远处"]["trusted"] and it.slip(source="远处")["state"] == "done"


def test_trust_follows_the_key(it, far, web, tmp_path):
    join(it, "远处", public(far.key))
    far.put("0.1.0", name="books")
    web |= {f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()}
    it.refresh()
    assert it.slip(name="books", source="远处")["state"] == "done"  # 同一个作者的，不再问
    other = Shop(tmp_path / "other")
    other.put("0.1.0")
    web |= {f"https://b.example/{f.name}": f.read_bytes() for f in other.folder.iterdir() if f.is_file()}
    do(it, "source-add", "另一处", url="https://b.example", key=public(other.key))
    assert "author" in it.look(source="另一处")  # 用户名随便写，公钥不一样就要重新信任


def test_taking_trust_back(it, far, web):
    key = public(far.key)
    join(it, "远处", key)
    it.slip(source="远处")
    assert do(it, "author-drop", mark(key), key=mark(key))["state"] == "done"
    far.put("0.2.0")
    web |= {f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()}
    it.refresh()
    got = read(it.root / "available.json")
    assert "notes" in it.store.generation() and got["credits"]["notes"]["stranger"]  # 装着的照常运行，页面提示
    assert {p["trusted"] for p in got["plugins"] if p["source"] == "远处"} == {False}
    assert "author" in it.look(source="远处", version="0.2.0")
    do(it, "author-add", "某人", key=key)
    assert not read(it.root / "available.json")["credits"]["notes"]["stranger"] and it.slip(source="远处", version="0.2.0")["state"] == "done"


def test_trust_taken_back_after_the_plan(it, far):
    join(it, "远处", public(far.key))
    digest = it.look(source="远处")["digest"]
    do(it, "author-drop", mark(public(far.key)), key=mark(public(far.key)))
    assert "尚未受信任" in it.slip(source="远处", digest=digest)["why"] and "notes" not in it.store.generation()


def test_a_stranger_is_not_pulled_in(it, far, web, shop):
    """要装的依赖只有没信任过的作者有：不能顺带装上。"""
    shop.put("0.1.0", name="books", depends=("eavekit/eavekit-plugin-notes",))
    do(it, "source-add", "远处", url=FAR, key=public(far.key))
    got = it.look(name="books")
    assert got["state"] == "refused" and "author" not in got
    do(it, "author-add", "某人", key=public(far.key))
    assert [x["name"] for x in it.look(name="books")["items"]] == ["notes", "books"]


@pytest.mark.parametrize("what", ["source-add", "author-add"])
def test_nobody_can_be_called_official(it, far, what):
    assert "不能使用" in do(it, what, "官方来源", url=FAR, key=public(far.key))["why"]


def test_a_source_signed_by_someone_else(it):
    do(it, "source-add", "远处", url=FAR, key=public(Ed25519PrivateKey.generate()))
    plugins, sources = seen(it)
    assert not any(s == "远处" for s, _ in plugins) and sources["远处"]["state"] == "bad" and sources["远处"]["why"]


def test_turn_off_and_drop(it, far):
    join(it, "远处", public(far.key))
    it.slip(source="远处")
    do(it, "source-off", "远处")
    plugins, sources = seen(it)
    assert ("远处", "notes") not in plugins and sources["远处"]["state"] == "off" and "notes" in it.store.generation()
    do(it, "source-on", "远处")
    assert ("远处", "notes") in seen(it)[0]
    do(it, "source-drop", "远处")
    assert "远处" not in read(it.root / "serials.json")
    assert "远处" not in seen(it)[1] and do(it, "author-drop", mark(public(far.key)), key=mark(public(far.key)))["state"] == "done"
    assert read(it.root / "available.json")["authors"] == []


def test_written_sources_can_only_be_turned_off(it):
    assert "配置文件" in do(it, "source-drop", "main")["why"]
    do(it, "source-off", "main")
    assert seen(it)[0] == set()


@pytest.mark.parametrize("url", ["http://shop.example", "file:///etc", "https://a:b@shop.example", "https://shop.example:8443",
                                 "https://shop.example/?a", "https://shop.example/a b"])
def test_bad_addresses(it, far, url):
    assert do(it, "source-add", "远处", url=url, key=public(far.key))["state"] == "refused" and "远处" not in seen(it)[1]


@pytest.mark.parametrize("name", ["main", "官方来源", LINK, "a/b", "", "a b"])
def test_bad_names(it, far, name):
    do(it, "source-add", name, url=FAR, key=public(far.key))
    assert set(seen(it)[1]) == {"main"} and read(it.root / "available.json")["authors"] == []


def test_a_bad_key(it):
    assert "公钥" in do(it, "source-add", "远处", url=FAR, key="abc")["why"]


def test_an_old_slip_changes_nothing(it, far):
    assert do(it, "source-add", "远处", url=FAR, key=public(far.key), at=int(time.time()) - 900)["state"] == "refused" and set(seen(it)[1]) == {"main"}


def test_nobody_else_can_pose_as_the_framework(it, far, web, monkeypatch):
    """名字随便起，项目名照抄框架的，也不行。"""
    monkeypatch.setattr("make.CODE", __import__("make").CODE.replace("eavekit/eavekit-plugin-{name}", "eavekit/eavekit"))
    far.put("0.9.0")
    web.update({f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()})
    do(it, "source-add", "远处", url=FAR, key=public(far.key))
    assert {p["version"] for p in read(it.root / "available.json")["plugins"] if p["source"] == "远处"} == {"0.1.0"}


def test_a_slow_source_does_not_hold_the_others(it, far, monkeypatch):
    monkeypatch.setattr("eavekit_manager.installer.LOOK", 0)
    do(it, "source-add", "远处", url=FAR, key=public(far.key))
    assert seen(it)[1]["远处"]["state"] == "bad" and ("main", "mail") in seen(it)[0]


def test_the_framework_only_comes_from_written_sources(it, far, web):
    far.put_framework("9.0.0")
    web.update({f"{FAR}/{f.name}": f.read_bytes() for f in far.folder.iterdir() if f.is_file()})
    do(it, "source-add", "远处", url=FAR, key=public(far.key))
    assert ("远处", "notes") in seen(it)[0] and ("远处", "eavekit") not in seen(it)[0]


def test_names_for_people(tmp_path, shop, it, far):
    assert seen(it)[1]["main"]["title"] == "main" and "main 由服务器" in do(it, "source-drop", "main")["why"]
    named = Shops(tmp_path / "b", [Source("main", shop.source.url, shop.source.key, "自家的")])
    assert named.called("main") == "自家的" and named.called("没了的") == "没了的"
    join(it, "远处", public(far.key))
    assert it.slip(source="远处")["state"] == "done" and seen(it)[1]["远处"]["title"] == "远处"


# ---------------------------------------------------------------- 贴链接


def test_paste_from_someone_new(it, far, web):
    put(web, far)
    got = paste(it, "https://github.com/someone/notes")
    assert got["state"] == "refused" and (got["author"]["key"], got["author"]["mark"]) == (public(far.key), mark(public(far.key))) and not (it.root / "links").exists()
    assert do(it, "author-add", "某人", key=public(far.key))["state"] == "done"
    got = paste(it, "https://github.com/someone/notes/releases/tag/v1")
    assert got["state"] == "ready" and (got["name"], got["source"]) == ("notes", LINK)
    assert (LINK, "notes") not in seen(it)[0]  # 没装，不列
    assert it.slip(source=LINK, digest=got["digest"])["state"] == "done" and it.store.generation()["notes"]["source"] == LINK


def test_pasted_ones_learn_about_new_versions(it, far, web):
    put(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    it.slip(source=LINK, digest=paste(it, "https://github.com/someone/notes")["digest"])
    web.asked.clear()
    it.refresh()
    assert not any("/assets/" in u for u in web.asked)  # 还是那一个文件，不再下
    far.put("0.2.0")
    put(web, far, "v2", 9, "0.2.0")
    it.shops._asked.clear()
    it.refresh()
    assert {p["version"] for p in read(it.root / "available.json")["plugins"] if p["source"] == LINK} == {"0.1.0", "0.2.0"}
    assert it.slip(source=LINK, version="0.2.0")["state"] == "done"


def test_a_new_version_by_another_hand_is_not_taken(it, far, web):
    put(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    it.slip(source=LINK, digest=paste(it, "https://github.com/someone/notes")["digest"])
    far.put("0.2.0")
    far.key = Ed25519PrivateKey.generate()
    put(web, far, "v2", 9, "0.2.0")
    do(it, "author-add", "另一个", key=public(far.key))
    it.shops._asked.clear()
    it.refresh()
    got = read(it.root / "available.json")
    assert any("更换了名称或作者" in b for b in got["bad"]) and {p["version"] for p in got["plugins"] if p["source"] == LINK} == {"0.1.0"}


def test_a_broken_new_version_does_not_stop_the_rest(it, far, web, monkeypatch):
    put(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    it.slip(source=LINK, digest=paste(it, "https://github.com/someone/notes")["digest"])
    good, sig = web[f"{HUB}/assets/7"], web[f"{HUB}/assets/8"]
    at = good.index(b"plugin.json") + 40
    spoiled = good[:at] + b"\xff" * 30 + good[at + 30:]
    for data, seal in ((spoiled, sig), (good, b'{"key":' + b"[" * 300_000), (b"PK", sig)):
        put(web, far, asset=20)
        web |= {f"{HUB}/assets/20": data, f"{HUB}/assets/21": seal}
        it.shops._asked.clear()
        it.refresh()
        got = read(it.root / "available.json")
        assert any("更新失败" in b for b in got["bad"]) and ("main", "mail") in seen(it)[0]
    monkeypatch.setattr(it.shops, "paste", lambda *a: 1 / 0)
    it.shops._asked.clear()
    it.refresh()
    assert ("main", "mail") in seen(it)[0]


def test_looking_again_afterwards_cannot_undo_what_was_done(it, far, monkeypatch):
    monkeypatch.setattr(it.shops, "renew", lambda now: 1 / 0)
    assert it.slip(name="mail")["state"] == "done" and do(it, "source-add", "远处", url=FAR, key=public(far.key))["state"] == "done"


def test_another_author_cannot_take_over_by_link(it, far, web):
    """只贴一下别人签的同名同版本，不装，装着的那个以后还是看原来作者的。"""
    put(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    it.slip(source=LINK, digest=paste(it, "https://github.com/someone/notes")["digest"])
    other = Ed25519PrivateKey.generate()
    do(it, "author-add", "另一个", key=public(other))
    for version in ("0.1.0", "0.2.0"):
        far.put("0.2.0")
        data = next(far.folder.glob(f"notes-{version}*.eave")).read_bytes()
        web |= {f"{FAR}/x.eave": data, f"{FAR}/x.eave.sig": sign(data, other)}
        got = paste(it, f"{FAR}/x.eave")
        assert got["state"] == "refused" and "由 某人 签名，此插件包由 另一个 签名" in got["why"]
    assert [r["by"] for r in it.shops._rows()] == [public(far.key)]


def test_a_source_with_the_same_name_by_someone_else(it, far, web, tmp_path):
    """移除来源，再用同一个名字加别人的，老插件不会当成有新版。"""
    join(it, "远处", public(far.key))
    it.slip(source="远处")
    do(it, "source-drop", "远处")
    other = Shop(tmp_path / "other")
    other.put("0.2.0")
    web |= {f"{FAR}/{f.name}": f.read_bytes() for f in other.folder.iterdir() if f.is_file()}
    join(it, "远处", public(other.key))
    assert ("远处", "notes") not in seen(it)[0] and "其他作者的签名" in it.look(source="远处", version="0.2.0")["why"]
    it.slip(do="remove")
    assert it.slip(source="远处", version="0.2.0")["state"] == "done"


def test_a_plain_link(it, far, web):
    file = next(far.folder.glob("notes*.eave"))
    do(it, "author-add", "某人", key=public(far.key))
    assert "没有签名" in paste(it, f"{FAR}/{file.name}")["why"]
    web[f"{FAR}/{file.name}.sig"] = sign(file.read_bytes(), Ed25519PrivateKey.generate())
    assert "尚未受信任" in paste(it, f"{FAR}/{file.name}")["why"]
    web[f"{FAR}/{file.name}.sig"] = sign(file.read_bytes(), far.key)
    assert paste(it, f"{FAR}/{file.name}")["state"] == "ready"
    assert "下载失败" in paste(it, f"{FAR}/no.eave")["why"] and ".eave" in paste(it, f"{FAR}/index.html")["why"]


def test_dropping_the_author_drops_the_link(it, far, web):
    put(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    got = paste(it, "https://github.com/someone/notes")
    do(it, "author-drop", mark(public(far.key)), key=mark(public(far.key)))
    assert it.slip(source=LINK, digest=got["digest"])["state"] == "refused" and "notes" not in it.store.generation()


def test_a_release_with_two_packages_or_none(it, web):
    for names, why in ((["a.eave", "b.eave"], "多个插件包"), (["a.zip"], "没有 .eave"), (["a.eave"], "没有签名")):
        web[f"{HUB}/latest"] = json.dumps({"assets": [{"name": n, "id": i} for i, n in enumerate(names, 1)]}).encode()
        assert why in paste(it, "https://github.com/someone/notes")["why"]
    web[f"{HUB}/latest"] = b"[]"
    assert "无法识别" in paste(it, "https://github.com/someone/notes")["why"]
    assert "请输入 GitHub" in paste(it, "https://github.com/someone/notes/issues/1")["why"]


def test_signatures(far):
    data = next(far.folder.glob("notes*.eave")).read_bytes()
    good = sign(data, far.key)
    assert signed(data, good) == public(far.key)
    for bad in (b"", b"[]", b"{}", good.replace(b'"sign": "', b'"sign": "AA'), json.dumps({**json.loads(good), "key": public(Ed25519PrivateKey.generate())}).encode()):
        with pytest.raises(Refused):
            signed(data, bad)
    with pytest.raises(Refused):
        signed(data + b"x", good)


def test_a_source_cannot_be_called_link(tmp_path, shop):
    with pytest.raises(ValueError):
        Shops(tmp_path, [shop.source.__class__(LINK, "file:///x", "")])


# ---------------------------------------------------------------- 只连外面


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "172.18.0.2", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1%eth0", "fd00::1",
                                "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::", "::127.0.0.1", "fec0::1"])
def test_inside(ip):
    assert not net.is_public(ip)


def test_outside():
    assert net.is_public("1.1.1.1") and net.is_public("2606:4700:4700::1111")


def test_a_name_that_points_inside(monkeypatch):
    tried = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("1.1.1.1", 443)), (0, 0, 0, "", ("127.0.0.1", 443))])
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: tried.append(a))
    with pytest.raises(Refused, match="内网"):
        net.fetch_public("https://shop.example/x")
    assert tried == []


class Reply:
    def __init__(self, status=200, body=b"", to=None):
        self.status, self.body, self.to, self.length = status, body, to, 0

    def getheader(self, name):
        return self.to

    def read1(self, n):
        out, self.body = self.body[:n], self.body[n:]
        return out


@pytest.fixture
def line(monkeypatch):
    pages, asked = {}, []

    class Line:
        def __init__(self, host, **more):
            self.host = host

        def request(self, how, path, headers):
            asked.append(self.host + path)

        def getresponse(self):
            return pages[asked[-1]]

        def close(self):
            pass

        cut = close

    monkeypatch.setattr(net, "_Line", Line)
    return pages, asked


def test_jumps_are_checked_each_time(line):
    pages, asked = line
    pages |= {"a.example/": Reply(302, to="https://b.example/x"), "b.example/x": Reply(200, b"ok")}
    assert net.fetch_public("https://a.example") == b"ok" and asked == ["a.example/", "b.example/x"]
    for to in ("http://b.example/x", "file:///etc/passwd", "https://b.example:22/"):
        pages["a.example/"] = Reply(302, to=to)
        with pytest.raises(Refused, match="https"):
            net.fetch_public("https://a.example/")
    pages["a.example/"] = Reply(302, to="/")
    with pytest.raises(Refused, match="重定向"):
        net.fetch_public("https://a.example/")


def test_too_big(line):
    line[0]["a.example/"] = Reply(200, b"x" * 100)
    with pytest.raises(Refused, match="过大"):
        net.fetch_public("https://a.example/", most=50)


@pytest.fixture
def server(monkeypatch, tmp_path):
    """本机真的开一个 https，域名 shop.example 说是在外面，连过去时换成它。"""
    key, name, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "shop.example")]), datetime.datetime.now(datetime.UTC)
    cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
    cert = cert.not_valid_before(now - datetime.timedelta(1)).not_valid_after(now + datetime.timedelta(1))
    cert = cert.add_extension(x509.SubjectAlternativeName([x509.DNSName("shop.example")]), False).add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256())
    file, pem = tmp_path / "a.pem", serialization.Encoding.PEM
    file.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + cert.public_bytes(pem))

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            for _ in range(50 if self.path == "/slow" else 1):
                self.wfile.write(b"ok")
                self.wfile.flush()
                time.sleep(0.1 if self.path == "/slow" else 0)

        def log_message(self, *a):
            pass

    it = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    it.handle_error = lambda *a: None  # 被断开是意料中的
    safe = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    safe.load_cert_chain(file)
    it.socket = safe.wrap_socket(it.socket, server_side=True)
    threading.Thread(target=it.serve_forever, daemon=True).start()
    asked, trust = [], ssl.create_default_context
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))])
    monkeypatch.setattr(socket, "create_connection", lambda to, wait: asked.append(to) or _to(it.server_port, wait))
    monkeypatch.setattr(ssl, "create_default_context", lambda: trust(cafile=str(file)))
    yield asked
    it.shutdown()


def _to(port, wait):
    out = socket.socket()
    out.settimeout(wait)
    out.connect(("127.0.0.1", port))
    return out


def test_it_connects_to_the_address_it_checked(server):
    assert net.fetch_public("https://shop.example/a") == b"ok" and server == [("1.1.1.1", 443)]
    with pytest.raises(OSError, match="ertificate|certificate"):
        net.fetch_public("https://other.example/a")


def test_a_slow_one_is_cut(server, monkeypatch):
    monkeypatch.setattr(net, "SECONDS", 1)
    start = time.monotonic()
    with pytest.raises(OSError):
        net.fetch_public("https://shop.example/slow")
    assert time.monotonic() - start < 3


def test_too_slow_or_measured(server, monkeypatch):
    with pytest.raises(net.Slow) as e:
        net.fetch_public("https://shop.example/slow", least=(20480, 0.5))
    assert 0 < e.value.speed < 100
    probe = {"bytes": 1000, "timeout_ms": 1000}
    start = time.monotonic()
    assert 5 < net.speed_public("https://shop.example/slow", None, probe) < 100 and time.monotonic() - start < 3  # 到点了，按下到的算
    assert net.speed_public("https://shop.example/a", None, probe) > 0
    assert net.speed_public("https://shop.example/a", 1000, probe) == 0  # 大小对不上
    assert net.speed_public("https://other.example/a", None, probe) == 0
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.1", 443))])
    assert net.speed_public("https://shop.example/a", None, probe) == 0


@pytest.mark.parametrize("where", ["getaddrinfo", "create_connection"])
def test_time_runs_out_before_there_is_anything_to_cut(server, monkeypatch, where):
    """到点的时候还在解析或者在连，连上以后也不接着读。"""
    monkeypatch.setattr(net, "SECONDS", 0.5)
    real = getattr(socket, where)
    monkeypatch.setattr(socket, where, lambda *a, **k: time.sleep(0.8) or real(*a, **k))
    start = time.monotonic()
    with pytest.raises(OSError):
        net.fetch_public("https://shop.example/slow")
    assert time.monotonic() - start < 2
