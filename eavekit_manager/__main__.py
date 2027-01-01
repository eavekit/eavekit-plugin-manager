"""python -m eavekit_manager 命令，说明见 README.md。"""

import argparse
import base64
import fcntl
import logging
import os
import signal
import threading
import tomllib
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import official, shelf
from .boot import CORE
from .bundle import Refused, Source, pack, publish, sign
from .store import Store


def _key(file: Path) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(file.read_text()))


def _public(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


def new_key(args) -> None:
    key = Ed25519PrivateKey.generate()
    with os.fdopen(os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(base64.b64encode(key.private_bytes_raw()).decode())
    print(f"私钥存在 {args.file}，另外抄一份收好，不要放到服务器上。\n公钥写进站点的配置文件：\nkey = \"{_public(key)}\"")  # i18n: 命令行


def make(args) -> None:
    name, data = pack(args.wheel, args.web, args.notes)
    args.folder.mkdir(parents=True, exist_ok=True)
    (args.folder / name).write_bytes(data)
    print(args.folder / name)


def send(args) -> None:
    print(f"第 {publish(args.folder, _key(args.key), args.days)} 份清单签好了，把整个文件夹传到来源的地址")  # i18n: 命令行


def stock(args) -> None:
    def agree(new) -> bool:
        print("下面这些还没有签过，签了就能装到服务器上：")  # i18n: 命令行
        for x in new:
            print(f"  {x['name']} {x['version']}  {x['project'] or '没写项目'}{'  第一次放' if x['first'] else ''}\n    SHA-256 {x['sha256']}")  # i18n: 命令行
        try:
            return input("核对过了就输入 yes：").strip().lower() == "yes"  # i18n: 命令行
        except EOFError:
            return False

    new, serial = shelf.stock(args.folder, _key(args.key), shelf.repos(args.list), agree)
    print(f"新放进去的：{'、'.join(new) or '没有'}。第 {serial} 份清单签好了，把整个文件夹传到来源的地址")  # i18n: 命令行


def sign_one(args) -> None:
    out = args.package.with_name(f"{args.package.name}.sig")
    out.write_bytes(sign(args.package.read_bytes(), _key(args.key)))
    print(f"{out}，和包放在一起，别人就能贴链接装")  # i18n: 命令行


def built_in(args) -> None:
    """换回旧镜像之前跑：旧的插件管理不认识后台更新过的框架，会整个打不开。"""
    store = Store(args.data.resolve())
    if not (args.data / "current.json").is_file():
        return print("没有在后台装过东西，不用换")  # i18n: 命令行
    with (args.data / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("安装程序正在运行，请先停止后重试") from None  # i18n: 命令行
        if (args.data / "changing.json").exists():
            raise SystemExit("上次换版本做到一半，先用现在的镜像开一次，等它收拾完再来")  # i18n: 命令行
        gone = store.built_in(CORE)
    print(f"{'、'.join(gone)} 换回镜像里自带的了，插件和数据没有动" if gone else "用的就是镜像里自带的，不用换")  # i18n: 命令行


def _parts(args, *, install: bool, serve: bool) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    root = args.data.resolve()
    parts = []
    if install:
        from .installer import Installer

        told = tomllib.loads(args.config.read_text("utf-8")) if args.config else {}
        parts.append(Installer(args.site, root, [Source(**s) for s in told.get("source", [])], prefer=told.get("prefer"), an_hour=told.get("an_hour", 30),
                               lines=told.get("lines", ""), built_in=official.source() if told.get("official", True) else None))
    if serve:
        from .runner import Runner

        parts.append(Runner(args.site, root, args.host, args.port))

    def close(*_) -> None:
        for p in parts:
            p.done.set()

    signal.signal(signal.SIGTERM, close)
    signal.signal(signal.SIGINT, close)
    threads = [threading.Thread(target=p.forever) for p in parts]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        for t in threads:
            t.join(0.5)
        if not all(t.is_alive() for t in threads):  # 有一方出错退出了，另一方也停，让外面重启
            close()


def main() -> None:
    top = argparse.ArgumentParser(prog="eavekit_manager")
    subs = top.add_subparsers(required=True, metavar="命令")  # i18n: 命令行

    def add(name, help, run, **files):
        one = subs.add_parser(name, help=help)
        for arg, about in files.items():
            one.add_argument(arg if about[1] else f"--{arg}", type=Path, help=about[0], **({} if about[1] else {"default": None}))
        one.set_defaults(run=run)
        return one

    add("new-key", "生成一对签名密钥，在发布插件的电脑上执行一次", new_key, file=("私钥存到哪", True))  # i18n: 命令行
    add("pack", "把发版的安装包合成 .eave", make, wheel=("后端安装包 .whl", True), folder=("放到哪个文件夹", True), web=("前端安装包 .tgz", False),  # i18n: 命令行
        notes=("仓库里的 CHANGELOG.md，打框架时一定要给", False))  # i18n: 命令行
    add("publish", "把文件夹里的 .eave 列成清单并签名", send, folder=("文件夹", True), key=("私钥", True)).add_argument(  # i18n: 命令行
        "--days", type=float, default=90, help="清单多少天后过期")  # i18n: 命令行
    add("shelf", "照一份仓库清单取最新的发版，打包、列清单、签名，一次做完", stock,  # i18n: 命令行
        list=("清单，一行一个仓库", True), folder=("来源的文件夹", True), key=("私钥", True))  # i18n: 命令行
    add("sign", "给单独一个 .eave 签名，给贴链接装的人核对", sign_one, package=("插件包", True), key=("私钥", True))  # i18n: 命令行
    add("built-in", "框架和插件管理换回镜像里自带的那份，换回旧镜像之前跑", built_in, data=("插件和清单放哪", True))  # i18n: 命令行
    ways = (("run", "安装和服务在一起，一台机器一个容器的站点用", True, True),  # i18n: 命令行
            ("install", "只管安装，要能改表的数据库账号", True, False), ("serve", "只管起停服务", False, True))  # i18n: 命令行
    for name, help, install, serve in ways:
        one = add(name, help, lambda args, i=install, s=serve: _parts(args, install=i, serve=s), data=("插件和清单放哪", True))  # i18n: 命令行
        one.add_argument("site", help="站点模块，见 site.py")  # i18n: 命令行
        if install:
            one.add_argument("--config", type=Path, help="写着来源的 toml 文件，不写就只用内置的官方来源")  # i18n: 命令行
        if serve:
            one.add_argument("--host", default="127.0.0.1")
            one.add_argument("--port", type=int, default=8000)
    args = top.parse_args()
    try:
        args.run(args)
    except Refused as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
