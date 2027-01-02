"""插件是谁写的、源码在哪、有没有审核过。官方清单里的以清单为准，别的都是插件自己写的，要照实说明。

只拼出 GitHub 的网址给人点，不去问 GitHub。
"""

import ast
import re
from collections.abc import Mapping
from typing import Any

from eavekit import wants

USER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
MOST = 20
TONGUE = re.compile(r"[a-z]{2,3}(-[A-Z][a-z]{3})?(-[A-Z]{2})?")  # 语言代码，例如 zh-CN、en


def people(told: Any) -> list[str]:
    """GitHub 用户名，写得不对的整个不要。"""
    fine = isinstance(told, list | tuple) and len(told) <= MOST and all(isinstance(x, str) and USER.fullmatch(x) for x in told)
    return list(dict.fromkeys(told)) if fine else []


def _line(x: Any, most: int) -> bool:
    return isinstance(x, str) and 0 < len(x) <= most and x.isprintable()


def tongues(told: Any) -> dict[str, dict[str, Any]]:
    """清单里其他语言的名称、说明和搜索关键词，{语言: {title, about, keywords}}。写得不对的那一项不要。"""
    out = {}
    for k, x in list(told.items())[:MOST] if isinstance(told, dict) else ():
        if TONGUE.fullmatch(k) and isinstance(x, dict):
            words = x.get("keywords")
            mine = {n: x[n] for n, most in (("title", 40), ("about", 200)) if _line(x.get(n), most)}
            mine["keywords"] = [w for w in words if _line(w, 40)][:30] if isinstance(words, list) else []
            out[k] = mine
    return out


def languages(told: Any) -> list[str]:
    """清单里写的界面语言，例如 ["zh-CN", "en"]。以前的清单没有，写得不对的整个不要，都是空的。"""
    fine = isinstance(told, list) and len(told) <= MOST and all(isinstance(x, str) and TONGUE.fullmatch(x) for x in told)
    return list(dict.fromkeys(told)) if fine else []


def tag_names(told: Any) -> dict[str, dict[str, str]]:
    """清单里的标签表，{标签: {语言: 名称}}，顺序就是显示的顺序。"""
    fine = {k: x for k, x in list(told.items())[:50] if _line(k, 12) and isinstance(x, dict)} if isinstance(told, dict) else {}
    return {k: {t: v for t, v in x.items() if TONGUE.fullmatch(t) and _line(v, 20)} for k, x in fine.items()}


def wrote(code: str, kind: str) -> list[str]:
    """插件类里直接写着的 authors。没写、写错的是空的。"""
    try:
        nodes = ast.parse(code).body
    except (SyntaxError, ValueError, RecursionError):
        return []
    for node in nodes:
        if isinstance(node, ast.ClassDef) and node.name == kind:
            for line in node.body:
                if isinstance(line, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "authors" for t in line.targets):
                    try:
                        return people(ast.literal_eval(line.value))
                    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                        return []
    return []


def credit(told: Mapping[str, Any], kind: str) -> dict[str, Any]:
    """给页面看的。kind 是 official（官方清单里的，页面标“已审核”）、site（站点自带，或来源写在配置文件里）、other（别的）。"""
    project = told.get("project", "")
    there = isinstance(project, str) and wants.PROJECT.fullmatch(project)
    return {"authors": people(told.get("authors")), "repository": f"https://github.com/{project}" if there else "", "kind": kind}
