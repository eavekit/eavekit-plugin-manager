"""从哪条线路下：镜像不可信，给错了东西、给一页报错、慢、不通，都换下一条，一样不对的不装。"""

import hashlib
import json
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from make import Shop
from test_installer import Fake
from test_shops import do, join, paste, public, seen

from eavekit_manager import lines
from eavekit_manager.bundle import Inside, Refused, sign
from eavekit_manager.net import Missing, Slow
from eavekit_manager.roads import Roads
from eavekit_manager.shops import LINK
from eavekit_manager.store import read, write

PAGE, FILE = "https://github.com/someone/notes", "https://github.com/someone/notes/releases/download/v1/notes.eave"
API = "https://api.github.com/repos/someone/notes/releases"
LIST = {"schema": 1, "version": 5, "sources": [{
    "id": "github", "name": "GitHub", "bases": {"release": "https://github.com/", "raw": "https://raw.githubusercontent.com/"},
    "mirrors": [{"id": f"{x}.example", "name": x, "urls": {"release": f"https://{x}.example/{{url}}", "raw": f"https://{x}.example/{{url}}"}} for x in ("a", "b")]}]}
BASE = "https://raw.githubusercontent.com/someone/shop/main"
HOME = "https://www.example.com/dl/lines.json"


class Net(dict):
    """网上的东西。值是函数的就调它，可以抛错。"""

    def __init__(self):
        self.asked, self.speeds, self.measured = [], {}, []

    def __call__(self, url, headers=None, most=0, seconds=None, least=None):
        self.asked.append(url)
        if url not in self:
            raise Missing("回了 404")
        return self[url](least) if callable(self[url]) else self[url]

    def measure(self, url, size, probe):
        self.measured.append(url)
        return next((n for host, n in self.speeds.items() if url.startswith(f"https://{host}/")), 0)


@pytest.fixture
def web():
    out = Net()
    out[HOME] = json.dumps(LIST).encode()
    out.speeds = {"github.com": 20_000, "a.example": 300_000, "b.example": 100_000}
    return out


@pytest.fixture
def roads(tmp_path, web):
    return Roads(tmp_path, HOME, web, web.measure)


def take(roads, web, data=b"x" * 1000, **at):
    """at 是哪条线路给什么，没写的照给。"""
    for x in ("github", "a", "b"):
        web[FILE if x == "github" else f"https://{x}.example/{FILE}"] = at.get(x, data)
    web.asked.clear()
    return roads.take(FILE, len(data), hashlib.sha256(data).hexdigest(), time.monotonic() + 60)


def hosts(web):
    return [u.split("/")[2] for u in web.asked if u != HOME]


def test_cases_from_the_agreement():
    """和约定里的例子一条条对，抄来的这份没有走样。"""
    cases = json.loads(Path(__file__).with_name("lines_cases.json").read_text("utf-8"))
    assert cases["ways"] and cases["order"]
    for c in cases["ways"]:
        got = [{k: w[k] for k in ("id", "url")} for w in lines.ways(lines.read(json.dumps(c["list"])), c["urls"])]
        assert got == c["ways"], c["说明"]


def test_the_fastest_goes_first_and_is_remembered(roads, web):
    assert take(roads, web) == b"x" * 1000 and hosts(web) == ["a.example"] and len(web.measured) == 3
    take(roads, web)
    assert len(web.measured) == 3  # 一天之内不再测
    got = read(roads.file)
    assert [tuple(x.values()) for x in got["lines"]] == [("direct", "直连", 20_000), ("a.example", "a", 300_000), ("b.example", "b", 100_000)]
    write(roads.file, {**got, "at": time.time() - 90_000})
    take(roads, web)
    assert len(web.measured) == 6


def gone(least):
    raise OSError("连不上")


def inside(least):
    raise Inside("a.example 位于内网，禁止连接")


@pytest.mark.parametrize("bad", [b"y" * 1000, b"<html>", b"", gone, inside])
def test_a_mirror_that_lies_is_passed_over(roads, web, bad):
    assert take(roads, web, a=bad) == b"x" * 1000 and hosts(web) == ["a.example", "b.example"]
    assert take(roads, web, a=bad) == b"x" * 1000 and len(web.measured) == 6  # 出过错，重新测


def test_after_measuring_again_nobody_is_held_back(roads, web):
    take(roads, web, a=gone)
    roads.test()
    take(roads, web)
    assert hosts(web) == ["a.example"]


def test_measured_fine_but_never_delivers(roads, web):
    """测速通、真下载不通的，歇着的时候排最后，不会每次都先等它。"""
    take(roads, web, a=gone)
    take(roads, web, a=gone)
    assert hosts(web) == ["b.example"]


def test_nobody_has_it(roads, web):
    with pytest.raises(OSError, match="不一致"):
        take(roads, web, github=b"z" * 1000, a=b"y" * 1000, b=gone)
    assert hosts(web) == ["a.example", "b.example", "github.com"]


def test_slow_ones_are_changed_but_not_given_up(roads, web):
    """慢的先换掉；别的都不行，回到其中最快的那条慢慢下完。"""
    def slow(speed):
        def run(least):
            if least:
                raise Slow("太慢了", speed)
            return b"x" * 1000
        return run

    assert take(roads, web, a=slow(900)) == b"x" * 1000 and hosts(web) == ["a.example", "b.example"]
    assert take(roads, web, a=slow(500), b=slow(900), github=gone) == b"x" * 1000
    assert hosts(web) == ["a.example", "b.example", "github.com", "b.example"]


def test_a_chosen_line_is_the_only_one(roads, web):
    roads.choose("b.example")
    take(roads, web)
    assert hosts(web) == ["b.example"] and not web.measured
    with pytest.raises(OSError):
        take(roads, web, b=gone)
    assert hosts(web) == ["b.example"]
    roads.choose("direct")
    take(roads, web)
    assert hosts(web) == ["github.com"]
    with pytest.raises(Refused):
        roads.choose("c.example")
    roads.choose("b.example")
    less = json.loads(json.dumps(LIST))
    less["version"], less["sources"][0]["mirrors"] = 6, less["sources"][0]["mirrors"][:1]
    web[HOME], roads._next = json.dumps(less).encode(), 0
    with pytest.raises(Refused, match="改为“自动”"):
        take(roads, web)


def test_the_list(roads, web, tmp_path):
    roads.look()
    roads.look()
    assert web.asked == [HOME] and roads._lines()["version"] == 5  # 六小时内不再取
    for bad in (gone, b"<html>", b"\xff", b"[" * 60_000):
        web[HOME], roads._next = bad, 0
        roads.look()
        assert roads._lines()["version"] == 5
    roads.kept.write_text("坏了")
    roads.file.write_text("坏了")
    roads.look()
    assert roads._lines()["sources"]  # 自带的那份
    alone = Net()
    Roads(tmp_path / "eave", "", alone, alone.measure)._lines()
    assert alone.asked == []


def test_nothing_to_measure_with(roads):
    with pytest.raises(Refused, match="无法测试"):
        roads.test()


# ---------------------------------------------------------------- 接到安装上


@pytest.fixture
def far(tmp_path):
    shop = Shop(tmp_path / "far")
    shop.put("0.1.0")
    return shop


@pytest.fixture
def it(tmp_path, shop, web, monkeypatch):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))
    shop.put("0.1.0", name="mail")
    out = Fake(tmp_path / "eave", [shop.source])
    out.shops.get, out.shops.roads = web, Roads(out.root, HOME, web, web.measure)
    return out


def release(web, far, digest=True, by=None):
    data = next(far.folder.glob("notes-0.1.0*.eave")).read_bytes()
    seal, rows = sign(data, by or far.key), []
    for n, (name, body) in enumerate({"notes.eave": data, "notes.eave.sig": seal}.items(), 7):
        url = f"{PAGE}/releases/download/v1/{name}"
        rows.append({"name": name, "id": n, "size": len(body), "browser_download_url": url, "digest": f"sha256:{hashlib.sha256(body).hexdigest()}" if digest else None})
        web |= {url: gone, f"https://a.example/{url}": body, f"https://b.example/{url}": body, f"{API}/assets/{n}": body}
    web |= dict.fromkeys((f"{API}/latest", f"{API}/tags/v1"), json.dumps({"assets": rows}).encode())
    return data


@pytest.mark.parametrize("url", [PAGE, FILE])
def test_install_from_a_mirror(it, web, far, url):
    release(web, far)
    do(it, "author-add", "某人", key=public(far.key))
    web.asked.clear()
    got = paste(it, url)
    assert got["state"] == "ready" and it.slip(source=LINK, digest=got["digest"])["state"] == "done"
    first = {"raw.githubusercontent.com"} if url == PAGE else set()  # 给的是仓库，先看里面有没有写来源，没有才去发布页找
    assert {h for h in hosts(web)} == {"api.github.com", "a.example", *first}


def test_a_mirror_cannot_bring_its_own_author(it, web, far):
    """镜像把包和签名都换成自己的：指纹和 GitHub 说的对不上，连这个作者是谁都不会问。"""
    release(web, far)
    own = Ed25519PrivateKey.generate()
    fake = next(far.folder.glob("notes-0.1.0*.eave")).read_bytes() + b"!"
    for x in ("a", "b"):
        web |= {f"https://{x}.example/{FILE}": fake, f"https://{x}.example/{FILE}.sig": sign(fake, own)}
    got = paste(it, PAGE)
    assert got["state"] == "refused" and "author" not in got and "下载失败" in got["why"]


def test_without_a_digest_it_goes_straight(it, web, far):
    release(web, far, digest=False)
    do(it, "author-add", "某人", key=public(far.key))
    web.asked.clear()
    assert paste(it, PAGE)["state"] == "ready" and set(hosts(web)) == {"raw.githubusercontent.com", "api.github.com"}


def test_a_source_kept_on_github(it, web, far):
    """来源放在 GitHub 上的，直连不上也看得到、装得上；镜像给错了就用下一条的。"""
    base = BASE
    web.speeds["raw.githubusercontent.com"] = 0
    for f in far.folder.iterdir():
        if f.is_file():
            web |= {f"https://a.example/{base}/{f.name}": b"<html>", f"https://b.example/{base}/{f.name}": f.read_bytes()}
    assert join(it, "远处", public(far.key), base) is None
    assert ("远处", "notes") in seen(it)[0] and it.slip(source="远处")["state"] == "done"
    assert set(web.measured) >= {f"{base}/index.json", f"https://a.example/{base}/index.json"}


def spread(web, far, *hosts):
    """把来源现在的样子放到这几条线路上。"""
    for f in far.folder.rglob("*"):
        if f.is_file():
            at = f"{BASE}/{f.relative_to(far.folder).as_posix()}"
            web |= {at if x == "direct" else f"https://{x}.example/{at}": f.read_bytes() for x in hosts}


def versions(it):
    it.refresh()
    return {p["version"] for p in read(it.root / "available.json")["plugins"] if p["source"] == "远处"}


def test_an_old_list_from_a_mirror_hides_nothing(it, web, far):
    """镜像最快，给的是旧清单，签名是真的：直连有新的，要看到新的。"""
    spread(web, far, "direct", "a", "b")
    assert join(it, "远处", public(far.key), BASE) is None and versions(it) == {"0.1.0"}
    far.put("0.2.0")
    spread(web, far, "direct")
    assert versions(it) == {"0.1.0", "0.2.0"}
    do(it, "line", "a.example")
    assert versions(it) == {"0.1.0", "0.2.0"}  # 选定了镜像，清单也先直连


@pytest.mark.parametrize("bad", [gone, inside])
def test_the_newest_list_among_mirrors(it, web, far, bad):
    """直连连不上，或者域名被解析到内网去了，都问镜像。"""
    spread(web, far, "a", "b")
    web |= {f"{BASE}/index.json": bad}
    join(it, "远处", public(far.key), BASE)
    far.put("0.2.0")
    spread(web, far, "b")
    assert versions(it) == {"0.1.0", "0.2.0"}
    do(it, "line", "direct")
    assert versions(it) == set() and seen(it)[1]["远处"]["state"] == "bad"  # 只许直连，就不问镜像


def test_a_wrong_list_is_not_covered_up(it, web, far):
    """直连连得上，清单自己不对，不拿镜像的来顶。"""
    spread(web, far, "a", "b")
    web |= {f"{BASE}/index.json": b"{}", f"{BASE}/index.sig": b"x"}
    join(it, "远处", public(far.key), BASE)
    assert "签名无效" in seen(it)[1]["远处"]["why"]


def test_a_wrong_picture_is_taken_from_the_next_line(it, web, far):
    picture = b"RIFF\x04\x00\x00\x00WEBPVP8 "
    far.put("0.2.0", extra={"eavekit_notes/shots/1.webp": picture})
    name = f"{hashlib.sha256(picture).hexdigest()}.webp"
    spread(web, far, "direct", "a", "b")
    web[f"https://a.example/{BASE}/shots/{name}"] = b"<html>"
    join(it, "远处", public(far.key), BASE)
    assert (it.root / "shots" / name).read_bytes() == picture


@pytest.mark.parametrize("bad", [gone, inside])
def test_a_plain_link_works_when_github_will_not_say(it, web, far, bad):
    """api.github.com 连不上或次数用完了，直接贴的包地址照旧直连。"""
    release(web, far)
    data = next(far.folder.glob("notes-0.1.0*.eave")).read_bytes()
    web |= {f"{API}/tags/v1": bad, FILE: data, f"{FILE}.sig": sign(data, far.key)}
    do(it, "author-add", "某人", key=public(far.key))
    web.asked.clear()
    assert paste(it, FILE)["state"] == "ready" and set(hosts(web)) == {"api.github.com", "github.com"}


def test_slips_for_lines(it, web, far):
    it.refresh()
    assert do(it, "line-test", "")["state"] == "refused"
    assert do(it, "line", "a.example")["state"] == "done" and read(it.root / "roads.json")["mirror"] == "a.example"
    for bad in ("c.example", "../x", "", 3, None):
        assert do(it, "line", bad)["state"] == "refused" and read(it.root / "roads.json")["mirror"] == "a.example"
    release(web, far)
    paste(it, PAGE)
    web.measured.clear()
    assert do(it, "line-test", "")["state"] == "done" and len(web.measured) == 3
    assert it.asked == []  # 服务没停过
