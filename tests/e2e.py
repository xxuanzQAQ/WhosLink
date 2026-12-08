"""端到端自测：离线解析/渲染/命令，另可选实机验车。

cd /root/gsuid_core
.venv/bin/python3 gsuid_core/plugins/WhosLink/tests/e2e.py          # 离线
.venv/bin/python3 gsuid_core/plugins/WhosLink/tests/e2e.py --live   # 额外跑 whatslink
"""

import sys
import base64
import asyncio
from io import BytesIO

sys.path.insert(0, "/root/gsuid_core")
sys.path.insert(0, "/root/gsuid_core/gsuid_core/plugins")

from PIL import Image
from WhosLink.WhosLink import commands as C, image_input as II
from WhosLink.WhosLink.api import whostv
from WhosLink.WhosLink.models import SearchMatch, ImageSearchResult
from WhosLink.WhosLink.render import draw_search_card

from gsuid_core.models import Event
from gsuid_core.utils.resource_manager import RM

MAGNET = "magnet:?xt=urn:btih:dd8255ecdc7ca55fb0bbf81323d87062db1f6d1c"


class FakeBot:
    def __init__(self):
        self.sent: list = []

    async def send(self, message, *args, **kwargs):
        self.sent.append(message)
        return None


def make_event(text: str, user_type: str = "direct", image_list: list | None = None) -> Event:
    return Event(
        user_id="10001",
        user_type=user_type,
        group_id=None if user_type == "direct" else "20002",
        user_pm=1,
        text=text,
        raw_text=text,
        command=text.split(" ")[0],
        image_list=image_list or [],
    )


def describe(message) -> str:
    if isinstance(message, str):
        return f"text({len(message)}): {message[:40]!r}"
    if isinstance(message, list):
        parts = []
        for item in message:
            if isinstance(item, str):
                parts.append(f"str[{len(item)}]")
            else:
                kind = getattr(item, "type", "?")
                data = getattr(item, "data", None)
                size = len(data) if isinstance(data, (bytes, str)) else 0
                parts.append(f"{kind}[{size}]")
        return "list: " + " + ".join(parts)
    return type(message).__name__


def sample_image() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (320, 180), (38, 40, 48)).save(buffer, "JPEG")
    return buffer.getvalue()


def encode_cover(url: str, key: int = 0x5A) -> str:
    return "".join(f"{ord(char) ^ key:02x}" for char in url) + f"{key:02x}"


def sample_html() -> str:
    cover = encode_cover("https://example.com/cover.jpg")
    return f"""
    <div class="rounded-xl overflow-hidden bg-white/3">
      <div>
        <a href="/videos/test-001"><div data-cover-src="{cover}" class="lazy-cover-skeleton"></div></a>
        <div>88.5%</div>
        <a href="/videos/test-001"><p class="text-sm">TEST-001 测试用户A的截图</p></a>
      </div>
    </div>
    <div class="rounded-xl overflow-hidden bg-white/3">
      <div>
        <a href="/videos/test-001-uncensored-leak"><div data-cover-src="{cover}"></div></a>
        <div>80.0%</div>
        <a href="/videos/test-001-uncensored-leak"><p class="text-sm">TEST-001 重复项</p></a>
      </div>
    </div>
    <div class="rounded-xl overflow-hidden bg-white/3">
      <div>
        <a href="/videos/test-002"><div data-cover-src="{cover}"></div></a>
        <div>61.2%</div>
        <a href="/videos/test-002"><p class="text-sm">TEST-002 第二个候选</p></a>
      </div>
    </div>
    """


def check_parser() -> None:
    matches = whostv.parse_result_html(sample_html(), limit=10)
    assert [item.code for item in matches] == ["test-001", "test-002"], [item.code for item in matches]
    assert matches[0].score == 88.5
    assert matches[0].cover_url == "https://example.com/cover.jpg"
    assert matches[0].clean_title == "测试用户A的截图"
    assert whostv.decode_cover_src(encode_cover("https://example.com/a.jpg")) == "https://example.com/a.jpg"
    print("[OK] 结果解析 / 封面解码 / 番号去重")


async def check_search_command() -> None:
    image = sample_image()

    async def fake_search(_image_bytes: bytes) -> ImageSearchResult:
        return ImageSearchResult(
            result_url="https://whos.tv/s/test",
            matches=[
                SearchMatch(
                    code="test-001",
                    title="TEST-001 测试用户A的截图",
                    url="https://whos.tv/videos/test-001",
                    score=88.5,
                    cover=image,
                )
            ],
        )

    original = whostv.client.search_image
    whostv.client.search_image = fake_search  # type: ignore[method-assign]
    try:
        bot = FakeBot()
        event = make_event(
            "搜片",
            image_list=["base64://" + base64.b64encode(image).decode()],
        )
        await C.cmd_search(bot, event)
    finally:
        whostv.client.search_image = original  # type: ignore[method-assign]

    assert bot.sent, "命令没有回复"
    text = "\n".join(
        item if isinstance(item, str) else "".join(str(getattr(part, "data", "")) for part in item) for item in bot.sent
    )
    assert "TEST-001" in text, text
    print("[OK] 搜片命令:", describe(bot.sent[0]))


async def check_quoted_image_search() -> None:
    image = sample_image()
    res_id = RM.register(image)

    async def fake_search(_image_bytes: bytes) -> ImageSearchResult:
        return ImageSearchResult(
            result_url="https://whos.tv/s/test",
            matches=[
                SearchMatch(
                    code="test-001",
                    title="TEST-001 测试用户A的截图",
                    url="https://whos.tv/videos/test-001",
                    score=88.5,
                    cover=image,
                )
            ],
        )

    class FakeRecord:
        metadata = {"images": [f"/api/history/resource/{res_id}"]}

    class FakeHistory:
        def find_by_msg_id(self, _event: Event, msg_id: str) -> FakeRecord | None:
            return FakeRecord() if msg_id == "quoted-1" else None

    async def no_cooldown(*_args, **_kwargs) -> bool:
        return False

    original = whostv.client.search_image
    original_history = II.get_history_manager
    original_cooldown = C._cooldown_hit
    whostv.client.search_image = fake_search  # type: ignore[method-assign]
    II.get_history_manager = lambda: FakeHistory()  # type: ignore[assignment]
    C._cooldown_hit = no_cooldown  # type: ignore[assignment]
    try:
        direct_bot = FakeBot()
        direct_event = make_event("搜片")
        direct_event.reply_image_id_list = [f"/api/history/resource/{res_id}"]
        await C.cmd_search(direct_bot, direct_event)

        history_bot = FakeBot()
        history_event = make_event("搜片")
        history_event.reply_id = "quoted-1"
        await C.cmd_search(history_bot, history_event)

        empty_bot = FakeBot()
        await C.cmd_search(empty_bot, make_event("搜片"))
    finally:
        whostv.client.search_image = original  # type: ignore[method-assign]
        II.get_history_manager = original_history  # type: ignore[assignment]
        C._cooldown_hit = original_cooldown  # type: ignore[assignment]

    for name, sent in (("资源ID", direct_bot.sent), ("历史回查", history_bot.sent)):
        assert sent, f"{name} 引用图片没有回复"
        text = "\n".join(
            item if isinstance(item, str) else "".join(str(getattr(part, "data", "")) for part in item) for item in sent
        )
        assert "TEST-001" in text, f"{name}: {text}"
        assert "把要搜的截图" not in text, f"{name} 仍在提示补图"
    assert empty_bot.sent and "把要搜的截图" in str(empty_bot.sent[0])
    print("[OK] 引用图片搜片: 资源ID / 历史回查 / 无图提示")


def check_render() -> None:
    image = sample_image()
    result = ImageSearchResult(
        result_url="https://whos.tv/s/test",
        matches=[
            SearchMatch(
                code="test-001",
                title="TEST-001 测试用户A的截图",
                url="https://whos.tv/videos/test-001",
                score=88.5,
                cover=image,
            ),
            SearchMatch(code="test-002", title="TEST-002 第二个候选", url="https://whos.tv/videos/test-002"),
        ],
    )
    card = draw_search_card(image, result)
    assert card.size[0] == 1000 and card.size[1] > 300, card.size
    print("[OK] 结果卡渲染:", card.size)


async def check_live_verify() -> None:
    for scene in ("direct", "group"):
        bot = FakeBot()
        event = make_event(f"验车 {MAGNET}", scene)
        try:
            await C.cmd_verify(bot, event)
        except Exception as e:
            print(f"[FAIL] 实机验车 {scene} -> {type(e).__name__}: {e}")
            continue
        print(f"[OK] 实机验车 {scene} ->", describe(bot.sent[0]) if bot.sent else "空")


async def main() -> None:
    check_parser()
    await check_search_command()
    await check_quoted_image_search()
    check_render()
    if "--live" in sys.argv:
        await check_live_verify()


asyncio.run(main())
