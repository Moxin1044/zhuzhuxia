"""SQLAlchemy 2.0 引擎与会话管理：SQLite / MySQL / PostgreSQL 三种数据库后端。"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings, settings
from .models import Base

# 容器内默认主机名（compose 服务名与后端名一致）
_DEFAULT_HOSTS = {"mysql": "mysql", "postgres": "postgres"}

# 建表/补列用的 PostgreSQL advisory lock 常量键（任意固定 int8）
INIT_DB_LOCK_KEY = 6606181123


def build_database_url(cfg: Settings) -> str | URL:
    """根据配置生成 SQLAlchemy 连接串；SPIDER_DB_URL 优先级最高。"""
    if cfg.db_url:
        return cfg.db_url
    kind = cfg.db_kind
    if kind == "sqlite":
        return f"sqlite+pysqlite:///{cfg.db_path}"
    host = cfg.db_host or _DEFAULT_HOSTS[kind]
    if kind == "mysql":
        return URL.create(
            "mysql+pymysql",
            username=cfg.db_user or None,
            password=cfg.db_password or None,
            host=host,
            port=cfg.db_port or 3306,
            database=cfg.db_name or None,
            query={"charset": "utf8mb4"},
        )
    return URL.create(
        "postgresql+psycopg",
        username=cfg.db_user or None,
        password=cfg.db_password or None,
        host=host,
        port=cfg.db_port or 5432,
        database=cfg.db_name or None,
    )


def _make_engine(cfg: Settings | None = None):
    cfg = cfg or settings
    url = build_database_url(cfg)
    kind = cfg.db_kind
    if kind == "sqlite":
        # 自定义 SQLite 路径（SPIDER_DB_URL）同样需要保证父目录存在
        from pathlib import Path
        from sqlalchemy.engine import make_url

        db_file = make_url(str(url)).database
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(
            url,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 30},
            pool_pre_ping=True,
        )

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_conn, _record):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.execute("PRAGMA temp_store=MEMORY")
            cur.close()

        return eng

    # MySQL / PostgreSQL：连接池 + 断线回收（避免 wait_timeout / 服务端重启后取到失效连接）
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=10,
        max_overflow=20,
        connect_args={"connect_timeout": 10},
    )


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


@contextmanager
def _sqlite_init_lock():
    """SQLite 没有 advisory lock：用数据文件旁的 flock 文件锁串行化多进程建表。"""
    handle = None
    try:
        from sqlalchemy.engine import make_url

        db_file = make_url(str(engine.url)).database
        if db_file and db_file != ":memory:":
            import fcntl

            handle = open(f"{db_file}.init.lock", "w")  # noqa: SIM115
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    except (OSError, ImportError):  # pragma: no cover - 无文件锁能力时退回无锁
        if handle is not None:
            handle.close()
        handle = None
    try:
        yield
    finally:
        if handle is not None:
            try:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()


def init_db() -> None:
    from sqlalchemy import text

    from . import models  # noqa: F401

    dialect = engine.dialect.name
    if dialect == "sqlite":
        with _sqlite_init_lock():
            _run_init()
        return
    # API / Worker / Scheduler 可能同时启动：用数据库级锁串行化建表与补列，
    # 避免 PostgreSQL 并发 CREATE TABLE 撞 pg_type 唯一约束、MySQL 表已存在等竞争。
    with engine.connect() as conn:
        lock_sql = (
            "SELECT pg_advisory_lock(:k)" if dialect == "postgresql" else "SELECT GET_LOCK('zhuzhuxia_init_db', 60)"
        )
        try:
            if dialect == "postgresql":
                conn.execute(text(lock_sql), {"k": INIT_DB_LOCK_KEY})
            else:
                conn.execute(text(lock_sql))
            Base.metadata.create_all(conn)
            _ensure_columns(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            try:
                if dialect == "postgresql":
                    conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": INIT_DB_LOCK_KEY})
                else:
                    conn.execute(text("RELEASE_LOCK('zhuzhuxia_init_db')"))
                conn.commit()
            except Exception:  # pragma: no cover - 解锁失败随连接归还自动释放
                conn.rollback()


def _run_init() -> None:
    with engine.connect() as conn:
        try:
            Base.metadata.create_all(conn)
            _ensure_columns(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _quote(identifier: str) -> str:
    return engine.dialect.identifier_preparer.quote(identifier)


def _ensure_columns(conn) -> None:
    """轻量迁移：为老库补齐新增列（三种数据库通用的 ALTER TABLE ADD COLUMN）。"""
    from sqlalchemy import inspect, text

    insp = inspect(conn)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl_type = col.type.compile(engine.dialect)
            default = ""
            if col.default is not None and getattr(col.default, "is_scalar", False):
                val = col.default.arg
                if isinstance(val, bool):
                    default = f" DEFAULT {int(val)}"
                elif isinstance(val, (int, float)):
                    default = f" DEFAULT {val}"
                elif isinstance(val, str):
                    default = " DEFAULT '{}'".format(val.replace("'", "''"))
            try:
                conn.execute(
                    text(
                        f"ALTER TABLE {_quote(table.name)} ADD COLUMN {_quote(col.name)} {ddl_type}{default}"
                    )
                )
            except Exception:  # pragma: no cover - 迁移容错（如 MySQL TEXT/JSON 不支持默认值）
                pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
