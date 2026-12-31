"""截图从包里走到市场里，和一条命令备好来源。"""

import base64
import hashlib
import shutil
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from make import framework, web, wheel
from test_installer import Fake

from eavekit_manager import installer, shelf, shots
from eavekit_manager.__main__ import main
from eavekit_manager.bundle import Refused, fetch, pack, read_index
from eavekit_manager.store import read

ONE, TWO = b"RIFF\x10\0\0\0WEBP" + b"1" * 50, b"\xff\xd8\xff" + b"2" * 50


@pytest.fixture(autouse=True)
def _paths(monkeypatch, tmp_path):
    monkeypatch.setenv("EXAMPLE_DATA", str(tmp_path / "data"))


def called(data, kind):
    return f"{hashlib.sha256(data).hexdigest()}.{kind}"


def test_shots_travel_with_the_package(shop, tmp_path, kit):
    at = "eavekit_notes/shots/"
    shop.put("0.1.0", extra={f"{at}1.webp": TWO + b"old"})
    shop.put("0.2.0", extra={f"{at}2.jpg": TWO, f"{at}1.webp": ONE, f"{at}3.webp": b"<svg onload=alert(1)>", f"{at}4.png": b"x" * 500_000})
    want = [called(ONE, "webp"), called(TWO, "jpg")]  # 不是图的、太大的不要
    it = Fake(tmp_path, [shop.source])
    it.refresh()
    rows = {p["version"]: p["shots"] for p in read(tmp_path / "available.json")["plugins"]}
    assert rows == {"0.2.0": want, "0.1.0": []} and {f.name for f in (tmp_path / "shots").iterdir()} == set(want)

    app = FastAPI()
    app.include_router(kit.router())
    me, nobody = TestClient(app, headers={"x-can": "manager:use"}), TestClient(app)
    got = me.get(f"/manager/shots/{want[0]}")
    assert got.content == ONE and got.headers["content-type"] == "image/webp" and got.headers["x-content-type-options"] == "nosniff"
    assert nobody.get(f"/manager/shots/{want[0]}").status_code == 401
    for bad in ("..%2fcurrent.json", "current.json", called(b"no", "webp"), want[0] + "x"):
        assert me.get(f"/manager/shots/{bad}").status_code == 404

    (shop.folder / "shots" / want[0]).write_bytes(TWO)  # 换了内容，指纹对不上，就当没有
    shutil.rmtree(tmp_path / "shots")
    it.refresh()
    assert {p["version"]: p["shots"] for p in read(tmp_path / "available.json")["plugins"]}["0.2.0"] == want[1:]


def test_old_sources_without_shots():
    assert shots.listed({}) == [] and shots.listed({"shots": "x"}) == [] and shots.listed({"shots": ["../x", 3]}) == []


def test_one_slow_source_does_not_hold_the_pictures_of_others(shop, tmp_path, monkeypatch):
    """清单先写出来；一家取得再慢，只花它自己那一份时间。图超过大小的，取的时候就停。"""
    shop.put("0.1.0", extra={"eavekit_notes/shots/1.webp": ONE})
    other = type(shop)(tmp_path / "other")
    other.put("0.1.0", name="mail", extra={"eavekit_mail/shots/1.webp": ONE + b"slow", "eavekit_mail/shots/2.webp": ONE + b"slower"})
    slow, seen, clock = replace(other.source, name="a"), [], [0.0]

    def get(url, most=0):
        if "/shots/" in url:
            seen.append((url, most, read(tmp_path / "available.json")))
            clock[0] += 40 if "/other/" in url else 0
        return fetch(url)

    monkeypatch.setattr(installer, "time", SimpleNamespace(time=time.time, time_ns=time.time_ns, sleep=time.sleep, monotonic=lambda: clock[0]))
    it = Fake(tmp_path, [slow, shop.source])
    it.get = get
    it.refresh()
    assert [("/other/" in u, most) for u, most, _ in seen] == [(True, 400_000), (False, 400_000)]
    first = seen[0][2]
    assert first["drawing"] and len(first["plugins"]) == 2 and not any(p["shots"] for p in first["plugins"])
    last = read(tmp_path / "available.json")
    assert not last["drawing"] and {p["name"]: len(p["shots"]) for p in last["plugins"]} == {"mail": 1, "notes": 1}


@pytest.fixture
def gh(monkeypatch):
    """假的 gh：{仓库: 往文件夹里放什么}。logs 是 {仓库: 更新日志}，没有的回 404。"""
    has = {}
    logs = has["logs"] = {}

    def run(what, **more):
        if what[1:3] == ["release", "view"]:
            return SimpleNamespace(returncode=0, stdout="v9\n", stderr="")
        if what[1] == "api":
            repo, _, rest = what[2].removeprefix("repos/").partition("/contents/")
            assert rest == "CHANGELOG.md?ref=v9"
            log = logs.get(repo, b"gh: Not Found (HTTP 404)")
            return SimpleNamespace(returncode=int(repo not in logs or log == b"offline"), stdout=log, stderr=log)
        if what[4] not in has:
            return SimpleNamespace(returncode=1, stderr="release not found")
        has[what[4]](Path(what[6]))
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(shelf.subprocess, "run", run)
    return has


NOTES = "eavekit/eavekit-plugin-notes"


def test_fill_the_shelf_in_one_go(shop, tmp_path, gh):
    gh[NOTES] = lambda at: (wheel(at, "0.3.0"), web(at, "0.3.0"))
    asked = []
    (listed := tmp_path / "shelf.txt").write_text(f"# 说明\n{NOTES}  # 便签\n\n")
    assert shelf.repos(listed) == [NOTES]
    assert shelf.stock(shop.folder, shop.key, [NOTES], lambda new: not asked.append(new)) == (["notes-0.3.0.eave"], 1)
    [row] = read_index(shop.source)["plugins"]
    assert asked == [[{"name": "notes", "version": "0.3.0", "project": NOTES, "sha256": row["sha256"], "first": True}]]
    assert shelf.stock(shop.folder, shop.key, [NOTES], pytest.fail) == ([], 2)  # 没有新的，也重新签一次，不用问
    listed.write_text("随便写的")
    with pytest.raises(Refused, match="组织/仓库"):
        shelf.repos(listed)


def test_the_shelf_takes_the_changelog_too(shop, gh):
    link = "见 [CHANGELOG.md](CHANGELOG.md)。"
    gh[NOTES] = lambda at: wheel(at, "0.3.0", notes=link)
    with pytest.raises(Refused, match="写在 CHANGELOG.md 里"):  # 说明里只有链接，仓库里又没有
        shelf.stock(shop.folder, shop.key, [NOTES], lambda new: True)
    gh["logs"][NOTES] = b"offline"
    with pytest.raises(Refused, match="没有取到 .* 的更新日志"):
        shelf.stock(shop.folder, shop.key, [NOTES], lambda new: True)
    gh["logs"][NOTES] = "# 更新日志\n\n## 0.3.0 - 2026-12-31\n\n**更新内容**\n\n- 能改颜色。\n\n## 0.2.0 - 2026-12-30\n\n旧的。\n".encode()
    shelf.stock(shop.folder, shop.key, [NOTES], lambda new: True)
    assert read_index(shop.source)["plugins"][0]["notes"] == "更新内容\n\n- 能改颜色。"


def test_the_shelf_stays_as_it_was_when_anything_is_wrong(shop, gh):
    gh[NOTES] = lambda at: wheel(at, "0.3.0")
    shelf.stock(shop.folder, shop.key, [NOTES], lambda new: True)
    was = {f.name: f.read_bytes() for f in shop.folder.rglob("*") if f.is_file()}
    evil = "eavekit/eavekit-plugin-evil"

    def fails(why, repos, agree=lambda new: True):
        with pytest.raises(Refused, match=why):
            shelf.stock(shop.folder, shop.key, repos, agree)
        assert {f.name: f.read_bytes() for f in shop.folder.rglob("*") if f.is_file()} == was

    gh[NOTES] = lambda at: wheel(at, "0.4.0")
    fails("nothing", [NOTES, "eavekit/nothing"])
    fails("没有签", [NOTES], lambda new: False)
    gh[NOTES] = lambda at: (wheel(at, "0.4.0"), wheel(at, "9.9.9", name="mail"))
    fails("对不上", [NOTES])  # 便签的发版里夹着别的插件
    gh[NOTES] = lambda at: (wheel(at, "0.4.0"), framework(at, "0.1.99"))
    fails("对不上", [NOTES])  # 夹着框架
    gh[NOTES] = lambda at: wheel(at, "0.3.0").rename(at / "eavekit_notes-0.5.0+eave-py3-none-any.whl")
    fails("已经有了", [NOTES])

    def posing(name):  # 项目写的是自己，名字是别人的
        def put(at):
            file = wheel(at, "9.9.9", name="mail")
            with zipfile.ZipFile(file) as z:
                inside = {n: z.read(n) for n in z.namelist()}
            file.unlink()
            with zipfile.ZipFile(at / "eavekit_evil-9.9.9+eave-py3-none-any.whl", "w") as z:
                for n, code in inside.items():
                    code = code.replace(b"eavekit/eavekit-plugin-mail", evil.encode()).replace(b'name = "mail"', f'name = "{name}"'.encode())
                    z.writestr(n, code.replace(b"mail = eavekit_mail", f"{name} = eavekit_mail".encode()))
        return put

    for name in ("notes", "manager", "eavekit"):
        gh[evil] = posing(name)
        fails("的名字", [evil])


def test_an_old_row_without_a_project_does_not_hold_the_name():
    def row(name, project=""):
        return {"name": name, "project": project}

    shelf._own_names([row("notes")], [row("notes", NOTES)])
    for old, new in (
        ([row("notes"), row("notes", NOTES)], [row("notes", "evil/notes")]), ([row("notes", NOTES)], [row("notes")]),
        ([row("manager")], []), ([], [row("eavekit", "evil/x")]),
    ):
        with pytest.raises(Refused, match="的名字"):
            shelf._own_names(old, new)


def test_packages_put_in_by_hand_are_shown_too(shop, gh):
    gh[NOTES] = lambda at: wheel(at, "0.3.0")
    name, data = pack(wheel(shop.work, "0.1.0", name="mail"))
    (shop.folder / name).write_bytes(data)
    asked = []
    shelf.stock(shop.folder, shop.key, [NOTES], lambda new: not asked.append([x["name"] for x in new]))
    assert asked == [["mail", "notes"]]


def test_the_command_signs_only_after_yes(shop, gh, tmp_path, monkeypatch, capsys):
    gh[NOTES] = lambda at: wheel(at, "0.3.0")
    (tmp_path / "shelf.txt").write_text(NOTES)
    (tmp_path / "key").write_text(base64.b64encode(shop.key.private_bytes_raw()).decode())
    monkeypatch.setattr("sys.argv", ["eavekit_manager", "shelf", str(tmp_path / "shelf.txt"), str(shop.folder), str(tmp_path / "key")])
    monkeypatch.setattr("builtins.input", lambda text: "")
    with pytest.raises(SystemExit, match="没有签"):
        main()
    assert f"notes 0.3.0  {NOTES}  第一次放" in capsys.readouterr().out and not list(shop.folder.iterdir())
    monkeypatch.setattr("builtins.input", lambda text: "yes")
    main()
    assert read_index(shop.source)["plugins"][0]["name"] == "notes"
