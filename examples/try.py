"""把小样跑起来：python examples/try.py [端口]

造一个本机的来源，里面有几版便签，好的坏的都有，再把站点和安装的一方一起跑起来。数据放在临时文件夹，关掉就没有了。
页面要用 Vue，第一次从 jsdelivr 取。
"""

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "tests"))
from make import Shop  # noqa: E402

from eavekit_manager.store import Store  # noqa: E402

VUE = "https://cdn.jsdelivr.net/npm/vue@3.5.25/dist/vue.esm-browser.prod.js"


def framework_web(name: str = "index.js") -> bytes:
    with tarfile.open(next((HERE.parent / "vendor").glob("eavekit-web-*.tgz"))) as t:
        return t.extractfile(f"package/{name}").read()


def main() -> None:
    port = sys.argv[1] if len(sys.argv) > 1 else "8000"
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        shop = Shop(root)
        first = shop.put("0.1.0", notes="第一版，能记能看。")
        store = Store(root / "eave")  # 便签 0.1.0 先装好，打开就能试更新
        store.make()
        data = (shop.folder / first).read_bytes()
        which = {"version": "0.1.0", "source": "main", "sha256": hashlib.sha256(data).hexdigest()}
        store.unpack("notes", which, data)
        store.use(store.add({"notes": which}))
        shop.put("0.1.0", name="mail", notes="第一版，能寄信。")
        needs = {"depends": ("eavekit/eavekit-plugin-mail >=0.1",), "suggests": ("eavekit/eavekit-plugin-alerts",)}
        shop.put("0.2.0", notes="每条能寄给别人，所以要用邮件。\n数据库多一列，由程序自己加上，能退回 0.1.0。", column=', Column("pinned", Integer)', **needs)
        shop.put("0.1.0", name="lamp", page=False, notes="故意做坏的，用来看自动退回。", start='raise RuntimeError("故意起不来")')
        shop.put("0.1.0", name="clock", page=False, notes="故意不合的，看它怎么说原因。", protocol="0.9")
        shop.put("0.1.0", name="books", notes="只支持现在这版框架，看更新框架时怎么说。", requires=("eavekit<0.1.90",))
        shop.put_framework("0.1.99")
        (root / "sources.toml").write_text(f'[[source]]\nname = "main"\nurl = "{shop.source.url}"\nkey = "{shop.source.key}"\n')
        env = {**os.environ, "EXAMPLE_DATA": str(root / "data"), "PYTHONPATH": str(HERE)}
        for name, key, get in (("vue.js", "EXAMPLE_VUE", lambda: urllib.request.urlopen(VUE, timeout=60).read()), ("eavekit-web.js", "EXAMPLE_WEB", framework_web),
                               ("i18n.js", "EXAMPLE_I18N", lambda: framework_web("i18n.js"))):
            if key not in env and not (HERE / name).is_file():
                (HERE / name).write_bytes(get())
        print(f"打开 http://127.0.0.1:{port} ，按 Ctrl+C 关掉")
        run = [sys.executable, "-m", "eavekit_manager", "run", str(root / "eave"), "mysite", "--config", str(root / "sources.toml"), "--port", port]
        try:
            subprocess.run(run, env=env)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
