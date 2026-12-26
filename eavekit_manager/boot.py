"""子进程从这个文件开始，直接当脚本跑。先定好用哪一份框架和插件管理，再引用它们，所以这里两个都不能引用。

守着服务的和管安装的，一直用镜像里自带的那份；只有真正的服务用后台更新过的。更新坏了，它们还在，能退回。"""

import json
import os
import re
import sys
from importlib import metadata
from pathlib import Path

CORE = {"eavekit": "eavekit", "manager": "eavekit-manager"}  # 一代里的名字 → 安装包的名字


def number(version: str) -> tuple[int, ...]:
    m = re.match(r"\d+(\.\d+){0,2}", version)
    return tuple(([int(x) for x in m[0].split(".")] + [0, 0, 0])[:3]) if m else (0, 0, 0)


def built_in(name: str) -> str:
    """镜像里自带的是哪一版。"""
    return metadata.version(CORE[name]).split("+")[0]


def usable(name: str, version: str) -> bool:
    """后台更新的这一版，和镜像里的配不配得上：同一个 0.x，而且更新。差得再多就要换镜像。"""
    mine, its = number(built_in(name)), number(version)
    return mine[:2] == its[:2] and its > mine


def main() -> None:
    sys.path[0] = os.getcwd()  # 当脚本跑时这里是本文件夹，里面的 site.py 会和别的重名
    if sys.argv[1] != "closed":
        root, generation = Path(sys.argv[3]), sys.argv[4]
        file = root / "generations" / f"{generation}.json"
        now = json.loads(file.read_text("utf-8")) if file.is_file() else {}
        for name in CORE:
            if (which := now.get(name)) and usable(name, which["version"]):
                sys.path.insert(0, str(root / "plugins" / name / f"{which['version']}-{which['sha256'][:12]}" / "py"))
    from eavekit_manager.child import main as run

    run()


if __name__ == "__main__":
    main()
