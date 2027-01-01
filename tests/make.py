"""造几个版本的便签插件和一个来源，给测试和手动试用。"""

import base64
import io
import tarfile
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from eavekit_manager.bundle import Source, pack, publish

TITLES = {
    "notes": ("便签", "记几条短的"),
    "clock": ("挂钟", "框架太旧，装不上的样子"),
    "mail": ("邮件", "往一个邮箱寄信"),
    "books": ("书架", "只认得老框架"),
    "lamp": ("坏灯", "装上就起不来，看它自己退回"),
}
CODE = '''
from eavekit import Migration, Permission, Plugin, Task
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import Column, Integer, MetaData, String, Table, insert, select, text

meta = MetaData()
{top}
notes = Table("{name}_items", meta, Column("id", Integer, primary_key=True), Column("text", String(200)){column})


class New(BaseModel):
    text: str


class Notes(Plugin):
    name = "{name}"
    title = "{title}"
    tags = {tags}
    authors = {authors}
    protocol = "{protocol}"
    project = "{project}"
    depends = {depends}
    suggests = {suggests}
    essential = {essential}
    version = "{version}"
    metadata = meta
    provides = ("{name}.count", "{name}.version")
    permissions = (Permission("{name}:edit", "写便签", "便签"),)
    migrations = ({steps})
    slots = {{"menu.badge": lambda db, user: 1}}

    def setup(self, kit):
        self.kit = kit
        kit.provide("{name}.version", "{version}")
        kit.provide("{name}.count", lambda db: len(db.execute(select(notes)).all()))

    def start(self):
        {start}

    def routers(self):
        host, api = self.kit.host, APIRouter(prefix="/{name}")

        @api.get("")
        def some(me=host.user(), db=host.db()):
            return {{"version": "{version}", "rows": [dict(r._mapping) for r in db.execute(select(notes))]}}

        @api.post("")
        def add(body: New, me=host.user("{name}:edit"), db=host.db()):
            db.execute(insert(notes).values(text=body.text))
            db.commit()
            return {{"ok": True}}

        return [api]
'''
ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" d="M13 21H3V3h18v10M7 8h10M7 12h6"/></svg>'
PAGE = '''import { h, onMounted, ref } from 'vue'
import { definePlugin } from 'eavekit-web'
export default ({ api }) => {
  const Page = { setup () {
    const rows = ref([]), text = ref('')
    const load = async () => { rows.value = (await api.get('/notes')).rows }
    const add = async e => { e.preventDefault(); if (!text.value) return; await api.post('/notes', { text: text.value }); text.value = ''; await load() }
    onMounted(load)
    const input = () => h('input', { 'aria-label': '写一条', value: text.value, onInput: e => { text.value = e.target.value } })
    return () => h('section', [h('h2', '便签 VERSION'), h('form', { onSubmit: add }, [input(), h('button', '记下')]), h('ul', rows.value.map(r => h('li', { key: r.id }, r.text)))])
  } }
  return definePlugin({ name: 'notes', protocol: '0.1', blocks: [{ id: 'all', path: '/notes', title: '便签', component: Page, fits: ['page'] }] })
}
'''


def wheel(folder: Path, version: str, *, column="", steps="", start="pass", top="", protocol="0.1", requires=(),
          depends=(), suggests=(), essential=False, name="notes", tags=(), authors=(), notes="", extra=None, project="") -> Path:
    file, info = folder / f"eavekit_{name}-{version}+eave-py3-none-any.whl", f"eavekit_{name}-{version}+eave.dist-info"
    needs = "".join(f"Requires-Dist: {r}\n" for r in requires)
    readme = f"# 便签\n\n## 升级记录\n\n### {version}\n\n{notes or f'第 {version} 版。'}\n"
    with zipfile.ZipFile(file, "w") as z:
        code = CODE.format(name=name, project=project or f"eavekit/eavekit-plugin-{name}", title=TITLES[name][0], version=version, column=column,
                           tags=repr(tags), authors=repr(authors),
                           depends=tuple(depends), suggests=tuple(suggests), essential=essential, steps=steps, start=start, top=top, protocol=protocol)
        z.writestr(f"eavekit_{name}/__init__.py", code)
        if name == "notes":
            z.writestr("eavekit_notes/icon.svg", ICON)
        for path, body in (extra or {}).items():
            z.writestr(path, body)
        z.writestr(f"{info}/entry_points.txt", f"[eavekit.plugins]\n{name} = eavekit_{name}:Notes\n")
        z.writestr(f"{info}/METADATA", f"Metadata-Version: 2.1\nName: eavekit-{name}\nVersion: {version}+eave\nSummary: {TITLES[name][1]}\nRequires-Python: >=3.12\n{needs}\n"
                   f"{readme}")
    return file


def web(folder: Path, version: str, page: str = PAGE) -> Path:
    file = folder / f"eavekit-notes-web-{version}.tgz"
    with tarfile.open(file, "w:gz") as t:
        for name, body in (("package/page.js", page.replace("VERSION", version)), ("package/package.json", "{}")):
            info = tarfile.TarInfo(name)
            info.size = len(body.encode())
            t.addfile(info, io.BytesIO(body.encode()))
    return file


class Shop:
    """本机的来源：一个文件夹、一把签名的钥匙。"""

    def __init__(self, folder: Path) -> None:
        self.folder, self.work, self.key = folder / "shop", folder / "work", Ed25519PrivateKey.generate()
        self.folder.mkdir(parents=True)
        self.work.mkdir()

    @property
    def source(self) -> Source:
        return Source("main", f"file://{self.folder}", base64.b64encode(self.key.public_key().public_bytes_raw()).decode())

    def put(self, version: str, page: bool = True, **more) -> str:
        name, data = pack(wheel(self.work, version, **more), web(self.work, version) if page and more.get("name", "notes") == "notes" else None)
        (self.folder / name).write_bytes(data)
        self.publish()
        return name

    def put_framework(self, version: str, spoil: str = "") -> None:
        file, notes = framework(self.work, version, spoil)
        name, data = pack(file, notes=notes)
        (self.folder / name).write_bytes(data)
        self.publish()

    def publish(self, **more) -> int:
        return publish(self.folder, self.key, **more)


def framework(folder: Path, version: str, spoil: str = "") -> tuple[Path, Path]:
    """拿环境里的框架改个版本号，当成来源里更新的一版。spoil 加在最后，用来弄坏它。"""
    import eavekit

    home, info = Path(eavekit.__file__).parent, f"eavekit-{version}+eave.dist-info"
    file, notes = folder / f"eavekit-{version}+eave-py3-none-any.whl", folder / "CHANGELOG.md"
    with zipfile.ZipFile(file, "w") as z:
        for p in sorted(x for x in home.rglob("*.*") if x.is_file() and "__pycache__" not in x.parts):
            text = p.read_text("utf-8")
            if p.name == "protocol.py":
                text = text.replace(f'VERSION = "{eavekit.VERSION}"', f'VERSION = "{version}"') + spoil
            z.writestr(f"eavekit/{p.relative_to(home).as_posix()}", text)
        z.writestr(f"{info}/METADATA", f"Metadata-Version: 2.1\nName: eavekit\nVersion: {version}+eave\nSummary: 接插件的薄框架\n"
                   "Requires-Python: >=3.12\nRequires-Dist: fastapi>=0.115\n\n# 屋檐\n")
    notes.write_text(f"框架 {version}：跑得更快。\n", "utf-8")
    return file, notes
