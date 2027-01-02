"""站点要给的东西。写成一个模块，名字传给命令行，里面有：

    make_kit(plugins, folder) -> LiveKit    用自己的 Host、Manager(folder) 和别的固定的插件，加上传进来的这些
    make_app(kit) -> ASGI 应用       照常在开始和结束时调 kit.start()、kit.stop()
    owner_engine() -> Engine         能改表结构的账号，只有安装的一方调
    backup() -> str                  备份整个数据库，返回能用来恢复的编号。只有安装的一方调
    restore(编号)                    恢复成那一份
    forget(kit, 名字)                可以不写。卸载时选了“同时删除数据”，表由插件管理删，插件存的文件和设置由它删
    live_backup = True               可以不写。写了是说服务开着也能备份，加表加列的更新就先备份、升级好再换，少停几秒
"""

import importlib
from types import ModuleType

HEALTH = "/_eavekit/health"


def site(module: str) -> ModuleType:
    got = importlib.import_module(module)
    if lack := [n for n in ("make_kit", "make_app", "owner_engine", "backup", "restore") if not callable(getattr(got, n, None))]:
        raise SystemExit(f"{module} 里缺 {'、'.join(lack)}")  # i18n: 命令行
    return got
