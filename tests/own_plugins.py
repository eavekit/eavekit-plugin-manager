"""装在站点里的两个插件：日记有一张表，周报必须有日记。"""

from eavekit import Migration, Plugin
from fastapi import APIRouter
from sqlalchemy import Column, Integer, MetaData, String, Table, insert, select

meta = MetaData()
diary = Table("diary_items", meta, Column("id", Integer, primary_key=True), Column("text", String(200)))


class Diary(Plugin):
    name, title, protocol, version, project = "diary", "日记", "0.1", "0.1.0", "eavekit/eavekit-plugin-diary"
    metadata = meta
    provides = ("diary.count",)
    migrations = (Migration("first", lambda db: None),)

    def setup(self, kit):
        self.kit = kit
        kit.provide("diary.count", lambda db: len(db.execute(select(diary)).all()))

    def routers(self):
        api, host = APIRouter(prefix="/diary"), self.kit.host

        @api.post("")
        def add(me=host.user(), db=host.db()):
            """写一条"""
            db.execute(insert(diary).values(text="一条"))
            db.commit()
            return {}

        @api.get("")
        def look(me=host.user(), db=host.db()):
            """有几条"""
            return {"rows": len(db.execute(select(diary)).all())}

        return [api]


class Weekly(Plugin):
    name, title, protocol, version, project = "weekly", "周报", "0.1", "0.1.0", "eavekit/eavekit-plugin-weekly"
    depends = ("eavekit/eavekit-plugin-diary >=0.1",)


class Hints(Plugin):
    name, title, protocol, version, project = "hints", "提示", "0.1", "0.1.0", "eavekit/eavekit-plugin-hints"
    uses = ("diary.count",)


KINDS = {"diary": Diary, "weekly": Weekly, "hints": Hints}
