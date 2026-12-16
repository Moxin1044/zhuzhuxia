"""跨数据库方言的 SQL 表达式：同一份查询在 SQLite / MySQL / PostgreSQL 下生成对应 SQL。

只封装三种数据库语法不一致、且业务查询真正用到的少数表达式：
- JSON 字段取值（敏感项目过滤、记录全文搜索）
- 时间列取日期（统计趋势）
"""
from __future__ import annotations

from sqlalchemy import String, literal
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


def _clauses(el) -> list:
    return list(el.clauses)


class json_value(FunctionElement):
    """JSON 列的字段文本值（键不存在时为 NULL）。

    SQLite: CAST(json_extract(col, '$.key') AS VARCHAR)
    MySQL: JSON_UNQUOTE(JSON_EXTRACT(col, '$.key'))
    PostgreSQL: (col ->> 'key')
    """

    inherit_cache = True
    type = String()
    name = "json_value"


def json_value_text(column, key: str):
    """取 JSON 列中 key 的文本值；key 不带 $. 前缀。"""
    return json_value(column, literal(f"$.{key}"))


@compiles(json_value, "sqlite")
def _compile_json_value_sqlite(el, compiler, **kw):
    col, path = _clauses(el)
    return f"CAST(json_extract({compiler.process(col, **kw)}, {compiler.process(path, **kw)}) AS VARCHAR)"


@compiles(json_value, "mysql")
def _compile_json_value_mysql(el, compiler, **kw):
    col, path = _clauses(el)
    return f"JSON_UNQUOTE(JSON_EXTRACT({compiler.process(col, **kw)}, {compiler.process(path, **kw)}))"


@compiles(json_value, "postgresql")
def _compile_json_value_pg(el, compiler, **kw):
    col, path = _clauses(el)
    key = str(getattr(path, "value", path)).removeprefix("$.")
    return f"({compiler.process(col, **kw)} ->> {compiler.render_literal_value(key, String())})"


class json_doc_text(FunctionElement):
    """整列 JSON 文档转文本，用于 LIKE 关键字搜索。

    SQLite / MySQL: CAST(col AS CHAR)；PostgreSQL: CAST(col AS TEXT)
    """

    inherit_cache = True
    type = String()
    name = "json_doc_text"


def json_as_text(column):
    return json_doc_text(column)


@compiles(json_doc_text)
def _compile_json_doc_text_default(el, compiler, **kw):
    (col,) = _clauses(el)
    return f"CAST({compiler.process(col, **kw)} AS CHAR)"


@compiles(json_doc_text, "postgresql")
def _compile_json_doc_text_pg(el, compiler, **kw):
    (col,) = _clauses(el)
    return f"CAST({compiler.process(col, **kw)} AS TEXT)"


class date_of(FunctionElement):
    """时间列转日期：SQLite / MySQL 用 date(col)，PostgreSQL 用 CAST(col AS DATE)。"""

    inherit_cache = True
    name = "date_of"


def date_expr(column):
    return date_of(column)


@compiles(date_of)
def _compile_date_of_default(el, compiler, **kw):
    (col,) = _clauses(el)
    return f"date({compiler.process(col, **kw)})"


@compiles(date_of, "postgresql")
def _compile_date_of_pg(el, compiler, **kw):
    (col,) = _clauses(el)
    return f"CAST({compiler.process(col, **kw)} AS DATE)"
