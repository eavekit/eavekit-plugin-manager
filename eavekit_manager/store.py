"""装在磁盘上的插件，和两边传话用的条子。

plugins/、generations/ 和别的清单只有安装的一方写；ask/ 是后台写的，只放“想做什么”和“服务起没起来”。
每个包一个文件夹，装好就不再改。“一代”是一份清单，写着每个插件用哪个包，换版本就是换到新的一代，退回就是换回旧的。
"""

import io
import json
import os
import secrets
import shutil
import stat
import time
import zipfile
from collections.abc import Collection
from pathlib import Path
from typing import Any

from .text import pack, spoken, unpack, words

SMALL = 64 * 1024
MANY = 20  # 一次最多点名装几个
FRESH = 300  # 确认过的事，过这么多秒还没人做就作废


def _settle(folder: Path) -> None:
    """文件夹里多了、少了、改了名，落到盘上。"""
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _put(file: Path, data: bytes) -> None:
    with file.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def write(file: Path, what: Any, new: bool = False) -> bool:
    """先写临时文件再改名，断电也不会留下半份。new 是只在还没有时才写，已经有了返回假。"""
    temp = file.with_name(f".{file.name}.{os.getpid()}.{secrets.token_hex(4)}")
    try:
        _put(temp, json.dumps(what, ensure_ascii=False, indent=1).encode())
        temp.chmod(0o644)
        if new:
            try:
                os.link(temp, file)
            except FileExistsError:
                return False
        else:
            temp.replace(file)
        _settle(file.parent)
        return True
    finally:
        temp.unlink(missing_ok=True)


def read(file: Path, default: Any = None) -> Any:
    try:
        return json.loads(file.read_text("utf-8"))
    except FileNotFoundError:
        return default


def read_slip(file: Path) -> dict[str, Any]:
    """读后台写的条子。那边可能被攻破，所以不跟着链接走，不是普通文件的、太大的、不是条子的都当没有。"""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return {}
    try:
        data = os.read(fd, SMALL + 1) if stat.S_ISREG(os.fstat(fd).st_mode) else b""
        got = json.loads(data) if len(data) <= SMALL else {}
    except (OSError, ValueError, RecursionError):
        return {}
    finally:
        os.close(fd)
    return got if isinstance(got, dict) else {}


def drop(file: Path) -> None:
    """扔掉一张条子，那里放的是文件夹也扔。"""
    try:
        file.unlink(missing_ok=True)
    except OSError:
        shutil.rmtree(file, ignore_errors=True)


class Store:
    def __init__(self, root: Path) -> None:
        self.root, self.plugins, self.slips = root, root / "plugins", root / "ask"
        self.job, self.look, self.wish = self.slips / "job.json", self.slips / "refresh.json", self.slips / "plan.json"

    def make(self) -> None:
        """建好文件夹，由安装的一方做。"""
        for d in (self.plugins, self.root / "generations", self.root / "gone", self.slips):
            d.mkdir(parents=True, exist_ok=True)

    # ---------------- 包 ----------------

    @staticmethod
    def folder(which: dict[str, str]) -> str:
        """文件夹名带着包的哈希：同一个版本号换了内容，也不会用到旧的那份。"""
        return f"{which['version']}-{which['sha256'][:12]}"

    def home(self, name: str, which: dict[str, str]) -> Path:
        return self.plugins / name / self.folder(which)

    def about(self, name: str, which: dict[str, str]) -> dict[str, Any]:
        return read(self.home(name, which) / "plugin.json", {})

    def unpack(self, name: str, which: dict[str, str], data: bytes) -> None:
        """解开并落到盘上，再改成正式的名字。已经有一样的就不动，对不上的重新解。"""
        home = self.home(name, which)
        with zipfile.ZipFile(io.BytesIO(data)) as z:  # 文件名在 bundle.about 里查过
            files = {f: z.read(f) for f in z.namelist()}
        if home.is_dir() and {p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file() and "__pycache__" not in p.parts} == set(files):
            if all((home / f).read_bytes() == body for f, body in files.items()):
                return
        home.parent.mkdir(exist_ok=True)
        temp = home.with_name(f".{home.name}.{os.getpid()}")
        shutil.rmtree(temp, ignore_errors=True)
        for f, body in files.items():
            (temp / f).parent.mkdir(parents=True, exist_ok=True)
            (temp / f).write_bytes(body)
        for f in files:  # 都写完再一起落盘，比写一个落一个快
            _settle(temp / f)
        for d in (*(p for p in temp.rglob("*") if p.is_dir()), temp):
            _settle(d)
        shutil.rmtree(home, ignore_errors=True)
        temp.rename(home)
        _settle(home.parent)

    # ---------------- 哪一代 ----------------

    @property
    def current(self) -> int:
        return read(self.root / "current.json", 0)

    def use(self, number: int) -> None:
        write(self.root / "current.json", number)

    def generation(self, number: int | None = None) -> dict[str, dict[str, str]]:
        """{插件名: {version, source, sha256, auto, force}}。auto 是当初顺带装上的；force 是强制加载，写着两个版本。"""
        return read(self.root / "generations" / f"{self.current if number is None else number}.json", {})

    def gone(self, number: int | None = None) -> list[str]:
        """这一代里卸掉了哪些内置的。单独放一个文件夹：退回旧版站点时，旧的不认识它，内置的就都回来，数据还在。"""
        return read(self.root / "gone" / f"{self.current if number is None else number}.json", [])

    def add(self, plugins: dict[str, dict[str, str]], gone: Collection[str] | None = None) -> int:
        """gone 不写就和现在这一代一样。"""
        gone = sorted(self.gone() if gone is None else gone)
        number = max([0, *(int(f.stem) for f in (self.root / "generations").glob("[0-9]*.json"))]) + 1
        (self.root / "gone").mkdir(exist_ok=True)
        write(self.root / "gone" / f"{number}.json", gone)  # 先写它，不然断在中间，卸掉的又回来了
        write(self.root / "generations" / f"{number}.json", plugins)
        return number

    def built_in(self, names: Collection[str]) -> list[str]:
        """这几样不用后台更新过的，换回镜像里自带的，返回真的换了哪些。调用时管安装的不能在跑。"""
        now = self.generation()
        if gone := [n for n in names if n in now]:
            old, new = self.current, self.add({n: x for n, x in now.items() if n not in gone})
            self.use(new)
            if (want := read(self.root / "want.json", {})).get("run") == old:  # 守着服务的开机先照这张来
                write(self.root / "want.json", {**want, "id": f"{time.time_ns()}", "run": new, "mark": "", "must": ""})
        return gone

    def tidy(self, keep: int = 5) -> None:
        """只留最近几代用到的代码。"""
        now = self.current
        numbers = sorted((int(f.stem) for f in (self.root / "generations").glob("[0-9]*.json")), reverse=True)
        stay = {now, *[n for n in numbers if n <= now][:keep]}
        used = {self.home(name, x) for n in stay for name, x in self.generation(n).items()}
        for n in set(numbers) - stay:
            (self.root / "generations" / f"{n}.json").unlink()
            (self.root / "gone" / f"{n}.json").unlink(missing_ok=True)
        for home in self.plugins.glob("*/*"):
            if home not in used:
                shutil.rmtree(home, ignore_errors=True)

    # ---------------- 传话 ----------------

    def ask(self, **what: Any) -> str:
        """后台留一张条子，返回它的编号，结果里会带着。上一张还没取走就返回空，不会盖掉它。"""
        slip = {"id": secrets.token_hex(8), "at": int(time.time()), **what}
        if write(self.job, slip, new=True):
            return slip["id"]
        old = read_slip(self.job).get("at")
        if not isinstance(old, int) or time.time() - old > FRESH:  # 安装的一方没在跑，留下的已经作废
            drop(self.job)
            if write(self.job, slip, new=True):
                return slip["id"]
        return ""

    def open(self, mark: str) -> None:
        """这次换上的已经对外开过门了。由服务自己记，每次换版本的记号都不一样。"""
        write(self.slips / "opened.json", {"mark": mark})

    def fail(self, mark: str, why: str) -> None:
        """这次换上的为什么不开门，由服务自己记，给页面看。"""
        write(self.slips / "failed.json", {"mark": mark, "why": why[:1000], "other": {k: x[:1000] for k, x in spoken(why).items()}})

    def failed(self, mark: str) -> str:
        got = read_slip(self.slips / "failed.json")
        if got.get("mark") != mark:
            return ""
        other = got.get("other")  # 旧版写的没有
        return words(str(got.get("why") or "")[:1000], {str(k): str(x)[:1000] for k, x in other.items()} if isinstance(other, dict) else {})

    def opened(self, mark: str) -> bool:
        return read_slip(self.slips / "opened.json").get("mark") == mark

    def plan(self, **what: Any) -> str:
        """后台想先看看要装哪些。还没确认，后来的盖掉先来的就好。"""
        slip = {"id": secrets.token_hex(8), "at": int(time.time()), **what}
        write(self.wish, slip)
        return slip["id"]

    def planned(self) -> dict[str, Any]:
        return unpack(read(self.root / "plan.json", {}))

    def tell(self, **what: Any) -> None:
        write(self.root / "result.json", pack(what))

    def told(self) -> dict[str, Any]:
        return unpack(read(self.root / "result.json", {}))
