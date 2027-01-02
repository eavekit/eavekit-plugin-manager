"""插件包和来源。包是一个 zip，扩展名 .eave：plugin.json、py/ 里的代码、web/ 里打包好的前端、README.md。

来源是一个地址加一把公钥。来源给一份签过名的清单，写明每个包的哈希，所以包本身不用再签。
"""

import base64
import configparser
import hashlib
import http.client
import io
import json
import lzma
import re
import sys
import tarfile
import time
import urllib.request
import zipfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from email.parser import Parser
from importlib import metadata, util
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from eavekit import i18n, icon, wants, written
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from . import shots
from .credit import TONGUE, wrote
from .text import T, reason

NAME, VERSION = re.compile(r"[a-z][a-z0-9_]{0,39}"), re.compile(r"\d{1,6}\.\d{1,6}\.\d{1,6}")
MODULE = re.compile(r"[a-z][a-z0-9_]*:[A-Za-z][A-Za-z0-9_]*")
PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*(/[A-Za-z0-9_][A-Za-z0-9_.+-]*)*")
FRAMEWORK = "eavekit/eavekit"  # 框架自己的项目名，插件要哪几版框架也当成一条依赖
MOST, FILES = 50 * 1024 * 1024, 3000
LISTS = ("requires", *written.LISTS)
FIELDS = {"format", "name", "version", "title", "about", "protocol", "module", "python", "notes", "project", "essential", *LISTS}
LISTED = FIELDS - {"format", "module"}  # 清单里也有的，不用下载包就能先看装不装得上
# 标签不写进 plugin.json，从代码里读：0.3.1 以前的见到多出来的一项就不肯装，那样连更新到这一版都不行


class Refused(Exception):
    """不能装，原因可以直接给人看。"""


class Inside(Refused, OSError):
    """域名被解析到内网去了，不连。有别的线路的，当成这条连不上。"""


@dataclass(frozen=True)
class Source:
    """登记过的来源。url 是网址或 file:// 开头的文件夹，key 是它的公钥，base64。title 是给人看的名字，可以不写。"""

    name: str
    url: str
    key: str
    title: str = ""

    @property
    def called(self) -> str:
        """只有官方那几把公钥的来源才叫官方，站点自己写的叫自己的名字。"""
        from . import official

        return self.title or (T("source.official") if self.key in official.KEYS else self.name)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"https://.+|file:///.+|http://127\.0\.0\.1(:\d+)?(/.*)?", self.url):
            raise ValueError(f"来源 {self.name} 的地址要用 https:// 或 file://")  # i18n: 配置文件写错


def fetch(url: str, most: int = MOST) -> bytes:
    """取不到、取了一半，都抛 OSError。"""
    try:
        with urllib.request.urlopen(url, timeout=20) as r:  # noqa: S310  地址只来自配置文件
            data = r.read(most + 1)
    except http.client.HTTPException as e:
        raise OSError(T("net.cut", what=type(e).__name__)) from e
    if len(data) > most:
        raise Refused(T("net.large"))
    return data


# ---------------------------------------------------------------- 打包


def _logged(log: str, version: str) -> str:
    """CHANGELOG.md 里这一版写了什么，没写就是空。页面照原样显示文字，所以小标题去掉星号。早先框架的是一段一版。"""
    if got := re.search(rf"^## +{re.escape(version)}(?![\w.])[^\n]*\n(.*?)(?=^## |\Z)", log, re.M | re.S):
        return re.sub(r"^\*\*(.+?)\*\*$", r"\1", got[1].strip(), flags=re.M)
    ours = re.search(rf"^框架 {re.escape(version)}(?![\w.])[^：\n]*：(.+)$", log, re.M)  # i18n: 更新日志里的写法
    return ours[1].strip() if ours else ""


def _whats_new(readme: str, version: str, log: str = "") -> str:
    """这一版改了什么。先看更新日志，没有写的，看说明的「升级记录」：早先的版本写在那里。"""
    if new := _logged(log, version):
        return new
    got = re.search(rf"^### +{re.escape(version)}(?![\w.])[^\n]*\n(.*?)(?=^#{{2,3}} |\Z)", readme, re.M | re.S)
    if not got or not (told := got[1].strip()):
        raise Refused(f"更新日志和说明的升级记录里都没有写 {version} 改了什么")  # i18n: 命令行
    if "](CHANGELOG.md)" in told and "\n" not in told:  # 只有一句链接，在后台点不开
        raise Refused(f"{version} 的更新内容写在 CHANGELOG.md 里，要用 --notes 给它")  # i18n: 命令行
    return told


def pack(wheel: Path, web: Path | None = None, notes: Path | None = None) -> tuple[str, bytes]:
    """把发版时打好的后端安装包和前端安装包合成一个 .eave，返回（文件名，内容）。同样的输入打出来一模一样。

    插件类从安装包的入口点 eavekit.plugins 找，在 pyproject.toml 里写 [project.entry-points."eavekit.plugins"]。
    前端安装包里有 page.js 的，页面能在后台直接加载；没有的只装后端。
    notes 是仓库里的 CHANGELOG.md，安装包里没有它。框架一定要给，插件把更新内容写在说明里的可以不给。"""
    with zipfile.ZipFile(wheel) as z:
        inside = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    info = next(n.rsplit("/", 1)[0] for n in inside if n.endswith(".dist-info/METADATA"))
    told = Parser().parsestr(inside[f"{info}/METADATA"].decode("utf-8"))
    if told["Name"] == "eavekit":
        files = {f"py/{n}": data for n, data in inside.items() if not n.startswith(f"{info}/")}
        return _finish(_framework(told, inside["eavekit/protocol.py"].decode("utf-8"), notes), told, files, str(told.get_payload()))
    points = configparser.ConfigParser(delimiters=("=",))
    points.optionxform = str  # type: ignore[assignment,method-assign]
    points.read_string(inside.get(f"{info}/entry_points.txt", b"").decode("utf-8"))
    if not points.has_section("eavekit.plugins") or len(points["eavekit.plugins"]) != 1:
        raise Refused('安装包没有说插件类在哪，pyproject.toml 里要写一条 [project.entry-points."eavekit.plugins"]')  # i18n: 命令行
    name, module = next(iter(points["eavekit.plugins"].items()))
    home, _, kind = module.partition(":")
    files = {f"py/{n}": data for n, data in inside.items() if not n.startswith(f"{info}/")}
    try:
        const = written.constants(inside[f"{home.replace('.', '/')}/__init__.py"].decode("utf-8"), kind)
    except ValueError as e:
        raise Refused(str(e)) from None
    version = told["Version"].split("+")[0]
    if (const.get("name"), const.get("version")) != (name, version):
        raise Refused(f"入口点和安装包写的是 {name} {version}，代码里是 {const.get('name')} {const.get('version')}")  # i18n: 命令行
    readme = str(told.get_payload())
    if web:
        with tarfile.open(web) as t:
            shipped = {m.name.removeprefix("package/"): t.extractfile(m).read() for m in t.getmembers() if m.isfile()}  # type: ignore[union-attr]
        if "page.js" in shipped:
            files |= {f"web/{n}": data for n, data in shipped.items() if n != "package.json"}
    told_here = {"name": name, "version": version, "title": const.get("title", name), "protocol": const["protocol"], "module": module}
    told_here |= {"notes": _whats_new(readme, version, notes.read_text("utf-8") if notes else ""), "about": const.get("about", "")}
    if why := written.bad_tags(const.get("tags", ())):
        raise Refused(why)
    if not const.get("project"):
        raise Refused(f"插件 {name} 要写 project，比如 project = \"组织/仓库\"")  # i18n: 命令行
    told_here |= {"project": const.get("project", ""), "essential": const.get("essential", False), **{k: list(const.get(k, ())) for k in written.LISTS}}
    return _finish(told_here, told, files, readme)


def _framework(told: Any, code: str, notes: Path | None) -> dict[str, Any]:
    """框架自己也是一个包，只是没有插件类。"""
    if notes is None:
        raise Refused("打框架的包要用 --notes 给它的 CHANGELOG.md")  # i18n: 命令行
    got = re.search(r"^PROTOCOL = \((\d+), (\d+)\)", code, re.M)
    if not got:
        raise Refused("没有在 protocol.py 里找到协议版本")  # i18n: 命令行
    version = told["Version"].split("+")[0]
    return {"name": "eavekit", "version": version, "title": "屋檐框架", "protocol": f"{got[1]}.{got[2]}", "module": "eavekit:Kit",  # i18n: 存着的名称
            "notes": _whats_new("", version, notes.read_text("utf-8")), "project": FRAMEWORK, "essential": True, **{k: [] for k in written.LISTS}}


def _finish(mine: dict[str, Any], told: Any, files: dict[str, bytes], readme: str) -> tuple[str, bytes]:
    requires = [r for r in told.get_all("Requires-Dist") or [] if "extra ==" not in r]
    mine = {"format": 2, **mine, "about": mine.get("about") or told["Summary"] or "", "python": told["Requires-Python"] or "", "requires": requires}
    files |= {"README.md": readme.encode(), "plugin.json": json.dumps(mine, ensure_ascii=False, indent=1).encode()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(files):
            z.writestr(zipfile.ZipInfo(path, (2026, 1, 1, 0, 0, 0)), files[path], zipfile.ZIP_DEFLATED)
    data = out.getvalue()
    about(data)
    return f"{mine['name']}-{mine['version']}.eave", data


def publish(folder: Path, key: Ed25519PrivateKey, days: float = 90) -> int:
    """截图拿出来放进 shots/。把文件夹里的包列成清单并签名，返回这是第几份。每份的号都比上一份大，旧清单就不能再拿来冒充新的。"""
    rows, seen, pictures = [], set(), {}
    for file in sorted(folder.glob("*.eave")):
        data = file.read_bytes()
        told = about(data)
        if (which := (told["name"], told["version"])) in seen:
            raise Refused(f"有两个 {told['name']} {told['version']}")  # i18n: 命令行
        seen.add(which)
        shown = {"tags": tags(data), "icon": picture(data), "shots": list(mine := shots.inside(data))}
        if who := authors(data):
            shown["authors"] = who
        if spoken := languages(data):
            shown["languages"] = spoken
        rows.append({**{k: told[k] for k in sorted(LISTED)}, **shown, "file": file.name, "sha256": hashlib.sha256(data).hexdigest()})
        pictures |= mine
    old = json.loads((folder / "index.json").read_text("utf-8")) if (folder / "index.json").is_file() else {"serial": 0, "plugins": []}
    for row in rows:
        before = next((r for r in old["plugins"] if (r["name"], r["version"]) == (row["name"], row["version"])), row)
        if before["sha256"] != row["sha256"]:
            raise Refused(f"{row['name']} {row['version']} 发过了，内容却不一样。要改就发新的版本")  # i18n: 命令行
    for name, it in pictures.items():
        (folder / "shots").mkdir(exist_ok=True)
        (folder / "shots" / name).write_bytes(it)
    body = json.dumps({"format": 1, "serial": old["serial"] + 1, "until": int(time.time() + days * 86400), "plugins": rows}, ensure_ascii=False, indent=1).encode()
    (folder / "index.json").write_bytes(body)
    (folder / "index.sig").write_text(base64.b64encode(key.sign(body)).decode())
    return old["serial"] + 1


def sign(data: bytes, key: Ed25519PrivateKey) -> bytes:
    """给单独一个包签名，给贴链接装的人核对。放在包的旁边，名字后面加 .sig。"""
    about(data)
    who = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    return json.dumps({"key": who, "sign": base64.b64encode(key.sign(_mark(data))).decode()}).encode()


# ---------------------------------------------------------------- 核对


def _mark(data: bytes) -> bytes:
    """签的是这一句，和清单的签名不会混。"""
    return b"eave package\n" + hashlib.sha256(data).hexdigest().encode()


def signed(data: bytes, sign: bytes) -> str:
    """单独一个包是谁签的，返回他的公钥。认不认识他，由调用的人看。"""
    try:
        got = json.loads(sign)
        raw = base64.b64decode(got["key"], validate=True)
        Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(got["sign"], validate=True), _mark(data))
    except (InvalidSignature, ValueError, KeyError, TypeError, RecursionError) as e:
        raise Refused(T("pack.signature")) from e
    return base64.b64encode(raw).decode()


def about(data: bytes) -> dict[str, Any]:
    """读包里的 plugin.json，并查一遍文件，不让它写到别处去，也不让它带别人的包。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = z.infolist()
            if sum(f.file_size for f in files) > MOST or len(files) > FILES:
                raise Refused(T("pack.large"))
            if len({f.filename.lower() for f in files}) != len(files):
                raise Refused(T("pack.twice"))
            for f in files:
                top, _, rest = f.filename.partition("/")
                fine = PATH.fullmatch(f.filename) and (f.filename in ("plugin.json", "README.md") or top in ("py", "web") and rest)
                if not fine or (f.external_attr >> 16) & 0o170000 not in (0, 0o100000):
                    raise Refused(T("pack.file", file=f.filename))
            if z.testzip():  # 每个文件都解开核对一遍，后面再读就不会出错
                raise Refused(T("pack.broken"))
            told = json.loads(z.read("plugin.json"))
            if not isinstance(told, dict) or told.get("format") != 2 or set(told) != FIELDS or not isinstance(told["module"], str) or not MODULE.fullmatch(told["module"]):
                raise Refused(T("pack.format"))
            _well_written(told)
            home = told["module"].partition(":")[0]
            if {f.filename.split("/")[1] for f in files if f.filename.startswith("py/")} != {home} or f"py/{home}/__init__.py" not in z.namelist():
                raise Refused(T("pack.others", package=home))
    except (zipfile.BadZipFile, KeyError, ValueError, NotImplementedError, RuntimeError, zlib.error, lzma.LZMAError, EOFError, OSError) as e:
        raise Refused(T("pack.invalid")) from e
    return told


def tags(data: bytes) -> list[str]:
    """包里的插件给自己写的标签，about 查过的包才能交进来。没写、写错的是空的。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        home, _, kind = json.loads(z.read("plugin.json"))["module"].partition(":")
        try:
            got = written.constants(z.read(f"py/{home}/__init__.py").decode("utf-8"), kind).get("tags", ())
        except ValueError:  # 框架自己的包没有插件类
            return []
    return [] if written.bad_tags(got) else list(got)


def authors(data: bytes) -> list[str]:
    """包里的插件自己写的作者，about 查过的包才能交进来。和标签一样只写进清单。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        home, _, kind = json.loads(z.read("plugin.json"))["module"].partition(":")
        return wrote(z.read(f"py/{home}/__init__.py").decode("utf-8", "replace"), kind)


def languages(data: bytes) -> list[str]:
    """界面支持的语言，about 查过的包才能交进来。和标签一样只写进清单。

    前端和后端都有这种语言的文件，而且中文有的每一条它都有，才算。文件是空的 {} 表示这一边没有文字。没有语言文件的、包里没有前端的，说不准，是空的。"""
    def half(top: str) -> set[str]:
        keys = {}
        for n in z.namelist():
            if (got := re.fullmatch(rf"{top}/locales/([^/]+)\.json", n)) and TONGUE.fullmatch(got[1]):
                try:
                    told = json.loads(z.read(n))
                except (ValueError, RecursionError):
                    continue
                if isinstance(told, dict):
                    keys[got[1]] = {k for k, v in told.items() if isinstance(v, str) and v.strip()}
        source = keys.get(i18n.SOURCE)
        return {t for t, have in keys.items() if source <= have} if source is not None else set()

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        home = json.loads(z.read("plugin.json"))["module"].partition(":")[0]
        both = half(f"py/{re.escape(home)}") & half("web")
    return sorted(both, key=lambda t: (t != i18n.SOURCE, t))


def picture(data: bytes) -> str:
    """包里的图标，过滤过，about 查过的包才能交进来。和标签一样只写进清单。没有、不合要求的是空的。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        home = json.loads(z.read("plugin.json"))["module"].partition(":")[0]
        try:
            return icon.clean(z.read(f"py/{home}/icon.svg").decode("utf-8"))
        except (KeyError, UnicodeDecodeError):
            return ""


def _well_written(told: dict[str, Any]) -> None:
    """清单和 plugin.json 里都有的那些，写法对不对。后面会直接拿来比较和做文件夹名。"""
    try:
        texts = [told[k] for k in LISTED - {*LISTS, "essential"}] + [x for k in LISTS for x in (told[k] if isinstance(told[k], list) else [None])]
        if not all(isinstance(x, str) for x in texts) or not isinstance(told["essential"], bool):
            raise Refused(T("pack.info"))
        "".join(texts).encode()  # 半个字的，存不进文件
        if not NAME.fullmatch(told["name"]) or not VERSION.fullmatch(told["version"]) or not re.fullmatch(r"\d{1,6}\.\d{1,6}", told["protocol"]):
            raise Refused(T("pack.name"))
        if told["project"] and not wants.PROJECT.fullmatch(told["project"]):
            raise Refused(T("pack.project", name=told["name"]))
        SpecifierSet(told["python"])
        for line in told["requires"]:
            Requirement(line)
        for line in (*told["depends"], *told["suggests"]):
            wants.parse(line)
    except (KeyError, UnicodeEncodeError) as e:
        raise Refused(T("pack.info")) from e
    except (InvalidRequirement, InvalidSpecifier, ValueError) as e:
        raise Refused(T("pack.depends", name=told["name"], version=told["version"], why=f"{e}".partition("\n")[0])) from e


def _signer(keys: Sequence[str], sign: bytes, body: bytes) -> str:
    """是哪一把签的，都不是就抛错。"""
    raw = base64.b64decode(sign)
    for key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(raw, body)
            return key
        except InvalidSignature:
            pass
    raise InvalidSignature


def read_index(source: Source, last_serial: int = 0, get: Callable[[str], bytes] = fetch, later: Sequence[str] = ()) -> dict[str, Any]:
    """签名不对、过期、比上次旧，都不认。later 是备用的公钥，返回的 key 是签这一份的那把。换了一把，序号重新算：泄露的那把可能签过很大的序号。"""
    try:
        body, sign = get(f"{source.url}/index.json"), get(f"{source.url}/index.sig")
    except OSError as e:
        raise Refused(reason(e) if isinstance(e, Inside) else T("index.offline", source=source.called)) from e
    try:
        key = _signer((source.key, *later), sign, body)
    except (InvalidSignature, ValueError) as e:
        raise Refused(T("index.signature", source=source.called)) from e
    try:
        got = json.loads(body)
        if not isinstance(got["until"], int) or not isinstance(got["serial"], int):
            raise ValueError
        for row in got["plugins"]:
            _well_written(row)
            if not re.fullmatch(r"[a-z0-9_.-]+\.eave", row["file"]) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
                raise ValueError
    except Refused as e:
        raise Refused(T("index.wrong", source=source.called, why=reason(e))) from e
    except (ValueError, KeyError, TypeError) as e:
        raise Refused(T("index.format", source=source.called)) from e
    if got["until"] < time.time():
        raise Refused(T("index.expired", source=source.called))
    if key == source.key and got["serial"] < last_serial:
        raise Refused(T("index.older", source=source.called))
    return {**got, "key": key}


def fetch_bundle(source: Source, listed: dict[str, Any], name: str, version: str, get: Callable[[str], bytes] = fetch) -> bytes:
    row = next((r for r in listed["plugins"] if (r["name"], r["version"]) == (name, version)), None)
    if not row:
        raise Refused(T("index.missing", source=source.called, name=name, version=version))
    try:
        data = get(f"{source.url}/{row['file']}")
    except OSError as e:
        raise Refused(T("pack.download", source=source.called, name=name, version=version)) from e
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise Refused(T("pack.hash"))
    told = about(data)
    if any(told[k] != row[k] for k in LISTED):
        raise Refused(T("pack.differs"))
    return data


def framework_want(told: Mapping[str, Any]) -> str:
    """它要哪几版框架，写成依赖的样子，没写的是空的。"""
    for line in told.get("requires", ()):
        need = Requirement(line)
        if need.name.lower() == "eavekit":
            text = f"{FRAMEWORK} {','.join(sorted(map(str, need.specifier), reverse=True))}".strip()
            try:
                wants.parse(text)
                return text
            except ValueError:
                return ""
    return ""


def speaks(wants: str, protocol: Sequence[int]) -> bool:
    """写着要 wants 这一版协议的，在 protocol 下能不能用。"""
    major, minor = map(int, wants.split("."))
    return major == protocol[0] and minor <= protocol[1] and (major > 0 or minor == protocol[1])


def fits(told: Mapping[str, Any], protocol: Sequence[int]) -> tuple[list[str], list[str]]:
    """装不上的原因，两样都空就是能装。前一样没有办法；后一样只是版本对不上，站长可以强制。

    protocol 是现在用的框架的。它要哪几版框架，和别的依赖一起在 solve.py 里算。
    所有插件共用站点的环境，所以只看现有的包够不够，不替它另外装。"""
    hard, soft = [], []
    if not speaks(told["protocol"], protocol):
        soft.append(T("fits.protocol", want=told["protocol"], have=f"{protocol[0]}.{protocol[1]}"))
    python = ".".join(map(str, sys.version_info[:3]))
    if python not in SpecifierSet(told["python"]):
        hard.append(T("fits.python", want=told["python"], have=python))
    for line in told["requires"]:
        need = Requirement(line)
        if need.name.lower() == "eavekit" or need.marker and not need.marker.evaluate():
            continue
        try:
            have = metadata.version(need.name)
        except metadata.PackageNotFoundError:
            hard.append(T("fits.missing", package=need.name))
            continue
        if not need.specifier.contains(Version(have), prereleases=True):
            hard.append(T("fits.package", want=f"{need.name}{need.specifier}", have=have))
    return hard, soft


def taken(module: str) -> bool:
    """站点的环境里已经有同名的包，再装一份分不清用的是哪个。"""
    return util.find_spec(module.partition(":")[0]) is not None
