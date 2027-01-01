"""安装命令：`eavekit install drive`、`eavekit install 作者/仓库@1.2.3`。只认写法，不当成系统命令运行。

官方插件只在官方来源里找。别人的先读仓库根目录的 eavekit-plugin.json，里面写着从哪里装、用哪把公钥。
这个文件没有签名，所以只从 GitHub 官方的地址直接读，不走镜像；写的公钥也要站长看过指纹才算数。
"""

import json
import re
from collections.abc import Callable
from typing import Any, NamedTuple

from .bundle import NAME, Refused
from .net import Missing, split

OURS = "eavekit"
SHORT = "eavekit-plugin-"
FILE = "eavekit-plugin.json"
MOST = 64 * 1024
SAYS = "无法识别。请输入 eavekit install 插件名、eavekit install 作者名/仓库名，或 https 链接"
HEAD = re.compile(r"eavekit\s+install\s+", re.I)
WHAT = re.compile(r"(?P<link>https://(?:www\.)?github\.com/)?(?:(?P<owner>[a-z0-9](?:-?[a-z0-9]){0,38})/)?(?P<repo>[a-z0-9_.-]{1,100}?)(?:\.git)?/?"
                  r"(?:@v?(?P<version>\d{1,6}\.\d{1,6}\.\d{1,6}))?", re.I | re.A)
CALLED = re.compile(r"[\w.-]{1,40}")
KEY = re.compile(r"[A-Za-z0-9+/]{43}=")


class Wanted(NamedTuple):
    owner: str  # 空的是官方插件
    repo: str
    version: str  # 空的是最新版
    full: bool  # 给的是完整的地址，不用再猜短名


def parse(text: str) -> Wanted | str:
    """命令要装什么。是别的链接就原样返回，照贴链接办。"""
    text = HEAD.sub("", text.strip(), count=1)
    got = WHAT.fullmatch(text)
    if not got or got["repo"] in (".", "..") or got["link"] and not got["owner"]:
        if text.lower().startswith("https://") and not re.search(r"\s", text):
            return text
        raise Refused(SAYS)
    owner, repo = got["owner"] or "", got["repo"]
    return Wanted("" if owner.lower() == OURS else owner, repo, got["version"] or "", bool(got["link"]))


def called(want: Wanted, name: str, project: str) -> bool:
    """官方来源里的这一个，是不是要找的。代号、仓库名、去掉开头的仓库名都行。"""
    owner, _, repo = project.lower().partition("/")
    return owner == OURS and want.repo.lower() in (name, repo, repo.removeprefix(SHORT))


def _ask(get: Callable[..., bytes], home: str) -> bytes:
    """默认分支上的那份。raw 连不上就问 GitHub 的接口，都是官方的。"""
    try:
        return get(f"https://raw.githubusercontent.com/{home}/HEAD/{FILE}", None, MOST, 15)
    except Missing:
        raise
    except OSError:
        return get(f"https://api.github.com/repos/{home}/contents/{FILE}", {"accept": "application/vnd.github.raw+json"}, MOST, 15)


def look(get: Callable[..., bytes], want: Wanted) -> dict[str, Any] | None:
    """仓库里写的 name、project、authors 和 source。给的是完整地址、仓库里又没有这个文件，返回空的。

    短名先当完整的仓库名找，没有这个仓库才补上开头再找。"""
    homes = [f"{want.owner}/{want.repo}"]
    if not want.full and not want.repo.lower().startswith(SHORT):
        homes.append(f"{want.owner}/{SHORT}{want.repo}")
    try:
        for home in homes:
            try:
                return _read(_ask(get, home), home)
            except Missing:
                pass
            if want.full:
                return None
            try:
                get(f"https://api.github.com/repos/{home}", {"accept": "application/vnd.github+json"}, 1024 * 1024, 15)
            except Missing:
                continue
            raise Refused(f"仓库 {home} 中没有 {FILE}，不能用命令安装，请向作者确认")
    except OSError as e:
        raise Refused(f"无法连接 GitHub：{e}。请稍后重试，或在“来源”中手动添加此作者的来源") from e
    raise Refused(f"没有找到仓库 {' 或 '.join(homes)}，请检查是否写错，或仓库是否公开")


def _read(data: bytes, home: str) -> dict[str, Any]:
    try:
        got = json.loads(data)
        name, project, source = got["name"], got["repository"], got.get("source")
        fine = got["format"] == 1 and isinstance(name, str) and NAME.fullmatch(name) and isinstance(project, str)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        fine = False
    if not fine:
        raise Refused(f"仓库 {home} 的 {FILE} 格式不正确，请联系作者")
    if project.lower() != f"https://github.com/{home}".lower():
        raise Refused(f"仓库 {home} 的 {FILE} 写的是其他仓库，不能安装")
    if source is None:
        raise Refused(f"{project.removeprefix('https://github.com/')} 没有提供安装来源，不能安装")
    shape = {"name": CALLED, "url": re.compile(r"https://\S{1,500}"), "key": KEY}
    if not isinstance(source, dict) or not all(isinstance(source.get(k), str) and how.fullmatch(source[k]) for k, how in shape.items()) or set("?#") & set(source["url"]):
        raise Refused(f"仓库 {home} 的 {FILE} 中，安装来源格式不正确，请联系作者")
    split(source["url"])
    return {"name": name, "project": project.removeprefix("https://github.com/"), "source": {"name": source["name"], "url": source["url"].rstrip("/"), "key": source["key"]}}
