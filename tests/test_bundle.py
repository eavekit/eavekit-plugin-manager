"""打包、签名和核对：不对的都装不上，而且说得出原因。"""

import base64
import io
import json
import zipfile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eavekit import PROTOCOL, icon
from make import ICON, framework, wheel

from eavekit_manager.bundle import Refused, Source, about, fetch, fetch_bundle, fits, framework_want, languages, pack, publish, read_index


def remake(data: bytes, change=None, add=None, told=None) -> bytes:
    """把包改一改再打上。"""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for f in old.namelist():
            body = old.read(f)
            if f == "plugin.json" and told:
                body = json.dumps({**json.loads(body), **told}).encode()
            new.writestr(f, body)
        for name, body in (add or {}).items():
            new.writestr(name, body)
    return out.getvalue()


def test_a_wheel_becomes_a_bundle(shop):
    name = shop.put("0.1.0", requires=("fastapi>=0.1", 'nothing-here>=1; extra == "dev"'))
    data = (shop.folder / name).read_bytes()
    told = about(data)
    assert name == "notes-0.1.0.eave" and told["title"] == "便签" and told["module"] == "eavekit_notes:Notes" and told["notes"] == "第 0.1.0 版。"
    assert told["requires"] == ["fastapi>=0.1"] and fits(told, PROTOCOL) == ([], []) and told["project"] == "eavekit/eavekit-plugin-notes"
    assert told["provides"] == ["notes.count", "notes.version"]
    assert pack(shop.work / "eavekit_notes-0.1.0+eave-py3-none-any.whl", shop.work / "eavekit-notes-web-0.1.0.tgz")[1] == data  # 再打一次一模一样
    listed = read_index(shop.source)
    assert listed["serial"] == 1 and fetch_bundle(shop.source, listed, "notes", "0.1.0") == data


def test_tags_are_listed_but_not_in_the_bundle(shop):
    """0.3.1 以前的见到 plugin.json 多一项就不肯装，标签只写进清单。以前的清单没有这一项，照样认。"""
    name = shop.put("0.1.0", tags=("内容", "工具"))
    assert "tags" not in about((shop.folder / name).read_bytes()) and read_index(shop.source)["plugins"][0]["tags"] == ["内容", "工具"]
    with pytest.raises(Refused, match="逗号"):
        shop.put("0.2.0", tags="内容")
    shop.put("0.3.0")
    assert [r["tags"] for r in read_index(shop.source)["plugins"]] == [["内容", "工具"], []]


def test_languages_come_from_both_halves(shop):
    """两边都翻译完整的才算，说不准的不写。plugin.json 里没有，旧版照样能装。"""
    shop.put("0.1.0")
    data = (shop.folder / "notes-0.1.0.eave").read_bytes()
    zh, en, half = b'{"a": "x", "b": "y"}', b'{"a": "A", "b": "B"}', b'{"a": "A", "b": ""}'

    def spoken(back, front):
        return languages(remake(data, add={**{f"py/eavekit_notes/locales/{k}.json": x for k, x in back.items()}, **{f"web/locales/{k}.json": x for k, x in front.items()}}))

    both = {"en": en, "zh-CN": zh, "ja": en}
    assert spoken(both, both) == ["zh-CN", "en", "ja"] and spoken({"zh-CN": zh}, both) == ["zh-CN"]
    assert spoken({**both, "en": half}, {"zh-CN": zh, "en": en}) == ["zh-CN"] == spoken({**both, "en": b"["}, {"zh-CN": zh, "en": en, "x_y": en})
    assert spoken(both, {"zh-CN": b"{}", "en": b"{}", "ja": b"[]"}) == ["zh-CN", "en"]  # 前端没有文字
    assert spoken({}, {}) == spoken(both, {}) == spoken({}, both) == spoken({"en": en}, {"en": en}) == spoken({"zh-CN": b"[]"}, both) == []
    put = remake(data, add={f"{top}/locales/{k}.json": x for top in ("py/eavekit_notes", "web") for k, x in both.items()}, told={"version": "0.2.0"})
    (shop.folder / "notes-0.2.0.eave").write_bytes(put)
    shop.publish()
    assert "languages" not in about(put) and [r.get("languages") for r in read_index(shop.source)["plugins"]] == [None, ["zh-CN", "en", "ja"]]


def test_icons_are_listed_clean_and_not_in_the_bundle(shop):
    """图标和标签一样只写进清单。没有的、不合要求的是空的，照样能装。"""
    name = shop.put("0.1.0")
    shop.put("0.1.0", name="clock")
    shop.put("0.1.0", name="lamp", extra={"eavekit_lamp/icon.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><script/></svg>'})
    rows = {r["name"]: r["icon"] for r in read_index(shop.source)["plugins"]}
    assert "icon" not in about((shop.folder / name).read_bytes())
    assert rows["notes"] == icon.clean(ICON) != "" and rows["clock"] == rows["lamp"] == ""


def test_reasons_it_does_not_fit(shop):
    shop.put("0.1.0", protocol="0.9", requires=("not-installed-anywhere>=1", "fastapi>=99", "eavekit>=9"))
    hard, soft = fits(read_index(shop.source)["plugins"][0], PROTOCOL)
    assert len(hard) == 2 and "未安装" in hard[0] and "先升级站点" in hard[1] and len(soft) == 1 and "协议 0.9" in soft[0]
    assert framework_want(read_index(shop.source)["plugins"][0]) == "eavekit/eavekit >=9"


def test_index_must_be_signed_fresh_and_not_older(shop):
    shop.put("0.1.0")
    source = shop.source
    other = base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode()
    with pytest.raises(Refused, match="签名无效"):
        read_index(Source("main", source.url, other))
    with pytest.raises(Refused, match="更旧"):
        read_index(source, last_serial=2)
    body = (shop.folder / "index.json").read_bytes()
    (shop.folder / "index.json").write_bytes(body.replace("便签".encode(), "便笺".encode()))
    with pytest.raises(Refused, match="签名无效"):
        read_index(source)
    shop.publish(days=-1)
    with pytest.raises(Refused, match="过期"):
        read_index(source)
    with pytest.raises(Refused, match="无法连接"):
        read_index(Source("main", "file:///nowhere", source.key))


def test_changed_bundle_is_refused(shop):
    name = shop.put("0.1.0")
    listed, file = read_index(shop.source), shop.folder / name
    file.write_bytes(remake(file.read_bytes(), told={"title": "坏的"}))
    with pytest.raises(Refused, match="不一致"):
        fetch_bundle(shop.source, listed, "notes", "0.1.0")
    with pytest.raises(Refused, match="没有 notes 9.9.9"):
        fetch_bundle(shop.source, listed, "notes", "9.9.9")
    with pytest.raises(Refused, match="发过了"):  # 同一版内容变了，发布时就不让
        publish(shop.folder, shop.key)


@pytest.mark.parametrize("path", [
    "../x.py", "/etc/x", "py/../../x", "py/eavekit_notes\\x.py", "x.py", "bin/x", "py/.hidden", "py//x", "py/sqlalchemy/__init__.py", "py/x.py", "web/a b.js",
])
def test_files_cannot_go_elsewhere_or_bring_other_packages(shop, path):
    data = (shop.folder / shop.put("0.1.0")).read_bytes()
    with pytest.raises(Refused):
        about(remake(data, add={path: "x"}))


def test_links_are_refused(shop):
    data = (shop.folder / shop.put("0.1.0")).read_bytes()
    out = io.BytesIO(data)
    with zipfile.ZipFile(out, "a") as z:
        link = zipfile.ZipInfo("web/link.js")
        link.external_attr = 0o120777 << 16
        z.writestr(link, "/etc/passwd")
    with pytest.raises(Refused):
        about(out.getvalue())


@pytest.mark.parametrize("told", [
    {"format": 1}, {"name": "Bad"}, {"name": 1}, {"version": "1"}, {"protocol": "x"}, {"module": "os:system.x"}, {"module": "a.b:C"}, {"requires": "x"}, {"more": 1},
    {"project": "x"}, {"depends": ["x"]}, {"depends": ["a/b ~1"]}, {"essential": 1}, {"provides": [1]},
])
def test_bad_plugin_json(shop, told):
    data = (shop.folder / shop.put("0.1.0")).read_bytes()
    with pytest.raises(Refused):
        about(remake(data, told=told))
    with pytest.raises(Refused):
        about(b"not a zip")


def test_packing_checks_the_plugin(shop, tmp_path):
    with pytest.raises(Refused, match="没有写 0.1.0"):
        file = wheel(tmp_path, "0.1.0", notes="x")
        with zipfile.ZipFile(file) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        with zipfile.ZipFile(file, "w") as z:
            for n, b in parts.items():
                z.writestr(n, b.replace("升级记录\n\n### 0.1.0".encode(), "升级记录\n\n### 0.0.9".encode()))
        pack(file)


def test_notes_come_from_the_changelog_first(tmp_path):
    (log := tmp_path / "CHANGELOG.md").write_text("## 0.1.10 - 今天\n\n十。\n\n## 0.1.1 - 昨天\n\n**升级**\n\n- 重启。\n", "utf-8")

    def notes(version, **more):
        return about(pack(wheel(tmp_path, version, **more), notes=log)[1])["notes"]

    assert notes("0.1.1") == "升级\n\n- 重启。" and notes("0.1.10") == "十。"
    assert notes("0.1.2", notes="写在说明里。") == "写在说明里。"  # 早先的版本


def test_framework_notes_old_and_new(tmp_path):
    file, log = framework(tmp_path, "0.1.99")
    assert about(pack(file, notes=log)[1])["notes"] == "跑得更快。"
    log.write_text("## 0.1.99 - 今天\n\n- 跑得更快。\n", "utf-8")
    assert about(pack(file, notes=log)[1])["notes"] == "- 跑得更快。"
    log.write_text("## 0.1.9 - 今天\n\n- 别的。\n", "utf-8")
    with pytest.raises(Refused, match="没有写 0.1.99"):
        pack(file, notes=log)


def test_sources_must_be_safe_addresses():
    for url in ("http://example.com", "ftp://x", "file://x", "https://"):
        with pytest.raises(ValueError):
            Source("main", url, "")
    with pytest.raises(OSError):
        fetch("file:///nowhere")


def test_what_is_read_must_be_written_out(tmp_path):
    file = wheel(tmp_path, "0.1.0")
    with zipfile.ZipFile(file) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(file, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b.replace(b"depends = ()", b"depends = tuple(sorted(()))"))
    with pytest.raises(Refused, match="depends 要直接写出来"):
        pack(file)


def test_packing_needs_the_project(tmp_path):
    file = wheel(tmp_path, "0.1.0")
    with zipfile.ZipFile(file) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(file, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b.replace(b'    project = "eavekit/eavekit-plugin-notes"\n', b""))
    with pytest.raises(Refused, match="要写 project"):
        pack(file)
