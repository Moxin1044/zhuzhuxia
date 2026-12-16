"""多数据库后端（SQLite / MySQL / PostgreSQL）回归测试：URL 构造、跨方言表达式、限速计数表。"""
import unittest

from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.db import build_database_url
from app.db_compat import date_expr, json_as_text, json_value_text
from app.models import Base, InboxMessage, Project, RateCounter, Record
from app.deps import _not_sensitive_condition
from app.services import limiter as limiter_mod


class DatabaseUrlTests(unittest.TestCase):
    DATA_DIR = __import__("pathlib").Path("/tmp/zhuzhuxia-db-test")

    def _cfg(self, **kw):
        base = dict(
            env="dev", data_dir=self.DATA_DIR, db_url="", db_host="", db_port=0,
            db_user="zhuzhuxia", db_password="secret", db_name="zhuzhuxia",
        )
        base.update(kw)
        return Settings(**base)

    def test_sqlite_default(self):
        url = str(build_database_url(self._cfg(db_backend="sqlite")))
        self.assertTrue(url.startswith("sqlite+pysqlite:///"))
        self.assertTrue(url.endswith("spider.db"))

    def test_mysql_defaults(self):
        url = build_database_url(self._cfg(db_backend="mysql"))
        self.assertIsInstance(url, URL)
        assert isinstance(url, URL)
        self.assertEqual(url.drivername, "mysql+pymysql")
        self.assertEqual(url.host, "mysql")
        self.assertEqual(url.port, 3306)
        self.assertEqual(url.database, "zhuzhuxia")
        self.assertEqual(url.query.get("charset"), "utf8mb4")

    def test_postgres_defaults(self):
        url = build_database_url(self._cfg(db_backend="postgres"))
        assert isinstance(url, URL)
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.host, "postgres")
        self.assertEqual(url.port, 5432)
        self.assertEqual(url.database, "zhuzhuxia")

    def test_explicit_host_port_and_aliases(self):
        url = build_database_url(self._cfg(db_backend="postgresql", db_host="127.0.0.1", db_port=5433))
        assert isinstance(url, URL)
        self.assertEqual((url.host, url.port), ("127.0.0.1", 5433))
        self.assertEqual(self._cfg(db_backend="mariadb").db_kind, "mysql")

    def test_url_override_wins(self):
        cfg = self._cfg(db_backend="sqlite", db_url="postgresql+psycopg://u:p@db.example:5432/app")
        self.assertEqual(cfg.db_kind, "postgres")
        self.assertEqual(build_database_url(cfg), cfg.db_url)

    def test_missing_credentials_rejected(self):
        with self.assertRaises(ValueError):
            self._cfg(db_backend="mysql", db_password="")
        with self.assertRaises(ValueError):
            self._cfg(db_backend="oracle")

    def test_mysql_datetime_microseconds(self):
        for table in Base.metadata.sorted_tables:
            for col in table.columns:
                if col.name == "next_run_at":
                    ddl = col.type.compile(mysql.dialect())
                    self.assertEqual(ddl, "DATETIME(6)")
                    self.assertNotIn("(6)", col.type.compile(postgresql.dialect()))
                    self.assertNotIn("(6)", col.type.compile(sqlite.dialect()))
                    return
        self.fail("next_run_at column not found")


class CrossDialectSqlTests(unittest.TestCase):
    DIALECTS = {
        "sqlite": sqlite.dialect(),
        "mysql": mysql.dialect(),
        "postgresql": postgresql.dialect(),
    }

    def _compile(self, stmt, name):
        return str(stmt.compile(dialect=self.DIALECTS[name], compile_kwargs={"literal_binds": False}))

    def test_sensitive_filter_compiles_per_dialect(self):
        cond = _not_sensitive_condition()
        stmt = select(Project.id).where(cond)
        sql_lite = self._compile(stmt, "sqlite")
        self.assertIn("json_extract", sql_lite)
        sql_mysql = self._compile(stmt, "mysql")
        self.assertIn("JSON_UNQUOTE(JSON_EXTRACT(", sql_mysql)
        sql_pg = self._compile(stmt, "postgresql")
        self.assertIn("->>", sql_pg)
        self.assertIn("lower(", sql_pg)

    def test_json_text_and_doc_search_compile(self):
        for name in self.DIALECTS:
            q1 = select(InboxMessage.id).where(json_value_text(InboxMessage.payload, "run_id") == "abc")
            sql = self._compile(q1, name)
            self.assertTrue(sql)
            q2 = select(Record.id).where(json_as_text(Record.data).ilike("%x%"))
            sql2 = self._compile(q2, name)
            if name == "sqlite":
                self.assertIn("CAST(records.data AS CHAR)", sql2)
            if name == "mysql":
                self.assertIn("CAST(", sql2)
                self.assertIn("CHAR", sql2)
            if name == "postgresql":
                self.assertIn("CAST(records.data AS TEXT)", sql2)

    def test_date_expr_compiles(self):
        for name in self.DIALECTS:
            stmt = select(date_expr(Record.collected_at), __import__("sqlalchemy").func.count(Record.id)).group_by(
                date_expr(Record.collected_at)
            )
            sql = self._compile(stmt, name)
            if name == "postgresql":
                self.assertIn("CAST(records.collected_at AS DATE)", sql)
            else:
                self.assertIn("date(records.collected_at)", sql)

    def test_all_tables_compile_on_every_dialect(self):
        from sqlalchemy.schema import CreateTable

        for name, dialect in self.DIALECTS.items():
            for table in Base.metadata.sorted_tables:
                ddl = str(CreateTable(table).compile(dialect=dialect))
                self.assertIn(table.name, ddl, name)


class RateCounterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self._old_engine = limiter_mod.engine
        limiter_mod.engine = self.engine
        limiter_mod._rate_table_ready.clear()

    def tearDown(self):
        limiter_mod.engine = self._old_engine
        limiter_mod._rate_table_ready.clear()

    def test_db_hit_window_limit(self):
        hit = limiter_mod.limiter.db_hit
        self.assertTrue(hit("t1", "example.com", 2))
        self.assertTrue(hit("t1", "example.com", 2))
        self.assertFalse(hit("t1", "example.com", 2))
        self.assertTrue(hit("t2", "example.com", 2))
        with self.engine.connect() as conn:
            rows = conn.execute(select(RateCounter.key, RateCounter.hits)).all()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(r[1] for r in rows), [1, 2])

    def test_table_created_lazily_without_init_db(self):
        Base.metadata.drop_all(self.engine, checkfirst=True)
        limiter_mod._rate_table_ready.clear()
        self.assertTrue(limiter_mod.limiter.db_hit("t3", "example.org", 1))


if __name__ == "__main__":
    unittest.main()
