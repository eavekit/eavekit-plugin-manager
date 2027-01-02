"""每个插件都要过的，一般不用改。"""

import json
import re
import tomllib
from pathlib import Path

from eavekit import check

from eavekit_manager import LiveKit, Manager

ROOT = Path(__file__).parent.parent


def test_easy_to_maintain(kit):
    # lines.py 是从别的项目抄来的工具，要改去源头改。它的报错只进日志，界面上的由 roads.py 说
    assert [x for x in check.problems(kit) if not x.startswith("manager：lines.py:")] == []


def test_same_version_everywhere():
    here = Manager.version
    assert tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"] == f"{here}+eave"
    assert json.loads((ROOT / "web/package.json").read_text("utf-8"))["version"] == here
    assert f"protocol: '{Manager.protocol}'" in (ROOT / "web/index.js").read_text("utf-8")


def test_changelog():
    """最新一段就是当前版本，每个版本都有更新内容、升级和回退三项。发布说明直接取这里的文字。"""
    parts = re.split(r"^## +", (ROOT / "CHANGELOG.md").read_text("utf-8"), flags=re.M)[1:]
    assert re.match(rf"{re.escape(Manager.version)} - (\d{{4}}-\d{{2}}-\d{{2}}|未发布)\n", parts[0])
    for part in parts:
        assert re.findall(r"^\*\*(.+)\*\*$", part, re.M) == ["更新内容", "升级", "回退"], part.splitlines()[0]


def test_english_readme():
    """和中文版一节对一节，接口、权限和版本号一样，链接的文件都在。"""
    zh, en = ((ROOT / f).read_text("utf-8") for f in ("README.md", "README.en.md"))
    assert re.findall(r"^#+(?= )", zh, re.M) == re.findall(r"^#+(?= )", en, re.M)
    for same in (r"^### ([\d.]+)$", r"^\| (`(?:GET|POST) [^`]+`|`\w+:\w+`) \|", r"^\s*```(\w*)$"):
        assert re.findall(same, zh, re.M) == re.findall(same, en, re.M), same
    assert "(README.en.md)" in zh and "(README.md)" in en
    assert all((ROOT / x).exists() for x in re.findall(r"\]\(((?!https?:|#)[^)#]+)", zh + en))


def test_can_be_made_without_arguments():
    """以后要能在后台安装，创建时不能要参数。站点非传不可的，删掉这条，并在说明里写清楚。"""
    assert Manager().name == "manager"


def test_upgrade_twice_and_stop_twice(kit, site):
    kit.prepare()
    kit.check()
    kit.stop()
    kit.start()
    again = LiveKit(site, [Manager()])
    assert again.pending() == []
