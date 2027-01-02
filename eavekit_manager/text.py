"""后端的文字：T("键", 参数=值)。中英文在 locales/ 里，键和参数要一样，检查工具会核对。

安装的一方不知道谁在看，所以它写文件时把中文和其他语言一起写上（pack），后台读的时候再接起来（unpack），按看的人选。
中文还在原来的地方，旧版后台照样能读；多出来的一项叫 said，旧版不看它。"""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from eavekit import i18n

from .credit import tongues

T = i18n.of(__package__)


class Words(i18n.Text):
    """各种语言都已经写好的文字，例如清单里的插件名称，和从文件里读回来的。"""

    words: Mapping[str, str]

    def to(self, lang: str) -> str:
        return self.words.get(i18n.near(lang, (i18n.SOURCE, *self.words)), str(self))


def words(text: str, others: Mapping[str, str]) -> str:
    """text 是中文，others 是 {语言: 文字}。没有别的语言就还是原来的。"""
    if not text or not (others := {k: x for k, x in others.items() if k != i18n.SOURCE and x}):
        return text
    out = Words(text)
    out.words = others
    return out


def spoken(text: str) -> dict[str, str]:
    """这句话的其他语言，{语言: 文字}，和中文一样的不算。"""
    if not isinstance(text, i18n.Text):
        return {}
    have = text.words if hasattr(text, "words") else text.catalog
    return {k: said for k in have if k != i18n.SOURCE and (said := text.to(k)) != text}


def named(row: Mapping[str, Any], what: str = "title", other: Any = None) -> str:
    """清单里一行的名称或说明，带上它写着的其他语言。other 是它自己没写时用的。"""
    text = row.get(what, "")
    if isinstance(text, i18n.Text):
        return text
    return words(text, {k: x.get(what, "") for k, x in tongues(row.get("i18n") or other).items()})


def reason(e: BaseException) -> str:
    """报错的那句话。str(e) 出来的只剩中文，不能再换语言。"""
    return e.args[0] if len(e.args) == 1 and isinstance(e.args[0], i18n.Text) else str(e)


def both(some: Sequence[str]) -> str:
    """几句话连起来。"""
    out = some[0] if some else ""
    for x in some[1:]:
        out = T("both", first=out, then=x)
    return out


def pack(what: Mapping[str, Any]) -> dict[str, Any]:
    """写进文件以前调：said 是 [在哪里, {语言: 文字}]，一条能换语言的文字一项。"""
    def walk(x: Any, at: tuple[Any, ...]) -> Iterator[list[Any]]:
        if isinstance(x, i18n.Text):
            if other := spoken(x):
                yield [at, other]
        elif isinstance(x, Mapping):
            for k, v in x.items():
                yield from walk(v, (*at, k))
        elif isinstance(x, list | tuple):
            for n, v in enumerate(x):
                yield from walk(v, (*at, n))

    said = list(walk(what, ()))
    return {**what, "said": said} if said else {**what}


def unpack(what: dict[str, Any]) -> dict[str, Any]:
    """读出来以后调，把文字接回去。没有 said 的是旧版写的，只有中文。"""
    for one in what.pop("said", ()):
        try:
            (*way, last), other = one
            here: Any = what
            for k in way:
                here = here[k]
            here[last] = words(here[last], other)
        except (LookupError, TypeError, ValueError, AttributeError):  # 对不上就留着中文
            continue
    return what
