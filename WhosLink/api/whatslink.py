"""whatslink.info 验车通道。"""

from __future__ import annotations

import asyncio

from ..config import WHATSLINK_API, conf
from ..models import LinkReport
from ..utils import classify_link, shorten
from .client import get_bytes, get_json


class UnsupportedLink(Exception):
    """链接类型不支持验车。"""


SUPPORTED_HINT = "只认磁力（magnet:）、ed2k 和视频直链（.mp4/.mkv 等）；网盘分享页和 thunder:// 验不了"


def _timeout() -> float:
    return float(conf("whatslink_timeout") or 60)


def _use_proxy() -> bool:
    return bool(conf("proxy_for_whatslink"))


async def verify(url: str, want_shots: int | None = None) -> LinkReport:
    kind = classify_link(url)
    if kind == "unknown":
        raise UnsupportedLink(SUPPORTED_HINT)
    status, data, raw = await get_json(
        WHATSLINK_API,
        use_proxy=_use_proxy(),
        params={"url": url},
        headers={"Accept": "application/json", "User-Agent": conf("user_agent") or "Mozilla/5.0"},
        timeout=_timeout(),
    )
    if status != 200 or not isinstance(data, dict):
        if status >= 500:
            raise UnsupportedLink("whatslink 解析失败（服务端 500），ed2k/磁力可能已失效或格式不对")
        raise UnsupportedLink(f"验车接口异常 HTTP {status} {shorten(raw, 100)}")

    report = LinkReport.from_json(url, data)
    report.kind = kind
    if report.type == "UNKNOWN" or (not report.name and not report.size and not report.screenshots):
        return report

    shots = want_shots if want_shots is not None else int(conf("screenshot_count") or 6)
    shots = max(0, min(shots, 9))
    if report.screenshots and shots:
        report.images = await _download_shots([shot.url for shot in report.screenshots[:shots]])
    return report


async def _download_shots(urls: list[str]) -> list[bytes]:
    max_bytes = int(conf("max_image_mb") or 8) * 1024 * 1024
    semaphore = asyncio.Semaphore(6)

    async def one(url: str) -> bytes | None:
        async with semaphore:
            return await get_bytes(
                url,
                use_proxy=_use_proxy(),
                headers={"User-Agent": conf("user_agent") or "Mozilla/5.0", "Referer": "https://whatslink.info/"},
                timeout=25.0,
                max_bytes=max_bytes,
            )

    results = await asyncio.gather(*(one(u) for u in urls), return_exceptions=True)
    return [item for item in results if isinstance(item, bytes)]
