"""Scrapy 适配器（可选）：把 Scrapy Spider 作为独立执行单元接入平台。

平台本身不依赖 Scrapy；安装后可通过配置 `engine=scrapy` 或插件节点调用。
运行在子进程中执行，避免 Twisted reactor 与 Worker 线程模型冲突。

用法（插件节点或自定义 runner）：

    from app.engine.scrapy_engine import run_spider
    result = run_spider("myproject.spiders.demo", settings={"FEEDS": {...}})

或在工作流 `plugin.python` 节点中调用。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import settings


class ScrapyUnavailable(RuntimeError):
    pass


def scrapy_available() -> bool:
    try:
        import scrapy  # noqa: F401

        return True
    except Exception:
        return False


@dataclass
class SpiderResult:
    ok: bool
    items: list[dict[str, Any]]
    stats: dict[str, Any]
    log_file: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "count": len(self.items),
            "items": self.items[:100],
            "stats": self.stats,
            "log_file": self.log_file,
            "error": self.error,
        }


_RUNNER = r"""
import json, sys
from scrapy.crawler import CrawlerProcess
from scrapy.utils.project import get_project_settings

spider_name = sys.argv[1]
out_path = sys.argv[2]
extra = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}

items = []

class Collector:
    def process_item(self, item, spider):
        items.append(dict(item))
        return item

settings = get_project_settings()
settings.set("ITEM_PIPELINES", {f"{__name__}.Collector": 100}, priority="cmdline")
process = CrawlerProcess(settings)
crawler = process.create_crawler(spider_name)
process.crawl(crawler, **extra)
process.start()
stats = crawler.stats.get_stats() if crawler.stats else {}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump({"items": items, "stats": {k: str(v) for k, v in stats.items()}}, fh, ensure_ascii=False)
"""


def run_spider(
    spider: str,
    *,
    args: dict[str, Any] | None = None,
    timeout: int = 600,
    project_dir: str | Path | None = None,
) -> SpiderResult:
    """在子进程运行 Scrapy Spider，返回采集到的 items。"""
    if not scrapy_available():
        raise ScrapyUnavailable(
            "Scrapy 未安装：pip install scrapy；或在项目目录下创建 Scrapy 工程并设置 SCRAPY_SETTINGS_MODULE"
        )
    project_dir = Path(project_dir or settings.plugin_dir / "scrapy_project")
    if not project_dir.exists():
        raise ScrapyUnavailable(f"Scrapy 工程不存在：{project_dir}")

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as runner:
        runner.write(_RUNNER)
        runner_path = runner.name
    out_fd, out_path = tempfile.mkstemp(suffix=".json")
    os.close(out_fd)

    env = os.environ.copy()
    env.setdefault("SCRAPY_SETTINGS_MODULE", "settings")
    env["PYTHONPATH"] = f"{project_dir}{os.pathsep}{env.get('PYTHONPATH', '')}"
    try:
        proc = subprocess.run(
            [sys.executable, runner_path, spider, out_path, json.dumps(args or {}, ensure_ascii=False)],
            cwd=str(project_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0:
            return SpiderResult(ok=False, items=[], stats={}, error=(proc.stderr or proc.stdout)[-2000:])
        with open(out_path, encoding="utf-8") as fh:
            data = json.load(fh)
        return SpiderResult(ok=True, items=data.get("items", []), stats=data.get("stats", {}))
    except subprocess.TimeoutExpired:
        return SpiderResult(ok=False, items=[], stats={}, error=f"Scrapy 超时（{timeout}s）")
    finally:
        for path in (runner_path, out_path):
            try:
                os.unlink(path)
            except OSError:
                pass
