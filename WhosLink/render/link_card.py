"""验车卡：文件信息 + 截图墙 + 判定条（可附对上号的番号信息）。"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from ..models import LinkReport
from ..utils import shorten
from .theme import (
    ACCENT,
    BG_BOTTOM,
    BG_TOP,
    CARD,
    CARD_SOFT,
    TEXT_DIM,
    TEXT_MAIN,
    TEXT_SUB,
    draw_lines,
    fit_cover,
    font,
    mask_round,
    vertical_gradient,
    wrap_text,
)

W = 1000
PAD = 48
MAX_H = 2600


def _load_shot(data: bytes) -> Image.Image | None:
    try:
        img = Image.open(BytesIO(data))
        img.load()
        return img.convert("RGB")
    except Exception:
        return None


async def draw_link_card(report: LinkReport) -> Image.Image:
    shots: list[Image.Image] = []
    for data in report.images[:9]:
        img = _load_shot(data)
        if img is not None:
            shots.append(img)

    verdict_text, verdict_color = report.verdict()

    cols = 3 if len(shots) >= 3 else max(1, len(shots))
    cell_w = (W - PAD * 2 - (cols - 1) * 18) // max(1, cols)
    cell_h = int(cell_w * 0.62)

    canvas = vertical_gradient((W, MAX_H), BG_TOP, BG_BOTTOM)
    draw = ImageDraw.Draw(canvas)

    # 标题 + 判定
    draw.text((PAD, 44), "验 车 报 告", font=font(46, 700), fill=TEXT_MAIN + (255,))
    draw.rounded_rectangle((PAD, 112, PAD + 6, 168), radius=3, fill=verdict_color + (255,))
    draw.text((PAD + 22, 116), verdict_text, font=font(28, 650), fill=verdict_color + (255,))
    draw.text((PAD, 186), f"whatslink.info · {report.kind or 'link'}", font=font(20, 450), fill=TEXT_DIM + (255,))

    # 文件名
    name = report.name or "（接口没给出文件名）"
    name_font = font(32, 650)
    y = draw_lines(draw, wrap_text(name, name_font, W - PAD * 2, 2), (PAD, 232), name_font, TEXT_MAIN, spacing=4)

    # 三列信息
    y += 34
    boxes = [
        ("类型", f"{report.type}/{report.file_type or '未知'}"),
        ("大小", report.size_text),
        ("条目", f"{report.count} 个" if report.count else "—"),
    ]
    box_w = (W - PAD * 2 - 36) // 3
    for index, (label, value) in enumerate(boxes):
        x = PAD + index * (box_w + 18)
        draw.rounded_rectangle((x, y, x + box_w, y + 108), radius=16, fill=CARD + (255,))
        draw.text((x + 18, y + 16), label, font=font(21, 500), fill=TEXT_DIM + (255,))
        draw.text((x + 18, y + 48), shorten(value, 16), font=font(27, 700), fill=TEXT_MAIN + (255,))

    # 截图墙
    y += 140
    if shots:
        draw.text((PAD, y), f"画面（{len(shots)} 张）", font=font(24, 700), fill=ACCENT + (255,))
        y += 42
        for index, shot in enumerate(shots):
            row, col = divmod(index, cols)
            x = PAD + col * (cell_w + 18)
            sy = y + row * (cell_h + 18)
            canvas.alpha_composite(mask_round(fit_cover(shot, (cell_w, cell_h)).convert("RGBA"), 12), (x, sy))
        rows = (len(shots) + cols - 1) // cols
        y += rows * cell_h + (rows - 1) * 18
    else:
        draw.rounded_rectangle((PAD, y, W - PAD, y + 74), radius=14, fill=CARD_SOFT + (255,))
        draw.text(
            (PAD + 22, y + 24),
            "没抽到画面：ed2k 只给文件信息，或源站还在生成截图",
            font=font(21, 450),
            fill=TEXT_SUB + (255,),
        )
        y += 74

    # 底部水印
    y += 40
    draw.line((PAD, y, W - PAD, y), fill=CARD_SOFT + (255,), width=2)
    draw.text((PAD, y + 22), "WhosLink", font=font(20, 500), fill=TEXT_DIM + (255,))

    return canvas.crop((0, 0, W, y + 66)).convert("RGB")
