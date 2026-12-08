"""数据模型：whatslink 验车报告。"""

from __future__ import annotations

from typing import Any
from dataclasses import field, dataclass

from .utils import human_size


@dataclass
class Screenshot:
    time: int = 0
    url: str = ""


@dataclass
class LinkReport:
    url: str = ""
    kind: str = ""
    type: str = "UNKNOWN"
    file_type: str = ""
    name: str = ""
    size: int = 0
    count: int = 0
    error: str = ""
    screenshots: list[Screenshot] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    from_cache: bool = False

    @classmethod
    def from_json(cls, url: str, data: dict[str, Any]) -> "LinkReport":
        shots = [
            Screenshot(time=int(item.get("time") or 0), url=str(item.get("screenshot") or ""))
            for item in (data.get("screenshots") or [])
            if item.get("screenshot")
        ]
        return cls(
            url=url,
            type=str(data.get("type") or "UNKNOWN"),
            file_type=str(data.get("file_type") or ""),
            name=str(data.get("name") or ""),
            size=int(float(data.get("size") or 0)),
            count=int(float(data.get("count") or 0)),
            error=str(data.get("error") or ""),
            screenshots=shots,
        )

    @property
    def size_text(self) -> str:
        return human_size(self.size)

    @property
    def is_ok(self) -> bool:
        return self.type in ("FILE", "FOLDER") and not self.error

    def verdict(self) -> tuple[str, tuple[int, int, int]]:
        """返回（文案, 颜色）。"""
        if self.type == "UNKNOWN" or (not self.name and not self.size):
            return "空车 · 链接没被识别出来", (214, 69, 65)
        if self.type == "FILE":
            if self.file_type == "video" and self.images:
                return "真车 · 有画面，是视频文件", (46, 168, 106)
            if self.file_type == "video":
                return "疑似 · 是视频，但没抽到画面", (219, 166, 46)
            return f"非视频 · 类型 {self.file_type or '未知'}", (219, 166, 46)
        if self.type == "FOLDER":
            if self.images:
                return f"合集车 · 内含 {self.count or '多'} 个文件", (46, 168, 106)
            return "合集 · 没抽到画面，自己点开看", (219, 166, 46)
        return "未知 · 接口没给判断", (128, 128, 128)


@dataclass
class SearchMatch:
    """whos.tv 识图返回的一个候选番号。"""

    code: str
    title: str = ""
    url: str = ""
    score: float | None = None
    cover_url: str = ""
    cover: bytes | None = None

    @property
    def display_code(self) -> str:
        return self.code.upper()

    @property
    def clean_title(self) -> str:
        """去掉标题开头重复的番号，避免卡片里出现两遍。"""
        title = self.title.strip()
        code = self.display_code
        if title.upper().startswith(code):
            return title[len(code) :].lstrip(" ·-|")
        return title


@dataclass
class ImageSearchResult:
    """一次图片搜片的完整结果。"""

    result_url: str = ""
    matches: list[SearchMatch] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.matches
