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
from .text import T, reason

OURS = "eavekit"
SHORT = "eavekit-plugin-"
FILE = "eavekit-plugin.json"
MOST = 64 * 1024
SAYS = T("command.unknown")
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
            raise Refused(T("command.no_file", repo=home, file=FILE))
    except OSError as e:
        raise Refused(T("command.offline", why=reason(e))) from e
    raise Refused(T("command.no_repo", first=homes[0], second=homes[-1], two=len(homes) > 1))


def _read(data: bytes, home: str) -> dict[str, Any]:
    try:
        got = json.loads(data)
        name, project, source = got["name"], got["repository"], got.get("source")
        fine = got["format"] == 1 and isinstance(name, str) and NAME.fullmatch(name) and isinstance(project, str)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        fine = False
    if not fine:
        raise Refused(T("command.bad_file", repo=home, file=FILE))
    if project.lower() != f"https://github.com/{home}".lower():
        raise Refused(T("command.other_repo", repo=home, file=FILE))
    if source is None:
        raise Refused(T("command.no_source", repo=project.removeprefix("https://github.com/")))
    shape = {"name": CALLED, "url": re.compile(r"https://\S{1,500}"), "key": KEY}
    if not isinstance(source, dict) or not all(isinstance(source.get(k), str) and how.fullmatch(source[k]) for k, how in shape.items()) or set("?#") & set(source["url"]):
        raise Refused(T("command.bad_source", repo=home, file=FILE))
    split(source["url"])
    return {"name": name, "project": project.removeprefix("https://github.com/"), "source": {"name": source["name"], "url": source["url"].rstrip("/"), "key": source["key"]}}
