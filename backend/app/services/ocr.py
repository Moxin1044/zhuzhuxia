"""OCR 适配层：ddddocr / pyocrcaptcha 可切换，缺失时优雅降级。"""
from __future__ import annotations

import importlib
import threading
from dataclasses import dataclass
from typing import Any

from ..config import settings


@dataclass
class OcrResult:
    text: str
    engine: str
    confidence: float = 0.0
    raw: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "engine": self.engine,
            "confidence": self.confidence,
            "raw": self.raw or {},
        }


_cache: dict[str, Any] = {}
_lock = threading.Lock()


def available_engines() -> dict[str, bool]:
    result = {}
    for name in ("ddddocr", "pyocrcaptcha"):
        try:
            importlib.import_module(name)
            result[name] = True
        except Exception:
            result[name] = False
    return result


def _get_ddddocr() -> Any:
    with _lock:
        if "ddddocr" not in _cache:
            mod = importlib.import_module("ddddocr")
            _cache["ddddocr"] = mod.DdddOcr(show_ad=False)
        return _cache["ddddocr"]


def _get_pyocrcaptcha() -> Any:
    with _lock:
        if "pyocrcaptcha" not in _cache:
            mod = importlib.import_module("pyocrcaptcha")
            engine = getattr(mod, "OcrEngine", None) or getattr(mod, "OCR", None)
            _cache["pyocrcaptcha"] = engine() if engine else mod
        return _cache["pyocrcaptcha"]


def recognize(image_bytes: bytes, engine: str = "auto") -> OcrResult:
    """识别验证码/图片文字。engine: auto|ddddocr|pyocrcaptcha"""
    engines = available_engines()
    order: list[str]
    if engine in ("ddddocr", "pyocrcaptcha"):
        order = [engine]
    else:
        order = [name for name, ok in engines.items() if ok]

    for name in order:
        try:
            if name == "ddddocr":
                ocr = _get_ddddocr()
                out = ocr.classification(image_bytes)
                text = out if isinstance(out, str) else str(out)
                return OcrResult(text=text.strip(), engine="ddddocr", confidence=0.9)
            if name == "pyocrcaptcha":
                ocr = _get_pyocrcaptcha()
                if hasattr(ocr, "recognize"):
                    out = ocr.recognize(image_bytes)
                elif hasattr(ocr, "predict"):
                    out = ocr.predict(image_bytes)
                else:
                    out = ocr.classification(image_bytes)
                text = out.get("text", "") if isinstance(out, dict) else str(out)
                conf = float(out.get("confidence", 0.8)) if isinstance(out, dict) else 0.8
                return OcrResult(text=text.strip(), engine="pyocrcaptcha", confidence=conf)
        except Exception as exc:  # 单个引擎失败自动切换
            if len(order) == 1:
                return OcrResult(text="", engine=f"{name}:error", raw={"error": str(exc)})
            continue

    return OcrResult(
        text="",
        engine="none",
        raw={
            "error": "未安装 OCR 引擎，请 pip install ddddocr 或 pyocrcaptcha",
            "available": engines,
            "requested": settings.default_ocr_engine,
        },
    )


def recognize_file(path: str, engine: str = "auto") -> OcrResult:
    with open(path, "rb") as fh:
        return recognize(fh.read(), engine=engine)
