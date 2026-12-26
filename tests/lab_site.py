"""就是例子里的站点。单独引用，免得把 examples 里别的也带进来。"""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("example_site", Path(__file__).parent.parent / "examples/mysite.py")
_it = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_it)
make_kit, make_app, owner_engine, backup, restore = _it.make_kit, _it.make_app, _it.owner_engine, _it.backup, _it.restore
