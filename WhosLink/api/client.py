"""HTTP 客户端：按「是否代理」分池复用 httpx.AsyncClient。"""

from __future__ import annotations

import httpx

from gsuid_core.logger import logger

from ..config import conf

_clients: dict[bool, httpx.AsyncClient] = {}


def get_client(use_proxy: bool) -> httpx.AsyncClient:
    client = _clients.get(use_proxy)
    if client is not None and not client.is_closed:
        return client

    proxy = (conf("proxy_url") or "").strip() if use_proxy else ""
    kwargs: dict = {
        "timeout": httpx.Timeout(60.0, connect=10.0),
        "follow_redirects": True,
        "headers": {
            "User-Agent": conf("user_agent") or "",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        },
    }
    if proxy:
        kwargs["proxy"] = proxy
    try:
        client = httpx.AsyncClient(**kwargs)
    except Exception as e:  # 代理写错时不要把插件带崩
        logger.warning(f"[WhosLink] 创建客户端失败({proxy}): {e}，退回直连")
        kwargs.pop("proxy", None)
        client = httpx.AsyncClient(**kwargs)
    _clients[use_proxy] = client
    return client


async def close_all() -> None:
    for key, client in list(_clients.items()):
        try:
            await client.aclose()
        except Exception:
            pass
        _clients.pop(key, None)


async def get_json(
    url: str,
    *,
    use_proxy: bool,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float | None = None,
) -> tuple[int, dict | list | None, str]:
    client = get_client(use_proxy)
    try:
        resp = await client.get(
            url,
            params=params,
            headers=headers,
            timeout=timeout or httpx.USE_CLIENT_DEFAULT,
        )
    except Exception as e:
        return 0, None, f"{type(e).__name__}: {e}"
    try:
        data = resp.json()
    except Exception:
        data = None
    return resp.status_code, data, resp.text[:400]


async def get_text(
    url: str,
    *,
    use_proxy: bool,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float | None = None,
) -> tuple[int, str]:
    client = get_client(use_proxy)
    try:
        resp = await client.get(
            url,
            params=params,
            headers=headers,
            timeout=timeout or httpx.USE_CLIENT_DEFAULT,
        )
    except Exception:
        return 0, ""
    return resp.status_code, resp.text


async def get_bytes(
    url: str,
    *,
    use_proxy: bool,
    headers: dict | None = None,
    timeout: float | None = None,
    max_bytes: int = 8 * 1024 * 1024,
) -> bytes | None:
    client = get_client(use_proxy)
    try:
        resp = await client.get(
            url,
            headers=headers,
            timeout=timeout or httpx.USE_CLIENT_DEFAULT,
        )
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    content = resp.content
    if not content or len(content) > max_bytes:
        return None
    return content


async def post_json(
    url: str,
    payload: dict,
    *,
    use_proxy: bool,
    headers: dict | None = None,
    timeout: float | None = None,
) -> tuple[int, dict | None, dict[str, str]]:
    client = get_client(use_proxy)
    hdrs = {"Accept": "application/json", "Content-Type": "application/json", "Origin": "https://whos.tv"}
    if headers:
        hdrs.update(headers)
    try:
        resp = await client.post(url, json=payload, headers=hdrs, timeout=timeout or httpx.USE_CLIENT_DEFAULT)
    except Exception as e:
        return 0, {"error": f"{type(e).__name__}: {e}"}, {}
    try:
        data = resp.json()
    except Exception:
        data = {"raw": resp.text[:400]}
    cookies = {k: v for k, v in resp.cookies.items()}
    return resp.status_code, data, cookies
