"""一次把官方来源备好：去各个仓库取最新的发版包，打成插件包，列清单，签名。在有私钥的电脑上跑，不在服务器上。"""

import hashlib
import json
import re
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .bundle import FRAMEWORK, Refused, about, pack, publish

CORE = {"eavekit": FRAMEWORK, "manager": "eavekit/eavekit-plugin-manager"}  # 这两个名字只能是它们自己的


def repos(file: Path) -> list[str]:
    """清单文件里一行一个仓库，# 后面是说明。"""
    out = [x for line in file.read_text("utf-8").splitlines() if (x := line.partition("#")[0].strip())]
    if wrong := [x for x in out if not re.fullmatch(r"[\w.-]+/[\w.-]+", x)]:
        raise Refused(f"{'、'.join(wrong)} 格式应为“组织/仓库”")  # i18n: 命令行
    return out


def take(repo: str, folder: Path) -> None:
    """用 gh 取最新一版的安装包，私有仓库也行，要先登录过。"""
    got = subprocess.run(["gh", "release", "download", "-R", repo, "-D", str(folder), "-p", "*.whl", "-p", "*.tgz"], capture_output=True, text=True)
    if got.returncode:
        raise Refused(f"没有取到 {repo} 的发版：{got.stderr.strip()}")  # i18n: 命令行
    # 每一版改了什么，写在仓库里，不在安装包里。取打标签时的那一份，没有这个文件的写在说明里
    tag = subprocess.run(["gh", "release", "view", "-R", repo, "--json", "tagName", "-q", ".tagName"], capture_output=True, text=True)
    if tag.returncode:
        raise Refused(f"没有取到 {repo} 的版本：{tag.stderr.strip()}")  # i18n: 命令行
    log = subprocess.run(["gh", "api", f"repos/{repo}/contents/CHANGELOG.md?ref={tag.stdout.strip()}", "-H", "accept: application/vnd.github.raw"], capture_output=True)
    if log.returncode == 0:
        (folder / "CHANGELOG.md").write_bytes(log.stdout)
    elif b"404" not in log.stderr or repo == FRAMEWORK:  # 断网了不能当成没有
        raise Refused(f"没有取到 {repo} 的更新日志：{log.stderr.decode('utf-8', 'replace').strip()}")  # i18n: 命令行


def fill(shop: Path, at: Path, repo: str, packages: Path) -> None:
    """把一个仓库的发版包打进 at，前端的包按名字和版本配上。发过的版本不再动。包里写的项目不是这个仓库的不要，不然谁都能冒充别的插件。"""
    for wheel in sorted(packages.rglob("eavekit*.whl")):
        first, version = wheel.name.split("-")[:2]
        name, version = first.removeprefix("eavekit_"), version.split("+")[0]
        if (shop / f"{name}-{version}.eave").exists():
            continue
        web = next(iter(wheel.parent.glob(f"eavekit-{name.replace('_', '-')}-web-{version}.tgz")), None)
        file, data = pack(wheel, None if name == "eavekit" else web, next(iter(wheel.parent.glob("CHANGELOG.md")), None))
        if (told := about(data))["project"] != repo:
            raise Refused(f"{repo} 的发版里有 {file}，它写的项目是 {told['project'] or '空的'}，对不上")  # i18n: 命令行
        if (shop / file).exists() or (at / file).exists():
            raise Refused(f"{repo} 的发版里，{wheel.name} 其实是 {file}，已经有了")  # i18n: 命令行
        (at / file).write_bytes(data)


def _own_names(old: Iterable[Mapping[str, Any]], new: Iterable[Mapping[str, Any]]) -> None:
    """一个名字只归一个项目，被别的项目占去的，停下。早先签过、没写项目的不算占着，框架和插件管理的名字除外。"""
    out = dict(CORE)
    for r in [*(r for r in old if r["project"] or r["name"] in CORE), *new]:
        if out.setdefault(r["name"], r["project"]) != r["project"]:
            raise Refused(f"{r['name']} 是 {out[r['name']] or '没写项目的插件'} 的名字，{r['project'] or '没写项目的插件'} 不能用")  # i18n: 命令行


def stock(shop: Path, key: Ed25519PrivateKey, wanted: Iterable[str], agree: Callable[[list[dict[str, Any]]], bool]) -> tuple[list[str], int]:
    """全部取回来、打好，把要新签的给人看过，点了头才放进来源、签名。中间有一步不成，来源还是原来的样子。

    agree 拿到的是还没签过的每一个：name、version、project、sha256，first 是这个名字第一次放。自己放进文件夹还没签的也在里面。"""
    old = json.loads((shop / "index.json").read_text("utf-8"))["plugins"] if (shop / "index.json").is_file() else []
    with tempfile.TemporaryDirectory() as tmp:
        (at := Path(tmp) / "packed").mkdir()
        for n, repo in enumerate(wanted):
            (here := Path(tmp) / str(n)).mkdir()
            take(repo, here)
            if not any(here.glob("eavekit*.whl")):
                raise Refused(f"{repo} 最新的发版里没有安装包")  # i18n: 命令行
            fill(shop, at, repo, here)
        packed = sorted(at.iterdir())
        signed, known = {r["sha256"] for r in old}, {r["name"] for r in old}
        new = []
        for file in [*sorted(shop.glob("*.eave")), *packed]:
            told, sha = about(data := file.read_bytes()), hashlib.sha256(data).hexdigest()
            if sha not in signed:
                new.append({**{k: told[k] for k in ("name", "version", "project")}, "sha256": sha, "first": told["name"] not in known})
        _own_names(old, new)
        if new and not agree(new):
            raise Refused("没有签，来源还是原来的样子")  # i18n: 命令行
        shop.mkdir(parents=True, exist_ok=True)
        moved = []
        try:
            for file in packed:
                moved.append(to := shop / file.name)
                to.write_bytes(file.read_bytes())
            return [f.name for f in packed], publish(shop, key)
        except BaseException:
            for file in moved:
                file.unlink(missing_ok=True)
            raise
