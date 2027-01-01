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


def people(told: Any) -> list[str]:
    """GitHub 用户名，写得不对的整个不要。"""
    fine = isinstance(told, list | tuple) and len(told) <= MOST and all(isinstance(x, str) and USER.fullmatch(x) for x in told)
    return list(dict.fromkeys(told)) if fine else []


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
