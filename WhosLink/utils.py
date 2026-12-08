"""通用小工具：链接抽取 / 格式化。"""

from __future__ import annotations

import re
from typing import Iterable

# 文件名里常见的噪声
_NOISE = re.compile(
    r"(?i)(1080p|720p|2160p|4k|fhd|hd|uncensored|leak|chinese|sub|"
    r"无码|无修正|中文字幕|破解|\[[^\]]*\]|\([^)]*\))"
)

_MAGNET_RE = re.compile(r"magnet:\?xt=urn:btih:[A-Za-z0-9]+[^\s\"'<>]*")
_ED2K_RE = re.compile(r"ed2k://\|file\|[^|\s]+\|\d+\|[A-Za-z0-9]+\|/?")
_HTTP_MEDIA_RE = re.compile(
    r"https?://[^\s\"'<>]+?\.(?:mp4|mkv|avi|wmv|mov|rmvb|ts|m3u8)(?:\?[^\s\"'<>]*)?",
    re.IGNORECASE,
)


def extract_links(text: str) -> list[str]:
    """按优先级抽链接：磁力 > ed2k > 媒体直链。"""
    text = text or ""
    found: list[str] = []
    for pattern in (_MAGNET_RE, _ED2K_RE, _HTTP_MEDIA_RE):
        found.extend(m.group(0) for m in pattern.finditer(text))
    seen: set[str] = set()
    result = []
    for item in found:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def classify_link(url: str) -> str:
    """magnet / ed2k / http / unknown"""
    u = (url or "").strip()
    if u.startswith("magnet:"):
        return "magnet"
    if u.startswith("ed2k://"):
        return "ed2k"
    if u.startswith("http://") or u.startswith("https://"):
        return "http"
    return "unknown"


def strip_noise(text: str) -> str:
    return _NOISE.sub(" ", text or "")


def human_size(size: int | float | None) -> str:
    try:
        num = float(size or 0)
    except (TypeError, ValueError):
        return "未知"
    if num <= 0:
        return "未知"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.2f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return "未知"


def chunk(items: Iterable, size: int) -> list[list]:
    data = list(items)
    return [data[i : i + size] for i in range(0, len(data), size)]


def shorten(text: str, limit: int) -> str:
    text = (text or "").replace("\r", " ").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
