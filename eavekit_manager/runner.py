"""守着服务的一方：占住端口，按安装的一方说的，起第几代或者先停下。端口一直不放，换版本那几秒新来的请求会等着，不会被拒绝；正用着的旧连接会断，页面再问一次就好。

它只有平时的数据库账号，代码文件夹对它是只读的，能写的只有 ask/。
"""

import http.client
import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .site import HEALTH
from .store import Store, read, write

log = logging.getLogger("eavekit.runner")
BOOT = str(Path(__file__).with_name("boot.py"))


class Runner:
    def __init__(self, module: str, root: Path, host: str, port: int, wait: float = 30) -> None:
        self.module, self.root, self.store, self.wait = module, root, Store(root), wait
        self.sock = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET, backlog=512)
        near = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)  # noqa: S104
        self.near = f"[{near}]" if ":" in near else near
        self._probe = secrets.token_hex(16)
        self._ask = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 问自己的服务，不走代理
        self.port = self.sock.getsockname()[1]
        self.child: subprocess.Popen | None = None
        self.done = threading.Event()
        self._did: object = None  # 上次照哪张条子做的
        self._number: int | None = None  # 该开着第几代，空的是该停着
        self._again, self._mark, self._shut = 0.0, "", False
        self.broken: list[str] = []  # 跑着的服务说哪些插件没启动
        # 上次换到一半就断了的，等安装的一方收拾完、说了新的话再开门，不照旧的那句开
        self._stale = read(root / "want.json", {}).get("id") if (root / "changing.json").exists() else None
        self._say("", "starting")

    def start(self, number: int, mark: str = "", must: str = "") -> bool:
        """起第几代，等它说起来了。must 是有一个没启动就不许开门的，几个用逗号隔开。"""
        self.stop()
        fd = self.sock.fileno()
        run = [sys.executable, BOOT, "serve", self.module, str(self.root), str(number), str(fd), mark, must]
        self.child = subprocess.Popen(run, pass_fds=[fd], env={**os.environ, "EAVEKIT_PROBE": self._probe})
        ask = urllib.request.Request(f"http://{self.near}:{self.port}{HEALTH}", headers={"x-eavekit-probe": self._probe})
        until = time.monotonic() + self.wait
        while time.monotonic() < until and self.child.poll() is None and not self.done.is_set():
            try:
                with self._ask.open(ask, timeout=2) as r:
                    got = json.load(r)
                if got.get("generation") == number:
                    self.broken = got.get("broken", [])
                    return True
            except (OSError, ValueError, http.client.HTTPException):
                pass
            time.sleep(0.05)
        return False

    def shut(self) -> None:
        """门上只留一句“暂时关着”，不让请求一直挂着。"""
        self.stop()
        fd = self.sock.fileno()
        self.child, self._shut = subprocess.Popen([sys.executable, BOOT, "closed", str(fd)], pass_fds=[fd]), True

    def stop(self) -> None:
        self._shut = False
        if self.child and self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(45)  # 框架自己停插件最多 30 秒，别抢在它前面
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()

    def _say(self, slip: str, state: str) -> None:
        self.store.slips.mkdir(parents=True, exist_ok=True)
        write(self.store.slips / "runner.json", {"id": slip, "state": state, "broken": self.broken if state == "up" else []})

    def step(self) -> None:
        want = read(self.root / "want.json")
        if want is None or want["id"] == self._stale:
            return
        if want["id"] != self._did:
            self._did, self._number, self._mark = want["id"], want["run"], want.get("mark", "")
            self.stop()
            state = "stopped"
            if self._number is not None:
                state = "up" if self.start(self._number, self._mark, want.get("must", "")) else "failed"
            self._say(want["id"], state)
            if state == "failed" or want.get("shut"):
                self.shut()  # 安装的一方接着会说怎么办，这期间来的人先看到一句话
                self._again = time.monotonic() + 30  # 它没说之前，自己别抢着再起
        elif self._number is not None and (self._shut or self.child is None or self.child.poll() is not None) and time.monotonic() > self._again:
            log.error("服务没在跑，重新起")
            if self.start(self._number, self._mark):
                self._say(want["id"], "up")
            else:
                self.shut()
                self._again = time.monotonic() + 30  # 起不来就慢点试

    def forever(self) -> None:
        try:
            while not self.done.is_set():
                self.step()
                self.done.wait(0.1)
        finally:
            self.stop()
            self.sock.close()
