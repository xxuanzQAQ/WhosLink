"""命令层：验车（whatslink.info）+ 图片搜片（whos.tv）。"""

from __future__ import annotations

import asyncio
import hashlib

import httpx
from PIL import Image

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment
from gsuid_core.utils.image.convert import convert_img

from . import cache
from .api import whostv, whatslink
from .utils import shorten, extract_links
from .config import conf
from .models import LinkReport, ImageSearchResult
from .render import draw_link_card, draw_search_card
from .api.whostv import (
    WhosAuthError,
    WhosQuotaError,
    WhosConfigError,
    WhosSearchError,
    WhosCloudflareError,
)
from .image_input import has_image_ref, find_search_image
from .api.whatslink import UnsupportedLink

sv_verify = SV("whos验车", priority=5)
sv_auto = SV("whos自动验车", priority=5)
sv_search = SV("whos图片搜片", priority=5)
sv_search_auto = SV("whos图片自动搜片", priority=5)

SEARCH_COMMANDS = ("搜片", "识图", "以图搜片", "whos搜片")

LINK_REGEX = (
    r"(magnet:\?xt=urn:btih:[A-Za-z0-9]+[^\s\"'<>]*"
    r"|ed2k://\|file\|[^|\s]+\|\d+\|[A-Za-z0-9]+\|/?"
    r"|https?://[^\s\"'<>]+?\.(?:mp4|mkv|avi|mov|wmv|m3u8)(?:\?[^\s\"'<>]*)?)"
)


# ---------------- 公共 ----------------
def _identity(ev: Event) -> str:
    return f"{ev.user_id}:{'g' + str(ev.group_id) if ev.group_id else 'd'}"


def _strip_command(text: str, words: tuple[str, ...]) -> str:
    text = (text or "").strip()
    for word in sorted(words, key=len, reverse=True):
        if text.lower().startswith(word.lower()):
            return text[len(word) :].strip()
    return text


def _allow_image(ev: Event) -> bool:
    mode = (conf("nsfw_mode") or "private").strip().lower()
    if mode == "text":
        return False
    if mode == "all":
        return True
    return ev.user_type == "direct"


async def _cooldown_hit(bot: Bot, ev: Event, scope: str = "any") -> bool:
    seconds = int(conf("cooldown_seconds") or 0)
    left = cache.hit_cooldown(f"{scope}:{_identity(ev)}", seconds)
    if left > 0:
        await bot.send(f"慢一点喵～还要等 {int(left) + 1} 秒")
        return True
    return False


async def _send_card(bot: Bot, ev: Event, image: Image.Image, summary: str) -> None:
    if _allow_image(ev):
        data = await convert_img(image)
        message: list = [MessageSegment.image(data)]
        if conf("send_text_summary"):
            message.append(MessageSegment.text("\n" + summary))
        await bot.send(message)
    else:
        await bot.send(summary + "\n（群里只发文字，想看完整卡片就私聊我）")


def _link_summary(report: LinkReport) -> str:
    verdict, _ = report.verdict()
    return "\n".join(
        [
            verdict,
            shorten(report.name or "未命名", 60),
            f"{report.type}/{report.file_type or '未知'} · {report.size_text} · {report.count} 个条目",
        ]
    )


# ---------------- 验车 ----------------
async def _do_verify(bot: Bot, ev: Event, raw: str) -> None:
    raw = _strip_command(raw, ("whos验车", "验车", "验片"))
    links = extract_links(raw)
    if not links:
        await bot.send("把磁力、ed2k 或视频直链发我，比如：验车 magnet:?xt=urn:btih:xxx")
        return
    url = links[0]
    if await _cooldown_hit(bot, ev, "verify"):
        return

    cache_key = "link:" + hashlib.md5(url.encode("utf-8")).hexdigest()
    cached: LinkReport | None = cache.get(cache_key)
    if cached is not None:
        cached.from_cache = True
        report = cached
    else:
        try:
            report = await whatslink.verify(url)
        except UnsupportedLink as e:
            await bot.send(str(e))
            return
        except Exception as e:
            logger.exception(f"[WhosLink] 验车异常: {e}")
            await bot.send(f"验车失败：{shorten(str(e), 120)}")
            return

    if not report.is_ok:
        await bot.send(f"空车 · 这个链接 whatslink 没认出来（可能失效，或不是它支持的类型）\n{shorten(url, 90)}")
        return

    if not cached:
        cache.put(cache_key, report, int(conf("cache_ttl_link") or 0))

    try:
        card = await draw_link_card(report)
        await _send_card(bot, ev, card, _link_summary(report))
    except Exception as e:
        logger.exception(f"[WhosLink] 验车渲染失败: {e}")
        await bot.send(_link_summary(report))


@sv_verify.on_command(("whos验车", "验车", "验片"), block=True)
async def cmd_verify(bot: Bot, ev: Event):
    await _do_verify(bot, ev, ev.text or "")


@sv_auto.on_regex(LINK_REGEX, block=False)
async def cmd_auto_verify(bot: Bot, ev: Event):
    if not conf("auto_link_parse"):
        return
    text = ev.raw_text or ev.text or ""
    if not extract_links(text):
        return
    try:
        await _do_verify(bot, ev, text)
    except Exception as e:
        logger.warning(f"[WhosLink] 自动验车跳过: {e}")


# ---------------- 图片搜片 ----------------
def _search_summary(result: ImageSearchResult) -> str:
    lines = [f"识图结果 · {len(result.matches)} 个候选"]
    for index, match in enumerate(result.matches[:6], 1):
        score = f" · {match.score:.1f}%" if match.score is not None else ""
        lines.append(f"{index}. {match.display_code}{score}")
        title = match.clean_title
        if title:
            lines.append(f"   {shorten(title, 44)}")
    return "\n".join(lines)


def _is_search_command(text: str) -> bool:
    head = (text or "").strip().lstrip("/!！.。").lower()
    if not head:
        return False
    return any(head.startswith(word.lower()) for word in SEARCH_COMMANDS)


async def _do_search(bot: Bot, ev: Event) -> None:
    if not has_image_ref(ev):
        await bot.send(
            "把要搜的截图和命令一起发，比如：搜片 <图片>；"
            "也可以引用一张图再发「搜片」，或者直接发图并开启「图片自动搜片」。"
        )
        return
    image = await find_search_image(ev)
    if image is None:
        await bot.send("这张图读不出来，换一张 JPG/PNG 截图再试。")
        return
    if await _cooldown_hit(bot, ev, "search"):
        return

    try:
        result = await whostv.client.search_image(image)
    except WhosConfigError as e:
        await bot.send(str(e))
        return
    except WhosQuotaError as e:
        await bot.send(f"{e}\n去 whos.tv 签到或做每日任务攒积分。")
        return
    except WhosCloudflareError as e:
        await bot.send(str(e))
        return
    except WhosAuthError as e:
        await bot.send(str(e))
        return
    except WhosSearchError as e:
        await bot.send(f"搜片失败：{e}")
        return
    except (httpx.HTTPError, OSError) as e:
        await bot.send(f"连接 whos.tv 失败：{type(e).__name__}。检查「代理地址 / 搜片走代理」配置。")
        logger.warning(f"[WhosLink] 搜片网络异常: {e}")
        return

    if result.is_empty:
        await bot.send("没搜到匹配的番号。换一张更清晰、完整的截图再试。")
        return

    summary = _search_summary(result)
    if _allow_image(ev):
        try:
            card = await asyncio.to_thread(draw_search_card, image, result)
            await _send_card(bot, ev, card, summary)
        except (OSError, ValueError) as e:
            logger.exception(f"[WhosLink] 识图卡渲染失败: {e}")
            await bot.send(summary)
    else:
        await bot.send(summary + "\n（群里只发文字，想看完整卡片就私聊我）")


@sv_search.on_command(SEARCH_COMMANDS, block=True)
async def cmd_search(bot: Bot, ev: Event):
    await _do_search(bot, ev)


@sv_search_auto.on_message(block=False)
async def cmd_auto_search(bot: Bot, ev: Event):
    if not conf("auto_image_parse"):
        return
    if not has_image_ref(ev):
        return
    text = ev.raw_text or ev.text or ""
    if ev.command in SEARCH_COMMANDS or _is_search_command(text) or extract_links(text):
        return
    if ev.command in ("whos验车", "验车", "验片"):
        return
    if text.strip().startswith(("验车", "验片", "whos帮助", "验车帮助", "搜片帮助")):
        return
    await _do_search(bot, ev)
