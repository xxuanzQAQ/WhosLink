"""渲染基础设施：调色板、渐变、圆角裁切、文字排版、图片加载。"""

from __future__ import annotations

from io import BytesIO
from typing import Iterable, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from gsuid_core.utils.fonts.fonts import core_font

from ..api.client import get_bytes
from ..config import conf

# ---------- 调色板 ----------
BG_TOP = (18, 20, 26)
BG_BOTTOM = (28, 31, 40)
CARD = (34, 37, 47)
CARD_SOFT = (44, 48, 60)
TEXT_MAIN = (240, 242, 246)
TEXT_SUB = (154, 160, 173)
TEXT_DIM = (108, 114, 127)
ACCENT = (255, 92, 122)
ACCENT_2 = (255, 176, 96)
OK = (46, 168, 106)
WARN = (219, 166, 46)
BAD = (214, 69, 65)


def font(size: int, weight: float = 630.0) -> ImageFont.FreeTypeFont:
    return core_font(size, weight)


def vertical_gradient(size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    width, height = size
    base = Image.new("RGB", (1, height))
    px = base.load()
    for y in range(height):
        ratio = y / max(1, height - 1)
        px[0, y] = (
            int(top[0] + (bottom[0] - top[0]) * ratio),
            int(top[1] + (bottom[1] - top[1]) * ratio),
            int(top[2] + (bottom[2] - top[2]) * ratio),
        )
    return base.resize((width, height)).convert("RGBA")


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def fit_cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.4))


def mask_round(img: Image.Image, radius: int) -> Image.Image:
    img = img.convert("RGBA")
    img.putalpha(rounded_mask(img.size, radius))
    return img


def bottom_shade(img: Image.Image, height: int, color: tuple[int, int, int] = BG_TOP) -> None:
    """在图片底部画一段渐变遮罩，便于压标题。"""
    width, total = img.size
    height = min(height, total)
    shade = Image.new("RGBA", (1, height))
    px = shade.load()
    for y in range(height):
        alpha = int(255 * (y / max(1, height - 1)) ** 1.5)
        px[0, y] = (color[0], color[1], color[2], alpha)
    img.alpha_composite(shade.resize((width, height)), (0, total - height))


def wrap_text(text: str, fnt: ImageFont.FreeTypeFont, max_width: int, max_lines: int = 0) -> list[str]:
    """按像素宽度断行，中英混排都吃。"""
    text = (text or "").replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return []
    lines: list[str] = []
    current = ""
    for char in text:
        trial = current + char
        if fnt.getlength(trial) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = char
        if max_lines and len(lines) >= max_lines:
            break
    if current and (not max_lines or len(lines) < max_lines):
        lines.append(current)
    if max_lines and len(lines) >= max_lines and len("".join(lines)) < len(text):
        last = lines[-1]
        while last and fnt.getlength(last + "…") > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def draw_lines(
    draw: ImageDraw.ImageDraw,
    lines: Iterable[str],
    xy: tuple[int, int],
    fnt: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    spacing: int = 10,
) -> int:
    """返回绘制结束后的 y。"""
    x, y = xy
    for line in lines:
        draw.text((x, y), line, font=fnt, fill=fill + (255,) if len(fill) == 3 else fill)
        y += int(fnt.size * 1.32) + spacing
    return y


def pill(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    fnt: ImageFont.FreeTypeFont,
    fg: tuple[int, int, int],
    bg: tuple[int, int, int] = CARD_SOFT,
    pad_x: int = 18,
    pad_y: int = 9,
) -> tuple[int, int]:
    """画一个圆角标签，返回 (宽, 高)。"""
    bbox = draw.textbbox((0, 0), text, font=fnt)
    w = bbox[2] - bbox[0] + pad_x * 2
    h = bbox[3] - bbox[1] + pad_y * 2
    x, y = xy
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg + (255,))
    draw.text((x + pad_x, y + pad_y - bbox[1] + 2), text, font=fnt, fill=fg + (255,))
    return w, h


def shadow_panel(size: tuple[int, int], radius: int, color: tuple[int, int, int] = CARD) -> Image.Image:
    panel = Image.new("RGBA", size, color + (255,))
    return mask_round(panel, radius)


async def load_image(url: str, use_proxy: bool = True, size: Optional[tuple[int, int]] = None) -> Optional[Image.Image]:
    """下载一张图并转成 PIL；代理失败自动用直连重试一次。"""
    if not url:
        return None
    max_bytes = int(conf("max_image_mb") or 8) * 1024 * 1024
    data = await get_bytes(url, use_proxy=use_proxy, headers={"Referer": "https://whos.tv/"}, timeout=20.0, max_bytes=max_bytes)
    if not data and use_proxy:
        data = await get_bytes(url, use_proxy=False, headers={"Referer": "https://whos.tv/"}, timeout=20.0, max_bytes=max_bytes)
    if not data:
        return None
    try:
        img = Image.open(BytesIO(data))
        img.load()
    except Exception:
        return None
    return fit_cover(img, size) if size else img


def placeholder(size: tuple[int, int], text: str = "NO IMAGE") -> Image.Image:
    img = Image.new("RGBA", size, CARD_SOFT + (255,))
    draw = ImageDraw.Draw(img)
    fnt = font(max(16, size[0] // 12))
    bbox = draw.textbbox((0, 0), text, font=fnt)
    draw.text(
        ((size[0] - (bbox[2] - bbox[0])) // 2, (size[1] - (bbox[3] - bbox[1])) // 2),
        text,
        font=fnt,
        fill=TEXT_DIM + (255,),
    )
    return img


def soft_glow(img: Image.Image, color: tuple[int, int, int], radius: int = 40) -> Image.Image:
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(glow)
    draw.ellipse((-radius, -radius, radius * 2, radius * 2), fill=color + (70,))
    return glow.filter(ImageFilter.GaussianBlur(radius))
