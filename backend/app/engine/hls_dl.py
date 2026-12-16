# @Moxin1044 2026-12-15
"""HLS(m3u8) 视频下载 + ffmpeg 合并（原生节点 media.hls 的实现）。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
    "Mobile/15E148 Safari/604.1"
)
DEFAULT_REFERER = "https://91porny.com/"

RE_ATTR = [
    re.compile(r'<video[^>]+?data-src=["\']([^"\']+)["\']', re.I | re.S),
    re.compile(r'<video[^>]+?src=["\']([^"\']+)["\']', re.I | re.S),
    re.compile(r'<source[^>]+?src=["\']([^"\']+)["\']', re.I | re.S),
]
RE_ANY = [
    re.compile(r'(https?://[^\s"\'<>\\]+?\.m3u8[^\s"\'<>\\]*)', re.I),
    re.compile(r'(https?://[^\s"\'<>\\]+?\.mp4[^\s"\'<>\\]*)', re.I),
]
RE_JS = [
    re.compile(r'["\'](?:videoUrl|video_url|hlsUrl|hls_url|playUrl|srcUrl|source)["\']\s*:\s*["\']([^"\']+)["\']', re.I),
]
RE_TITLE = [
    re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S),
]


def clean_name(s: str, maxlen: int = 120) -> str:
    s = re.sub(r"[\r\n\t]+", " ", s or "")
    s = re.sub(r'[\\/:*?"<>|]', "_", s).strip().strip(".")
    s = re.sub(r"\s{2,}", " ", s)
    return (s or "video")[:maxlen]


def _client(timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
    )


def _get(client: httpx.Client, url: str, referer: str | None = None, tries: int = 3) -> httpx.Response:
    last = None
    for i in range(tries):
        try:
            headers = {"Referer": referer} if referer else {}
            r = client.get(url, headers=headers)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
            if r.status_code in (403, 404):
                break
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {str(exc)[:80]}"
        time.sleep(0.6 * (i + 1))
    raise RuntimeError(f"请求失败 {url[:80]} -> {last}")


def parse_page(client: httpx.Client, page_url: str) -> tuple[str, str]:
    html = _get(client, page_url).text
    title = ""
    for pat in RE_TITLE:
        m = pat.search(html)
        if m:
            title = clean_name(m.group(1))
            break
    title = re.sub(r"\s*[-|]\s*(91视频|91自拍|九色视频|91porny).*$", "", title, flags=re.I).strip()
    cands: list[str] = []
    for pat in RE_ATTR + RE_JS + RE_ANY:
        for m in pat.finditer(html):
            u = m.group(1).replace("\\/", "/").replace("&amp;", "&").strip()
            if u and u not in cands:
                cands.append(u)
    cands = [urljoin(page_url, u) for u in cands]
    m3u8 = [u for u in cands if ".m3u8" in u.lower()]
    mp4 = [u for u in cands if ".mp4" in u.lower()]
    if m3u8:
        return m3u8[0], title
    if mp4:
        return mp4[0], title
    raise RuntimeError("页面里没找到 m3u8 / mp4 地址")


def parse_segments(text: str, base_url: str):
    base_dir = base_url.rsplit("/", 1)[0] + "/"
    segs: list[dict] = []
    key = None
    seq = 0
    is_fmp4 = "#EXT-X-MAP" in text
    init_url = None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                seq = int(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("#EXT-X-KEY:"):
            attrs = dict(re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line.split(":", 1)[1]))
            method = attrs.get("METHOD", "NONE").strip('"')
            if method == "NONE":
                key = None
            else:
                uri = attrs.get("URI", "").strip('"')
                iv = attrs.get("IV", "").strip('"')
                key = {"method": method, "uri": urljoin(base_dir, uri) if uri else None, "iv": iv or None}
        elif line.startswith("#EXT-X-MAP:"):
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                init_url = urljoin(base_dir, m.group(1))
        elif line.startswith("#"):
            continue
        else:
            segs.append({"url": urljoin(base_dir, line), "key": key, "idx": len(segs)})
    return segs, init_url, is_fmp4, seq


def _merge_ts(ts_dir: str, seg_count: int, out_file: str) -> None:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("没找到 ffmpeg")
    concat = os.path.join(ts_dir, "concat.txt")
    with open(concat, "w", encoding="utf-8") as f:
        for i in range(seg_count):
            p = os.path.join(ts_dir, f"{i:06d}.ts")
            if os.path.exists(p):
                f.write(f"file '{p}'\n")
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat,
           "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", out_file]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not os.path.exists(out_file):
        cmd2 = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac",
                "-movflags", "+faststart", out_file]
        p2 = subprocess.run(cmd2, capture_output=True, text=True)
        if p2.returncode != 0:
            raise RuntimeError("ffmpeg 合并失败: " + (p2.stderr or p.stderr or "")[-300:])


def ffmpeg_direct(m3u8_url: str, out_file: str, referer: str, timeout: int = 1800) -> None:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("没找到 ffmpeg")
    hdr = f"Referer: {referer}\r\nUser-Agent: {UA}\r\n"
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "warning", "-headers", hdr, "-i", m3u8_url,
           "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", out_file]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 or not os.path.exists(out_file):
        raise RuntimeError("ffmpeg 直抓失败: " + (p.stderr or "")[-200:])


def download(url: str, out_dir: str, name: str | None = None, *, jobs: int = 6,
             keep_ts: bool = False, force_ffmpeg: bool = False, timeout: float = 30.0):
    """下载一个视频（详情页或 m3u8）。返回 (输出文件路径, 标题)。"""
    os.makedirs(out_dir, exist_ok=True)
    client = _client(timeout)
    try:
        low = url.lower()
        if ".m3u8" in low or (".mp4" in low and "/video/view/" not in low):
            stream_url, title, referer = url, "", (urlparse(url).scheme + "://" + urlparse(url).netloc + "/")
        else:
            stream_url, title = parse_page(client, url)
            referer = DEFAULT_REFERER
        out_name = clean_name(name or title or "video")
        out_file = os.path.join(out_dir, out_name + ".mp4")
        base, i = os.path.splitext(out_file)[0], 1
        while os.path.exists(out_file):
            out_file = f"{base}_{i}.mp4"
            i += 1

        if force_ffmpeg or (".mp4" in stream_url.lower() and ".m3u8" not in stream_url.lower()):
            if ".mp4" in stream_url.lower() and ".m3u8" not in stream_url.lower():
                r = _get(client, stream_url, referer, tries=1)
                Path(out_file).write_bytes(r.content)
            else:
                ffmpeg_direct(stream_url, out_file, referer)
            return out_file, title

        text = _get(client, stream_url, referer).text
        if "#EXT-X-STREAM-INF" in text:
            for line in text.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    stream_url = urljoin(stream_url, line)
                    text = _get(client, stream_url, referer).text
                    break
        segs, init_url, is_fmp4, _seq = parse_segments(text, stream_url)
        if not segs:
            raise RuntimeError("m3u8 里没有分片")
        if is_fmp4 or any(s["key"] for s in segs):
            ffmpeg_direct(stream_url, out_file, referer)
            return out_file, title

        ts_dir = tempfile.mkdtemp(prefix="hls_")
        try:
            def one(seg: dict) -> bool:
                dest = os.path.join(ts_dir, f"{seg['idx']:06d}.ts")
                if os.path.exists(dest) and os.path.getsize(dest) > 0:
                    return True
                for attempt in range(3):
                    try:
                        r = _get(client, seg["url"], referer, tries=1)
                        if r.content:
                            Path(dest).write_bytes(r.content)
                            return True
                    except Exception:  # noqa: BLE001
                        time.sleep(0.5 * (attempt + 1))
                return False

            if init_url:
                try:
                    Path(os.path.join(ts_dir, "init.ts")).write_bytes(_get(client, init_url, referer).content)
                except Exception:  # noqa: BLE001
                    pass
            with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
                list(pool.map(one, segs))
            _merge_ts(ts_dir, len(segs), out_file)
        finally:
            if keep_ts:
                pass
            else:
                shutil.rmtree(ts_dir, ignore_errors=True)
        return out_file, title
    finally:
        client.close()
