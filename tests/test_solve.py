"""要一起装哪些。只算，不碰磁盘。"""

import pytest

from eavekit_manager.bundle import Refused
from eavekit_manager.solve import SITE, Item, move_framework, solve, unused


def item(name, version="0.1.0", *depends, source="main", project=None, **more):
    row = {"protocol": more.pop("protocol", "0.1"), "python": ">=3.12", "requires": more.pop("requires", [])}
    return Item(name, version, source, name, project or f"x/{name}", tuple(depends), row=row, **more)


def go(target, have=(), offers=(), replace=None, prefer=None, force=False):
    got = solve(target, have, [target, *offers], replace or {}, prefer or {}, force)
    return [f"{x.name} {x.version}" for x, _ in got.items]


def test_brings_what_it_needs_in_order():
    a = item("a", "1.0.0", "x/b >=0.2", "x/c")
    offers = [item("b", "0.1.0"), item("b", "0.2.0", "x/c"), item("b", "0.3.0", "x/c"), item("c"), item("z")]
    assert go(a, [], offers) == ["c 0.1.0", "b 0.3.0", "a 1.0.0"]
    got = solve(a, [], [a, *offers], {}, {})
    assert [why for _, why in got.items] == ["a、b 要用它", "a 要用它", "你要装的"]
    assert go(a, [item("b", "0.2.0", "x/c"), item("c")], offers) == ["a 1.0.0"]  # 装着的够用就不动
    assert go(a, [item("b", "0.1.0"), item("c")], offers) == ["b 0.3.0", "a 1.0.0"]  # 不够的一起更新


def test_several_at_once_are_one_group():
    a, b, c = item("a", "1.0.0", "x/c >=0.2"), item("b", "1.0.0", "x/a"), item("c", "0.2.0")
    got = solve(b, [], [a, b, c], {}, {}, more=[a])
    assert [(x.name, why) for x, why in got.items] == [("c", "a 要用它"), ("a", "你要装的"), ("b", "你要装的")]
    with pytest.raises(Refused, match="a 要 x/c >=0.2，装 0.1.0 会弄坏它"):  # 两个都是点名要的，不替他换版本
        solve(a, [], [a, c, item("c", "0.1.0")], {}, {}, more=[item("c", "0.1.0")])


def test_stops_and_says_who_wants_what():
    a = item("a", "1.0.0", "x/b >=0.2")
    with pytest.raises(Refused, match="a 要 x/b >=0.2。登记过的来源里能用的一版也没有，来源里有的：0.1.0"):
        go(a, [], [item("b", "0.1.0")])
    with pytest.raises(Refused, match="来源里有的：没有"):
        go(a)
    with pytest.raises(Refused, match="绕成了圈：a → b → a"):
        go(a, [], [item("b", "0.2.0", "x/a")])
    with pytest.raises(Refused, match="可 b 0.2.0 装不上：它要 nothing-here"):
        go(a, [], [item("b", "0.2.0", requires=["nothing-here"])])
    with pytest.raises(Refused, match="自带的，现在是 0.1.0"):
        go(a, [item("b", source=SITE)], [item("b", "0.2.0")])


def test_never_breaks_or_downgrades_what_is_there():
    other, b = item("other", "1.0.0", "x/b <0.2"), item("b", "0.1.0")
    with pytest.raises(Refused, match="other 要 x/b <0.2"):  # 为了 a 把 b 换新，会弄坏 other
        go(item("a", "1.0.0", "x/b >=0.2"), [other, b], [item("b", "0.2.0")])
    with pytest.raises(Refused, match="装 0.2.0 会弄坏它"):
        go(item("b", "0.2.0"), [other, b])
    with pytest.raises(Refused, match="装着的是 0.3.0"):  # 不为了别人换旧
        go(item("a", "1.0.0", "x/b <0.2"), [item("b", "0.3.0")], [item("b", "0.1.0")])


def test_two_sources_and_look_alikes():
    a, b, b2 = item("a", "1.0.0", "x/b"), item("b"), item("b", "0.5.0", source="other")
    with pytest.raises(Refused, match="main、other 都有 x/b"):
        go(a, [], [b, b2])
    assert go(a, [], [b, b2], prefer={"x/b": "main"}) == ["b 0.1.0", "a 1.0.0"]
    assert go(a, [item("b", "0.0.1", source="other")], [b, b2]) == ["a 1.0.0"]
    with pytest.raises(Refused, match="另一个叫 b 的插件"):
        go(item("b", "9.0.0", project="evil/b"), [b])
    with pytest.raises(Refused, match="另一个叫 b 的插件"):
        go(a, [item("b", project="mine/b")], [b])


def test_replacing_only_when_the_site_says_so():
    a, mail, post = item("a", "1.0.0", "x/mail >=5"), item("mail", "5.0.0", provides=("mail",)), item("post", provides=("mail", "sms"))
    assert go(a, [], [mail, post], replace={"x/mail": "x/post"}) == ["post 0.1.0", "a 1.0.0"]
    assert go(a, [], [], replace={"x/mail": "site"}) == ["a 1.0.0"]
    with pytest.raises(Refused, match="顶替不了 x/mail，它不提供 mail"):
        go(a, [], [mail, item("post")], replace={"x/mail": "x/post"})


def test_force_only_loosens_its_own_ranges():
    a = item("a", "1.0.0", "x/b >=9")
    assert go(a, [item("b")], force=True) == ["a 1.0.0"]
    assert go(a, [], [item("b")], force=True) == ["b 0.1.0", "a 1.0.0"]  # 缺的照样要装
    with pytest.raises(Refused, match="会弄坏它"):
        go(item("b", "0.2.0"), [item("other", "1.0.0", "x/b <0.2"), item("b")], force=True)


def test_versions_that_never_fit_together():
    a = item("a", "1.0.0", "x/b", "x/c")
    with pytest.raises(Refused):
        go(a, [], [item("b", "1.0.0", "x/c <1"), item("c", "1.0.0", "x/b <1"), item("c", "0.1.0", "x/b <1"), item("b", "0.1.0", "x/c >=1")])


def test_suggestions_and_what_is_left_over():
    a = item("a", "1.0.0", suggests=("x/mail >=1", "x/there"))
    assert solve(a, [item("there")], [a], {}, {}).suggests == ["x/mail >=1"]
    have = [item("a", "1.0.0", "x/b"), item("b", "0.1.0", "x/c"), item("c"), item("d", "0.1.0", "x/c")]
    assert unused("a", have, ["b", "c"], {}) == ["b"] and unused("a", have[:3], ["b", "c"], {}) == ["b", "c"] and unused("a", have[:3], ["c"], {}) == []


# ---------------------------------------------------------------- 换框架

FW = "eavekit/eavekit"


def frame(version="0.1.99", source="main"):
    return item("eavekit", version, source=source, project=FW)


def move(have, offers=()):
    got = move_framework(frame(), [frame("0.1.12", SITE), *have], offers, {})
    return [f"{x.name} {x.version}" for x, _ in got.items], got.stops, got.unsure


def test_framework_update_says_who_will_stop():
    fine, silent = item("fine", "1.0.0", f"{FW} >=0.1.5,<0.2"), item("silent")
    old, user, maybe = item("old", "1.0.0", f"{FW} <0.1.50"), item("user", "1.0.0", f"{FW} >=0.1", "x/old"), item("maybe", suggests=("x/old",))
    items, stops, unsure = move([fine, silent, old, user, maybe])
    assert items == ["eavekit 0.1.99"] and unsure == ["silent", "maybe"]
    assert "来源里没有支持 0.1.99 的新版" in stops["old"][0] and stops["user"] == ("它要 x/old", "old") and set(stops) == {"old", "user"}


def test_one_forced_past_the_protocol_stops_too():
    odd = item("odd", "1.0.0", f"{FW} >=0.1", protocol="0.9")
    assert move([odd])[1] == {"odd": ("它要插件协议 0.9，来源里没有支持 0.1.99 的新版", "")}
    assert "odd" in move([item("odd", protocol="0.9")])[1]


def test_matching_new_versions_come_along():
    old = item("old", "1.0.0", f"{FW} <0.1.50")
    offers = [item("old", "1.1.0", f"{FW} <0.1.50"), *(item("old", v, f"{FW} >=0.1.60") for v in ("1.2.0", "1.3.0"))]
    offers.append(item("old", "9.0.0", f"{FW} >=0.1.60", source="other"))
    assert move([old], offers)[:2] == (["eavekit 0.1.99", "old 1.3.0"], {})
    picky = item("picky", "1.0.0", f"{FW} >=0.1", "x/old <1.3")  # 换新的那版别人受不了，就留着旧的先停
    items, stops, _ = move([old, picky], offers[:3])
    assert items == ["eavekit 0.1.99", "old 1.3.0"] and set(stops) == {"picky"}


def test_guards_and_the_site_s_own_block_it():
    for x, why in ((item("login", "1.0.0", f"{FW} <0.1.50", provides=("login",)), "后台就不能开门"),
                   (item("x", "1.0.0", f"{FW} <0.1.50", essential=True), "后台就不能开门"),
                   (item("x", "1.0.0", f"{FW} <0.1.50", source=SITE), "先更新站点")):
        with pytest.raises(Refused, match=why):
            move([x])


def test_one_already_down_does_not_block_the_framework():
    sad = item("sad", "1.0.0", f"{FW} <0.1.50", "x/gone", essential=True)
    got = move_framework(frame(), [frame("0.1.12", SITE), sad], [], {}, ["sad"])
    assert [x.name for x, _ in got.items] == ["eavekit"] and got.stops == {} and got.unsure == []


def test_a_plugin_may_bring_the_framework_along():
    a = item("a", "1.0.0", f"{FW} >=0.1.60")
    mine = frame("0.1.12", SITE)
    assert go(a, [mine], [frame("0.1.70"), frame()]) == ["eavekit 0.1.99", "a 1.0.0"]
    with pytest.raises(Refused, match="b 要 eavekit/eavekit <0.1.50"):  # 会弄坏别的，就要自己先去换框架，看清谁会停
        go(a, [mine, item("b", "1.0.0", f"{FW} <0.1.50")], [frame()])
    with pytest.raises(Refused, match="一版也没有"):  # 差得太多的不给换
        go(item("a", "1.0.0", f"{FW} >=0.2"), [mine], [frame("0.2.0")])


def test_one_that_never_fitted_does_not_block_the_rest():
    """强制装过的、本来就缺依赖的，不挡别人。"""
    forced, lacking, mail = item("notes", "1.0.0", "x/mail >=0.9"), item("sad", "1.0.0", "x/gone"), item("mail")
    have = [forced, lacking, mail]
    assert go(item("clock"), have) == ["clock 0.1.0"]
    assert go(item("mail", "0.1.1"), have) == ["mail 0.1.1"]
    with pytest.raises(Refused, match="user 要 x/mail <0.2"):  # 原来对得上的，照样不许弄坏
        go(item("mail", "0.2.0"), [*have, item("user", "1.0.0", "x/mail <0.2")])


def test_same_name_from_another_source_even_without_a_project():
    old = Item("mail", "0.1.0", "other", "mail")
    with pytest.raises(Refused, match="mail 是从 other 装的"):
        go(item("a", "1.0.0", "x/mail"), [old], [item("mail")])


def test_things_used_by_ability_are_not_left_over():
    have = [item("a", "1.0.0", "x/mail"), item("mail", provides=("mail",)), item("c", takes=("mail",))]
    assert unused("a", have, ["mail"], {}) == [] and unused("a", have[:2], ["mail"], {}) == ["mail"]
