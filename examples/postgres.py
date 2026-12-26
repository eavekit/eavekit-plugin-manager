"""PostgreSQL 站点的 backup 和 restore，抄进自己的站点模块。要有版本不低于数据库的 pg_dump、pg_restore 和 psql。

用能改表的那个账号，东西都要归它。只管 public 里的，别的模式自己加；扩展不动，也不在备份里。
"""

import os
import subprocess
import time
from pathlib import Path

from sqlalchemy.engine import make_url

live_backup = True  # pg_dump 在服务开着时也能备份，更新时就只停几秒
FOLDER = Path(os.environ.get("BACKUPS", "backups"))
# 这个库里不用做或做不了的：public 已经有了；后一句是新版工具写的，旧版数据库不认得
SKIP = (b"CREATE SCHEMA public;", b"SET transaction_timeout = 0;")
# 把 public 清空，扩展自己带的留着
EMPTY = """
DO $empty$
DECLARE todo text[]; one text;
BEGIN
  SELECT array_agg(q ORDER BY n) INTO todo FROM (
    SELECT CASE relkind WHEN 'S' THEN 2 ELSE 1 END AS n, format('DROP %s IF EXISTS %s CASCADE',
      CASE relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'S' THEN 'SEQUENCE' WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END, oid::regclass) AS q
      FROM pg_class c WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
    UNION ALL SELECT 3, format('DROP ROUTINE IF EXISTS %s CASCADE', oid::regprocedure)
      FROM pg_proc p WHERE pronamespace = 'public'::regnamespace
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
    UNION ALL SELECT 4, format('DROP %s IF EXISTS %s CASCADE', CASE typtype WHEN 'd' THEN 'DOMAIN' ELSE 'TYPE' END, oid::regtype)
      FROM pg_type t WHERE typnamespace = 'public'::regnamespace
      AND (typtype IN ('e', 'd', 'r') OR typtype = 'c' AND (SELECT relkind FROM pg_class WHERE oid = typrelid) = 'c')
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e')
  ) x;
  FOREACH one IN ARRAY coalesce(todo, '{}') LOOP EXECUTE one; END LOOP;
END $empty$;
"""


def _run(*args: str, sql: bytes | None = None) -> bytes:
    """密码走环境变量，不写在命令里：命令谁都能用 ps 看到，出错时也会进日志。"""
    url = make_url(os.environ["OWNER_URL"])  # postgresql://账号:密码@主机/库，只有安装的一方有
    # 网址问号后面认得的几项，别的写了就报错，免得悄悄丢掉，例如以为在用加密连接
    more = {"sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY", "connect_timeout": "PGCONNECT_TIMEOUT"}
    if odd := sorted(set(url.query) - set(more)):
        raise RuntimeError(f"OWNER_URL 里的 {'、'.join(odd)} 这里不认得")
    env = {**os.environ, "PGHOST": url.host or "", "PGPORT": str(url.port or 5432),
           "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database or "", **{more[k]: str(v) for k, v in url.query.items()}}
    done = subprocess.run(args, capture_output=True, env=env, input=sql)
    if done.returncode:
        raise RuntimeError(f"{args[0]} 没成：{done.stderr.decode('utf-8', 'replace').strip()[-500:]}")
    return done.stdout


def backup() -> str:
    FOLDER.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1000000}.dump"
    part = FOLDER / f"{name}.part"
    _run("pg_dump", "-Fc", "-n", "public", "-f", str(part))
    part.rename(FOLDER / name)
    return name


def restore(name: str) -> None:
    """备份先整个读出来，再在一个事务里清空、放回去。哪一步不行都整个撤回，库还是原来的样子。"""
    # 按字节、只按换行符拆：正文里可能有 U+2028 这类也算换行的字，拆错了就放不回去
    sql = _run("pg_restore", "-n", "public", "-f", "-", str(FOLDER / name))
    lines = sql.split(b"\n")
    start = next((n for n, x in enumerate(lines) if x.startswith((b"CREATE ", b"COPY ")) and x not in SKIP), len(lines))
    head = [x for x in lines[:start] if x not in SKIP]  # 只在开头那一段里去掉，后面的可能是数据
    _run("psql", "-X", "-q", "-1", "-v", "ON_ERROR_STOP=1", sql=EMPTY.encode() + b"\n".join(head + lines[start:]))
