"""本地 GeoIP 查询，无外部网络、无二次 DNS；未知位置不推断。"""
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path

from ..config import settings

DEFAULT_ORIGIN = {'name': '北京', 'latitude': 39.9041666667, 'longitude': 116.4075}


def database_ready() -> bool:
    try:
        path = Path(settings.geoip_db)
        return bool(settings.geoip_db and path.is_file() and _valid_database(str(path), path.stat().st_mtime_ns))
    except OSError:
        return False


@lru_cache(maxsize=4)
def _valid_database(path: str, modified: int) -> bool:
    try:
        import geoip2.database
        with geoip2.database.Reader(path) as reader:
            return 'City' in reader.metadata().database_type
    except Exception:
        return False


@lru_cache(maxsize=8192)
def _lookup(path: str, modified: int, ip: str) -> dict | None:
    try:
        import geoip2.database
        with geoip2.database.Reader(path) as reader:
            result = reader.city(ip)
            lat, lon = result.location.latitude, result.location.longitude
            if lat is None or lon is None:
                return None
            return {'latitude': lat, 'longitude': lon,
                    'name': result.city.names.get('zh-CN') or result.city.name or
                            result.country.names.get('zh-CN') or result.country.name or ip,
                    'country': result.country.iso_code or ''}
    except (ImportError, OSError, ValueError):
        return None
    except Exception:
        # IP 不在数据库、库文件损坏等均作为未知位置，不能影响采集或大屏。
        return None


def locate(ip: str) -> dict | None:
    try:
        if not ip_address(ip).is_global or not database_ready():
            return None
        path = Path(settings.geoip_db)
        return _lookup(str(path), path.stat().st_mtime_ns, ip)
    except (ValueError, OSError):
        return None
