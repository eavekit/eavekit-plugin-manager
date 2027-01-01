"""内置的官方来源：eavekit/awesome-eavekit 每次发版后自动更新、自动签名的那一份。站点不用填地址和公钥。

配置文件里写了叫 main 的来源，就用那一个，不用这里的；写 official = false 就完全不用。
"""

from .bundle import Source

NAME = "main"
URL = "https://eavekit.github.io/awesome-eavekit"
BACKUP = "https://raw.githubusercontent.com/eavekit/awesome-eavekit/site"  # 同样的文件，上面那个连不上时用，能走镜像
# 官网上的镜像，也是同样的文件。是台小服务器，所以排在测速合格的 GitHub 线路后面。空的就不用
MIRROR = "https://www.muyangplus.top/eavekit/source"
# 先用第一把，后面的是备用。见过用后一把签的清单，前面的就再也不认，所以泄露了换成下一把就行。和那个仓库的 keys.txt 一样
KEYS: tuple[str, ...] = (
    "NQACmCFswqs/693k/bsza4VSeweigIiZALZfBBNmcxo=",
    "kp3bj8cz0X0sz8X5TnaWSyRUK/HtuUzR6raiwLGIS/Q=",
)


def source() -> Source | None:
    return Source(NAME, URL, KEYS[0]) if KEYS else None
