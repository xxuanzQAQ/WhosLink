"""whos.tv 图片搜片通道。

流程：登录 → 查积分 → /api/upload-image-v2 传图 → /upload-search-v2 建任务
→ /search-info/<id> 轮询 → 解析结果页里的 /videos/<番号>。
"""

from __future__ import annotations

import re
import time
import asyncio
from io import BytesIO
from typing import Final

import httpx
from bs4 import BeautifulSoup
from PIL import Image
from bs4.element import Tag

from ..config import conf, get_proxy
from ..models import SearchMatch, ImageSearchResult
from .cf_solver import CfSolveError, solve_cloudflare

BASE_URL: Final = "https://whos.tv"
API_LOGIN: Final = f"{BASE_URL}/api/login"
API_CAN_SEARCH: Final = f"{BASE_URL}/api/user/points/can-search"
API_UPLOAD: Final = f"{BASE_URL}/api/upload-image-v2"
UPLOAD_SEARCH: Final = f"{BASE_URL}/upload-search-v2"
SEARCH_INFO: Final = f"{BASE_URL}/search-info"

DEFAULT_UA: Final = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_UPLOAD_BYTES: Final = 4_000_000
MAX_IMAGE_EDGE: Final = 2560

_VIDEO_LINK_RE: Final = re.compile(r"^/videos/([a-z0-9][a-z0-9-]*)$")
_VIDEO_HREF_RE: Final = re.compile(r'href="/videos/[a-z0-9][a-z0-9-]*"')
_PERCENT_RE: Final = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_SHARE_URL_RE: Final = re.compile(r'data-share-url="(https://whos\.tv/s/[^"]+)"')
_CF_MARKERS: Final = ("Just a moment", "正在进行安全验证", "cf-chl", "__cf_chl")


class WhosError(Exception):
    """whos.tv 搜片相关异常基类。"""


class WhosConfigError(WhosError):
    """账号或代理没配置好。"""


class WhosAuthError(WhosError):
    """登录失败或会话过期。"""


class WhosCloudflareError(WhosError):
    """出口 IP 被 Cloudflare 风控。"""


class WhosQuotaError(WhosError):
    """积分不够搜片。"""

    def __init__(self, message: str, balance: int = 0, required: int = 0) -> None:
        super().__init__(message)
        self.balance = balance
        self.required = required


class WhosSearchError(WhosError):
    """上传、排队或解析失败。"""


# ---------------- 配置读取 ----------------
def _cfg_str(key: str) -> str:
    value: object = conf(key)
    return value.strip() if isinstance(value, str) else ""


def _cfg_int(key: str, default: int) -> int:
    value: object = conf(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return default


def _cfg_bool(key: str) -> bool:
    value: object = conf(key)
    return value if isinstance(value, bool) else False


def _use_proxy() -> bool:
    return _cfg_bool("proxy_for_whos")


# ---------------- JSON 字段收窄 ----------------
def _json_dict(resp: httpx.Response) -> dict[str, object]:
    try:
        payload: object = resp.json()
    except ValueError:
        return {}
    return _as_dict(payload)


def _as_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, object] = {}
    for key, item in value.items():
        if isinstance(key, str):
            result[key] = item
    return result


def _as_str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def _check_cloudflare(resp: httpx.Response) -> None:
    if resp.status_code != 403:
        return
    text = resp.text
    if any(marker in text for marker in _CF_MARKERS):
        raise WhosCloudflareError(
            "whos.tv 的搜片页被 Cloudflare 拦了（当前出口 IP 被判定为风险 IP）。\n"
            "换一个能过 CF 的代理节点再试，或在配置里调整「代理地址 / 搜片走代理」。"
        )


# ---------------- 结果解析 ----------------
def decode_cover_src(value: str) -> str:
    """还原 data-cover-src：末 2 位是十六进制异或密钥，前面是密文。"""
    raw = value.strip()
    if len(raw) < 4:
        return ""
    try:
        key = int(raw[-2:], 16)
    except ValueError:
        return ""
    chars: list[str] = []
    for index in range(0, len(raw) - 2, 2):
        try:
            chars.append(chr(int(raw[index : index + 2], 16) ^ key))
        except ValueError:
            return ""
    url = "".join(chars)
    return url if url.startswith(("http://", "https://")) else ""


def _dedup_key(code: str) -> str:
    suffix = "-uncensored-leak"
    return code[: -len(suffix)] if code.endswith(suffix) else code


def _find_card(anchor: Tag) -> Tag | None:
    node: Tag = anchor
    for _ in range(7):
        parent = node.parent
        if not isinstance(parent, Tag):
            return None
        node = parent
        classes = parent.get("class")
        class_text = " ".join(classes) if isinstance(classes, list) else ""
        if ("rounded-xl" in class_text or "rounded-2xl" in class_text) and _PERCENT_RE.search(
            parent.get_text(" ", strip=True)
        ):
            return parent
    return node


def _extract_title(container: Tag) -> str:
    for tag_name in ("h3", "p"):
        node = container.find(tag_name)
        if isinstance(node, Tag):
            text = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
            if text:
                return text
    text = re.sub(r"\s+", " ", container.get_text(" ", strip=True)).strip()
    return re.sub(r"\b\d{1,3}(?:\.\d+)?\s*%", " ", text).strip()


def _extract_score(container: Tag) -> float | None:
    match = _PERCENT_RE.search(container.get_text(" ", strip=True))
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _extract_cover(container: Tag) -> str:
    node = container.find(attrs={"data-cover-src": True})
    if isinstance(node, Tag):
        value = node.get("data-cover-src")
        if isinstance(value, str):
            url = decode_cover_src(value)
            if url:
                return url
    for img in container.find_all("img", src=True):
        src = img.get("src")
        if isinstance(src, str) and src.startswith(("http://", "https://")):
            return src
    return ""


def extract_share_url(html: str) -> str:
    match = _SHARE_URL_RE.search(html)
    return match.group(1) if match is not None else ""


def parse_result_html(html: str, limit: int = 20) -> list[SearchMatch]:
    """从结果页 / 结果片段里抽候选番号，按匹配度从高到低。"""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, SearchMatch] = {}
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href")
        if not isinstance(href, str):
            continue
        match = _VIDEO_LINK_RE.match(href)
        if match is None:
            continue
        code = match.group(1)
        key = _dedup_key(code)
        if key in found:
            continue
        container = _find_card(anchor) or anchor
        title = _extract_title(container)
        found[key] = SearchMatch(
            code=code,
            title=title or code.upper(),
            url=f"{BASE_URL}/videos/{code}",
            score=_extract_score(container),
            cover_url=_extract_cover(container),
        )
        if len(found) >= limit:
            break
    return sorted(found.values(), key=lambda item: (item.score is None, -(item.score or 0.0)))


# ---------------- 上传图预处理 ----------------
def prepare_upload_image(image_bytes: bytes) -> bytes:
    """把图片压成 4MB 内的 JPEG；解不开就原样上传，让服务端报错。"""
    try:
        image = Image.open(BytesIO(image_bytes))
        image.load()
    except (OSError, ValueError):
        return image_bytes

    if image.format == "JPEG" and len(image_bytes) <= MAX_UPLOAD_BYTES:
        return image_bytes

    try:
        rgb = image.convert("RGB")
        width, height = rgb.size
        if max(width, height) > MAX_IMAGE_EDGE:
            scale = MAX_IMAGE_EDGE / max(width, height)
            rgb = rgb.resize(
                (max(1, int(width * scale)), max(1, int(height * scale))),
                Image.Resampling.LANCZOS,
            )
        buffer = BytesIO()
        for quality in range(82, 40, -8):
            buffer.seek(0)
            buffer.truncate()
            rgb.save(buffer, "JPEG", quality=quality)
            if buffer.tell() <= MAX_UPLOAD_BYTES:
                break
        data = buffer.getvalue()
        return data or image_bytes
    except (OSError, ValueError):
        return image_bytes


# ---------------- 客户端 ----------------
class WhosTvClient:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._client_proxy: str | None = None
        self._client_lock = asyncio.Lock()
        self._login_lock = asyncio.Lock()
        self._cf_lock = asyncio.Lock()
        self._logged_in = False
        self._cred_sig: tuple[str, str] | None = None
        self._cf_ua = ""
        self._cf_solved_at = 0.0

    async def close(self) -> None:
        async with self._client_lock:
            if self._client is not None:
                await self._client.aclose()
            self._client = None
            self._client_proxy = None
            self._logged_in = False
            self._cred_sig = None
            self._cf_ua = ""
            self._cf_solved_at = 0.0

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": _cfg_str("user_agent") or DEFAULT_UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/",
        }

    async def _client_or_create(self) -> httpx.AsyncClient:
        proxy = get_proxy(_use_proxy())
        async with self._client_lock:
            if self._client is not None and not self._client.is_closed and self._client_proxy == proxy:
                return self._client
            if self._client is not None:
                await self._client.aclose()
            timeout = float(_cfg_int("whos_timeout", 90))
            try:
                self._client = httpx.AsyncClient(
                    timeout=httpx.Timeout(timeout, connect=10.0),
                    follow_redirects=False,
                    headers=self._headers(),
                    proxy=proxy or None,
                )
            except (ValueError, TypeError) as e:
                raise WhosConfigError(f"代理地址不可用（{proxy}）：{e}") from e
            self._client_proxy = proxy
            self._logged_in = False
            self._cf_ua = ""
            self._cf_solved_at = 0.0
            return self._client

    async def _credentials(self) -> tuple[str, str]:
        email = _cfg_str("whos_email")
        password = _cfg_str("whos_password")
        if not email or not password:
            raise WhosConfigError("还没有配置 whos.tv 账号。去 WebUI → 插件配置 → WhosLink 填「whos.tv 账号 / 密码」。")
        return email, password

    async def _ensure_login(self) -> None:
        cred = await self._credentials()
        if self._logged_in and self._cred_sig == cred:
            return
        async with self._login_lock:
            cred = await self._credentials()
            if self._logged_in and self._cred_sig == cred:
                return
            client = await self._client_or_create()
            if self._cred_sig != cred:
                # 只清会话 cookie，保留 cf_clearance，否则又会被 CF 拦
                client.cookies.delete("laravel_session")
                client.cookies.delete("XSRF-TOKEN")
            resp = await client.post(
                API_LOGIN,
                json={"username": cred[0], "password": cred[1]},
                headers={"Accept": "application/json"},
            )
            _check_cloudflare(resp)
            data = _json_dict(resp)
            code = _as_int(data.get("code"))
            if code == 200000:
                self._logged_in = True
                self._cred_sig = cred
                return
            message = _as_str(data.get("message")) or f"HTTP {resp.status_code}"
            if code == 400002:
                raise WhosAuthError(f"whos.tv 账号或密码不对：{message}")
            raise WhosAuthError(f"whos.tv 登录失败：{message}（code={code}）")

    def _check_auth(self, resp: httpx.Response) -> None:
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("location", "")
            self._logged_in = False
            raise WhosAuthError(f"whos.tv 登录状态失效（跳转到 {location or '登录页'}），稍后重试")
        if resp.status_code in (401, 419):
            self._logged_in = False
            raise WhosAuthError(f"whos.tv 拒绝了请求（HTTP {resp.status_code}），请检查账号或稍后重试")

    async def _ensure_quota(self) -> None:
        client = await self._client_or_create()
        resp = await client.get(
            API_CAN_SEARCH,
            params={"action": "search_screenshot"},
            headers={"Accept": "application/json"},
        )
        _check_cloudflare(resp)
        self._check_auth(resp)
        data = _json_dict(resp)
        if _as_int(data.get("code")) != 200000:
            return
        payload = _as_dict(data.get("data"))
        if "can_search" not in payload:
            return
        if _as_bool(payload["can_search"]):
            return
        balance = _as_int(payload.get("points_balance"))
        required = _as_int(payload.get("required_points"))
        raise WhosQuotaError(
            f"whos.tv 积分不足：当前 {balance} 积分，图片搜片需要 {required} 积分。",
            balance=balance,
            required=required,
        )

    async def _solve_cf(self, force: bool = False) -> None:
        if not _cfg_bool("cf_bypass"):
            raise WhosCloudflareError(
                "whos.tv 的搜片页被 Cloudflare 拦了。\n"
                "在配置里开启「Cloudflare 验证绕过」并装好 Chrome/Chromium"
                "（Linux 无桌面还要 Xvfb），或换一个能过 CF 的代理节点。"
            )
        async with self._cf_lock:
            age = time.monotonic() - self._cf_solved_at
            if not force and self._cf_ua and age < 1200:
                return
            proxy = get_proxy(_use_proxy())
            timeout = max(25, _cfg_int("cf_timeout", 60))
            try:
                solution = await asyncio.to_thread(
                    solve_cloudflare,
                    proxy,
                    timeout,
                    _cfg_str("cf_browser_path"),
                )
            except CfSolveError as e:
                raise WhosCloudflareError(f"CF 验证没通过：{e}") from e
            client = await self._client_or_create()
            for name, value in solution.cookies.items():
                client.cookies.delete(name)
                client.cookies.set(name, value, domain=".whos.tv")
            if solution.user_agent:
                client.headers["User-Agent"] = solution.user_agent
            self._cf_ua = solution.user_agent
            self._cf_solved_at = time.monotonic()

    async def _ensure_login_cf(self) -> None:
        try:
            await self._ensure_login()
        except WhosCloudflareError:
            await self._solve_cf(force=True)
            await self._ensure_login()

    async def _ensure_quota_cf(self) -> None:
        try:
            await self._ensure_quota()
        except WhosCloudflareError:
            await self._solve_cf(force=True)
            await self._ensure_quota()

    async def _upload_cf(self, image_bytes: bytes) -> str:
        try:
            return await self._upload(image_bytes)
        except WhosCloudflareError:
            await self._solve_cf(force=True)
            return await self._upload(image_bytes)

    async def _start_search_cf(self, path: str) -> tuple[str, str]:
        try:
            return await self._start_search(path)
        except WhosCloudflareError:
            await self._solve_cf(force=True)
            return await self._start_search(path)

    async def _fetch_result_page_cf(self, url: str) -> str:
        try:
            return await self._fetch_result_page(url)
        except WhosCloudflareError:
            await self._solve_cf(force=True)
            return await self._fetch_result_page(url)

    async def _upload(self, image_bytes: bytes) -> str:
        client = await self._client_or_create()
        resp = await client.post(
            API_UPLOAD,
            files={"file": ("frame.jpg", image_bytes, "image/jpeg")},
            headers={"Accept": "application/json"},
        )
        _check_cloudflare(resp)
        self._check_auth(resp)
        data = _json_dict(resp)
        if _as_int(data.get("code")) != 200000:
            message = _as_str(data.get("message")) or f"HTTP {resp.status_code}"
            raise WhosSearchError(f"图片上传失败：{message}")
        payload = _as_dict(data.get("data"))
        path = _as_str(payload.get("path"))
        if not path:
            raise WhosSearchError("图片上传失败：whos.tv 没返回文件路径")
        return path

    async def _start_search(self, path: str) -> tuple[str, str]:
        client = await self._client_or_create()
        resp = await client.post(
            UPLOAD_SEARCH,
            json={"path": path},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        _check_cloudflare(resp)
        self._check_auth(resp)

        data = _json_dict(resp)
        code = _as_int(data.get("code"))
        if code and code != 200000:
            raise WhosSearchError(_as_str(data.get("message")) or "whos.tv 没给出搜片结果")
        payload = _as_dict(data.get("data"))
        if payload:
            data = payload
        if data:
            url = _as_str(data.get("url"))
            if url:
                return "", url if url.startswith("http") else BASE_URL + url
            html = _as_str(data.get("html"))
            if html:
                return html, _as_str(data.get("share_url"))
            status = _as_int(data.get("status"))
            task_id = _as_int(data.get("id"))
            if status == 2:
                raise WhosSearchError(_as_str(data.get("msg")) or "图片没有匹配到结果")
            if task_id > 0:
                return await self._poll(task_id)
            raise WhosSearchError("whos.tv 搜片接口返回了未知格式")

        text = resp.text
        if _VIDEO_HREF_RE.search(text):
            return text, ""
        raise WhosSearchError(f"whos.tv 搜片页返回异常（HTTP {resp.status_code}），稍后再试")

    async def _poll(self, task_id: int) -> tuple[str, str]:
        timeout = max(15, min(_cfg_int("whos_timeout", 90), 300))
        interval = max(1, _cfg_int("whos_poll_interval", 3))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        client = await self._client_or_create()
        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

        while True:
            resp = await client.get(f"{SEARCH_INFO}/{task_id}", headers=headers)
            _check_cloudflare(resp)
            self._check_auth(resp)
            data = _json_dict(resp)
            if data:
                inner = _as_dict(data.get("data"))
                if inner and any(key in inner for key in ("status", "html", "url", "id")):
                    data = inner
                html = _as_str(data.get("html"))
                if html:
                    return html, _as_str(data.get("share_url"))
                url = _as_str(data.get("url"))
                if url:
                    return "", url if url.startswith("http") else BASE_URL + url
                if _as_int(data.get("status")) == 2:
                    raise WhosSearchError(_as_str(data.get("msg")) or "图片没有匹配到结果")
            else:
                text = resp.text.strip()
                if _VIDEO_HREF_RE.search(text):
                    return text, ""
                if text.startswith("http"):
                    return "", text
            if loop.time() >= deadline:
                raise WhosSearchError(f"whos.tv 搜片超时（{timeout} 秒），可能还在排队，稍后再试")
            await asyncio.sleep(interval)

    async def _fetch_result_page(self, url: str) -> str:
        client = await self._client_or_create()
        resp = await client.get(url, headers={"Accept": "text/html"})
        _check_cloudflare(resp)
        if resp.status_code != 200:
            return ""
        return resp.text

    async def _attach_covers(self, matches: list[SearchMatch]) -> None:
        if not matches:
            return
        client = await self._client_or_create()
        max_bytes = max(1, _cfg_int("max_image_mb", 8)) * 1024 * 1024
        semaphore = asyncio.Semaphore(4)

        async def one(match: SearchMatch) -> None:
            if not match.cover_url:
                return
            async with semaphore:
                resp = await client.get(
                    match.cover_url,
                    headers={"Referer": f"{BASE_URL}/"},
                    timeout=20.0,
                )
                if resp.status_code != 200:
                    return
                content = resp.content
                if content and len(content) <= max_bytes:
                    match.cover = content

        await asyncio.gather(*(one(match) for match in matches), return_exceptions=True)

    async def search_image(self, image_bytes: bytes) -> ImageSearchResult:
        try:
            return await self._search_once(image_bytes)
        except WhosAuthError:
            self._logged_in = False
            await self._ensure_login()
            return await self._search_once(image_bytes)

    async def _search_once(self, image_bytes: bytes) -> ImageSearchResult:
        await self._ensure_login_cf()
        await self._ensure_quota_cf()
        limit = max(1, min(_cfg_int("whos_result_limit", 8), 20))
        path = await self._upload_cf(prepare_upload_image(image_bytes))
        html, result_url = await self._start_search_cf(path)
        matches = parse_result_html(html, limit=limit)
        if not matches and result_url:
            page = await self._fetch_result_page_cf(result_url)
            matches = parse_result_html(page, limit=limit)
        if not result_url:
            result_url = extract_share_url(html)
        result = ImageSearchResult(result_url=result_url, matches=matches[:limit])
        if _cfg_bool("whos_download_covers"):
            await self._attach_covers(result.matches)
        return result


client: Final = WhosTvClient()
