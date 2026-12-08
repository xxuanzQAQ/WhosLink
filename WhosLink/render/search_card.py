"""识图结果卡：查询图 + 候选番号 + 匹配度。"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from .theme import (
    OK,
    BAD,
    CARD,
    WARN,
    ACCENT,
    BG_TOP,
    TEXT_DIM,
    TEXT_SUB,
    BG_BOTTOM,
    CARD_SOFT,
    TEXT_MAIN,
    font,
    pill,
    fit_cover,
    wrap_text,
    draw_lines,
    mask_round,
    placeholder,
    vertical_gradient,
)
from ..utils import shorten
from ..models import SearchMatch, ImageSearchResult

W = 1000
PAD = 48
MAX_H = 3000
ROW_H = 126
ROW_GAP = 14


def _load_image(data: bytes | Image.Image | None) -> Image.Image | None:
    if data is None:
        return None
    if isinstance(data, Image.Image):
        return data.convert("RGB")
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except (OSError, ValueError):
        return None
    return image.convert("RGB")


def _score_color(score: float) -> tuple[int, int, int]:
    if score >= 80:
        return OK
    if score >= 60:
        return WARN
    return BAD


def _draw_row(draw: ImageDraw.ImageDraw, canvas: Image.Image, match: SearchMatch, top: int) -> None:
    draw.rounded_rectangle((PAD, top, W - PAD, top + ROW_H), radius=16, fill=CARD + (255,))

    cover_w, cover_h = 168, 96
    cover_x, cover_y = PAD + 16, top + 15
    cover = _load_image(match.cover)
    if cover is not None:
        thumb = mask_round(fit_cover(cover, (cover_w, cover_h)).convert("RGBA"), 10)
        canvas.alpha_composite(thumb, (cover_x, cover_y))
    else:
        canvas.alpha_composite(placeholder((cover_w, cover_h), "NO COVER"), (cover_x, cover_y))

    text_x = cover_x + cover_w + 18
    score_font = font(22, 700)
    score_text = f"{match.score:.1f}%" if match.score is not None else ""
    score_w = 0
    if score_text:
        bbox = draw.textbbox((0, 0), score_text, font=score_font)
        score_w = bbox[2] - bbox[0] + 36

    draw.text(
        (text_x, top + 14),
        shorten(match.display_code, 32),
        font=font(28, 700),
        fill=TEXT_MAIN + (255,),
    )
    title_width = W - PAD - 16 - text_x - (score_w + 12 if score_text else 0)
    title_lines = wrap_text(match.clean_title or "（没给标题）", font(20, 500), title_width, max_lines=2)
    draw_lines(draw, title_lines, (text_x, top + 52), font(20, 500), TEXT_SUB, spacing=2)
    if score_text:
        pill(
            draw,
            (W - PAD - 16 - score_w, top + 14),
            score_text,
            score_font,
            _score_color(match.score or 0),
            bg=CARD_SOFT,
        )


def draw_search_card(query_image: bytes | Image.Image | None, result: ImageSearchResult) -> Image.Image:
    canvas = vertical_gradient((W, MAX_H), BG_TOP, BG_BOTTOM)
    draw = ImageDraw.Draw(canvas)

    draw.text((PAD, 44), "图 片 搜 片", font=font(46, 700), fill=TEXT_MAIN + (255,))
    draw.text(
        (PAD, 112),
        f"{len(result.matches)} 个候选",
        font=font(22, 500),
        fill=ACCENT + (255,),
    )

    query_w, query_h = 220, 140
    query_x = W - PAD - query_w
    query = _load_image(query_image)
    if query is not None:
        thumb = mask_round(fit_cover(query, (query_w, query_h)).convert("RGBA"), 14)
        canvas.alpha_composite(thumb, (query_x, 36))
    else:
        canvas.alpha_composite(placeholder((query_w, query_h), "NO IMAGE"), (query_x, 36))
    draw.text((query_x, 184), "查询图", font=font(18, 450), fill=TEXT_DIM + (255,))

    y = 226
    if result.matches:
        for index, match in enumerate(result.matches):
            _draw_row(draw, canvas, match, y + index * (ROW_H + ROW_GAP))
        y += len(result.matches) * (ROW_H + ROW_GAP) - ROW_GAP
    else:
        draw.rounded_rectangle((PAD, y, W - PAD, y + 86), radius=14, fill=CARD_SOFT + (255,))
        draw.text(
            (PAD + 24, y + 28),
            "没匹配到番号，换一张更清晰、完整的截图再试",
            font=font(22, 500),
            fill=TEXT_SUB + (255,),
        )
        y += 86

    y += 34
    draw.line((PAD, y, W - PAD, y), fill=CARD_SOFT + (255,), width=2)
    draw.text((PAD, y + 20), "WhosLink · 识图", font=font(20, 500), fill=TEXT_DIM + (255,))
    return canvas.crop((0, 0, W, y + 64)).convert("RGB")
