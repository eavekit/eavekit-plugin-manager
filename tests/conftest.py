import sys
from pathlib import Path

import pytest
from eavekit import testing
from make import Shop

from eavekit_manager import LiveKit, Manager
from eavekit_manager.live import meta

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))


@pytest.fixture
def shop(tmp_path):
    return Shop(tmp_path)


@pytest.fixture
def host(tmp_path):
    it = testing.Site(tmp_path, {"step_up"})
    meta.drop_all(it.engine())  # MySQL 的库几个测试共用，上一个停用的不能留给下一个
    yield it
    it.engine().dispose()


@pytest.fixture
def kit(host, tmp_path):
    it = LiveKit(host, [Manager(tmp_path)])
    it.prepare()
    it.start()
    yield it
    it.stop()


@pytest.fixture
def site(host):
    return host
