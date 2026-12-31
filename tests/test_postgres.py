"""PostgreSQL 的备份和恢复，要有 EAVEKIT_TEST_DB 指的空库，和版本够的 pg_dump、psql。会清空那个库的 public。"""

import importlib.util
import os
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

DB = os.environ.get("EAVEKIT_TEST_DB", "")
pytestmark = pytest.mark.skipif(not DB.startswith("postgresql") or not shutil.which("pg_dump") or not shutil.which("psql"), reason="没有 PostgreSQL 或它的工具")
ODD = "一行\u2028二行\u2029三行\x85四行\x0b五行\x0c六行\r\n七行\t\\\\."


@pytest.fixture
def pg(tmp_path, monkeypatch):
    monkeypatch.setenv("OWNER_URL", DB.replace("+psycopg", ""))
    monkeypatch.setenv("BACKUPS", str(tmp_path))
    spec = importlib.util.spec_from_file_location("pg_example", Path(__file__).parent.parent / "examples/postgres.py")
    it = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(it)
    it.engine = create_engine(DB)

    def go(*lines, **values):
        with it.engine.begin() as c:
            got = None
            for line in lines:
                got = c.execute(text(line), values)
            return got.all() if got is not None and got.returns_rows else None

    it.go = go
    go("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    yield it
    go("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    it.engine.dispose()


def test_everything_comes_back(pg):
    pg.go("CREATE TYPE mood AS ENUM ('good', 'bad')", "CREATE DOMAIN short AS varchar(9)", "CREATE TABLE a (id serial PRIMARY KEY, t text, m mood, s short)",
          "CREATE TABLE one (t text)",
          "CREATE VIEW v AS SELECT t FROM a", "CREATE MATERIALIZED VIEW mv AS SELECT count(*) AS n FROM a", "CREATE FUNCTION f(a) RETURNS text LANGUAGE sql AS 'SELECT $1.t'")
    pg.go("INSERT INTO a (t, m) VALUES (:t, 'good')", t=ODD)
    pg.go("INSERT INTO one VALUES (:t)", t=ODD)
    for line in pg.SKIP:  # 正文恰好和要去掉的那两句一样
        pg.go("INSERT INTO one VALUES (:t)", t=line.decode())
    name = pg.backup()
    pg.go("ALTER TABLE a RENAME COLUMN t TO words", "CREATE TYPE more AS ENUM ('x')", "CREATE TABLE extra (x more)", "DELETE FROM one")
    pg.restore(name)
    assert pg.go("SELECT t, m::text FROM a") == [(ODD, "good")] and pg.go("SELECT f(a) FROM a") == [(ODD,)]
    assert {r[0] for r in pg.go("SELECT t FROM one")} == {ODD, *(x.decode() for x in pg.SKIP)}
    assert pg.go("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1") == [("a",), ("one",)]


def test_a_failed_restore_changes_nothing_and_hides_the_password(pg, monkeypatch):
    pg.go("CREATE TABLE a (t text)", "INSERT INTO a VALUES ('旧')")
    name = pg.backup()
    pg.go("INSERT INTO a VALUES ('新')")
    run = pg._run
    monkeypatch.setattr(pg, "_run", lambda *a, sql=None: run(*a, sql=sql and sql + b"\nSELECT 1/0;"))
    with pytest.raises(RuntimeError) as e:
        pg.restore(name)
    assert "division by zero" in str(e.value) and "://" not in str(e.value) and pg.go("SELECT count(*) FROM a") == [(2,)]


def test_unknown_url_options_are_not_dropped(pg, monkeypatch):
    monkeypatch.setenv("OWNER_URL", os.environ["OWNER_URL"] + "?nope=1")
    with pytest.raises(RuntimeError, match="nope"):
        pg.backup()


def test_a_table_in_use_does_not_block_for_long(pg, tmp_path):
    """服务开着时加列：表正被占着，最多等两秒就算了，别让后台一直排队。"""
    import time

    from eavekit_manager.child import patient

    pg.go("CREATE TABLE a (t text)")
    engine = create_engine(DB)
    busy = patient(engine)
    with pg.engine.connect() as using:
        using.execute(text("SELECT * FROM a"))  # 事务没结束，表一直占着
        began = time.monotonic()
        with pytest.raises(OperationalError), engine.begin() as c:
            c.execute(text("ALTER TABLE a ADD COLUMN n int"))
        assert busy and time.monotonic() - began < 4
    busy.clear()
    with engine.begin() as c:
        c.execute(text("ALTER TABLE a ADD COLUMN n int"))
    assert not busy
    engine.dispose()
