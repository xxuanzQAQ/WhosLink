"""插件帮助：文字命令表 + 向核心帮助面板注册图标。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment

from ..config import conf
from ..render.theme import ACCENT, font, vertical_gradient

ICON_PATH = Path(__file__).resolve().parent.parent.parent / "ICON.png"

sv_help = SV("whos帮助", priority=5)

HELP_TEXT = """WhosLink · 验车 / 识图
──────────────
验车 <链接>      磁力 / ed2k / 直链 → 验车报告
搜片 <图片>      whos.tv 以图搜番号（需配置账号）
引用图片发「搜片」也能搜；消息里出现链接会自动验
whos帮助         这张表
──────────────
配置里可改：账号、代理、出图范围(nsfw_mode)、搜片候选数、冷却、缓存。"""


def ensure_icon() -> Image.Image | None:
    """没有 ICON.png 就现场画一个，保证帮助面板有图。"""
    if ICON_PATH.is_file():
        try:
            return Image.open(ICON_PATH)
        except Exception:
            pass
    try:
        size = 512
        img = vertical_gradient((size, size), (26, 22, 30), (48, 26, 36))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((36, 36, size - 36, size - 36), radius=72, outline=ACCENT + (255,), width=6)
        fnt = font(96, 700)
        text = "whos"
        bbox = draw.textbbox((0, 0), text, font=fnt)
        draw.text(
            ((size - (bbox[2] - bbox[0])) // 2, (size - (bbox[3] - bbox[1])) // 2 - 40),
            text,
            font=fnt,
            fill=(255, 255, 255, 255),
        )
        sub = font(48, 500)
        sub_bbox = draw.textbbox((0, 0), "验车", font=sub)
        draw.text(
            ((size - (sub_bbox[2] - sub_bbox[0])) // 2, size // 2 + 90),
            "验车",
            font=sub,
            fill=(255, 176, 96, 255),
        )
        img.convert("RGB").save(ICON_PATH)
        return img
    except Exception as e:
        logger.warning(f"[WhosLink] 生成图标失败: {e}")
        return None


@sv_help.on_fullmatch(("whos帮助", "验车帮助", "搜片帮助"), block=True)
async def cmd_help(bot: Bot, ev: Event):
    mode = conf("nsfw_mode") or "private"
    text = f"{HELP_TEXT}\n\n当前出图范围：{mode}"
    icon = ensure_icon()
    if icon is not None and ev.user_type == "direct":
        await bot.send(
            [
                MessageSegment.image(icon.convert("RGB").resize((420, 420))),
                MessageSegment.text("\n" + text),
            ]
        )
    else:
        await bot.send(text)


def register() -> None:
    try:
        from gsuid_core.help.utils import register_help

        icon = ensure_icon()
        if icon is not None:
            register_help("WhosLink", "whos帮助", icon)
    except Exception as e:
        logger.debug(f"[WhosLink] 帮助注册跳过: {e}")


register()
