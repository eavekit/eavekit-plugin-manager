"""插件的截图：放在安装包的 shots/ 里，1.webp、2.webp 这样排。发清单时拿出来放在旁边，安装的一方取回来，后台自己给浏览器看，浏览器不连别处。

名字就是内容的指纹，写在签过名的清单里，换了内容就对不上。
"""

import hashlib
import io
import json
import re
import zipfile
from typing import Any

HEADS = {"webp": rb"RIFF....WEBP", "png": rb"\x89PNG\r\n\x1a\n", "jpg": rb"\xff\xd8\xff"}
CALLED = re.compile(r"[0-9a-f]{64}\.(webp|png|jpg)")
EACH, MANY = 400_000, 4


def right(name: str, data: bytes) -> bool:
    """名字和内容对得上，而且真的是图。"""
    return bool(CALLED.fullmatch(name)) and len(data) <= EACH and hashlib.sha256(data).hexdigest() == name[:64] and re.match(HEADS[name[65:]], data, re.S) is not None


def inside(data: bytes) -> dict[str, bytes]:
    """包里的截图，about 查过的包才能交进来。{名字: 内容}，按文件名排，太大的、不是图的不要。"""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        home = json.loads(z.read("plugin.json"))["module"].partition(":")[0]
        for f in sorted(z.infolist(), key=lambda f: f.filename):
            if (got := re.fullmatch(rf"py/{home}/shots/[\w-]+\.(webp|png|jpg)", f.filename)) and f.file_size <= EACH:
                it = z.read(f)
                if right(name := f"{hashlib.sha256(it).hexdigest()}.{got[1]}", it):
                    out[name] = it
    return dict(list(out.items())[:MANY])


def listed(row: dict[str, Any]) -> list[str]:
    """清单里这一行写的截图，写得不对的不要。以前的来源没有这一项。"""
    got = row.get("shots", ())
    return [x for x in got if isinstance(x, str) and CALLED.fullmatch(x)][:MANY] if isinstance(got, list) else []
