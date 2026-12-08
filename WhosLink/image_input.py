"""从本条消息或引用消息里取出待搜索的图片字节。"""

from __future__ import annotations

import httpx2

from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.message_history import get_history_manager
from gsuid_core.utils.resource_manager import RM
from gsuid_core.utils.image.image_tools import change_ev_image_to_bytes

_HISTORY_RESOURCE_PREFIX = "/api/history/resource/"


def _resource_id(value: str) -> str:
    value = value.strip()
    if value.startswith(_HISTORY_RESOURCE_PREFIX):
        return value[len(_HISTORY_RESOURCE_PREFIX) :].strip()
    return value


def _collect_own_refs(ev: Event) -> list[str]:
    refs: list[str] = []
    for message in ev.content or []:
        if message.type in ("image", "img") and isinstance(message.data, str):
            ref = message.data.strip()
            if ref:
                refs.append(ref)
    for item in ev.image_list:
        if isinstance(item, str) and item.strip():
            refs.append(item.strip())
    for image_id in ev.image_id_list:
        if image_id.strip():
            refs.append(image_id.strip())
    if isinstance(ev.image, str) and ev.image.strip():
        refs.append(ev.image.strip())
    return list(dict.fromkeys(refs))


def _collect_quoted_refs(ev: Event) -> list[str]:
    refs = [item.strip() for item in ev.reply_image_id_list if item.strip()]
    reply_id = (ev.reply_id or "").strip()
    if not reply_id:
        return list(dict.fromkeys(refs))
    record = get_history_manager().find_by_msg_id(ev, reply_id)
    if record is None:
        return list(dict.fromkeys(refs))
    metadata = record.metadata
    raw_ids = metadata.get("image_id_list")
    if isinstance(raw_ids, list):
        refs.extend(item.strip() for item in raw_ids if isinstance(item, str) and item.strip())
    single = metadata.get("image_id")
    if isinstance(single, str) and single.strip():
        refs.append(single.strip())
    raw_images = metadata.get("images")
    if isinstance(raw_images, list):
        refs.extend(item.strip() for item in raw_images if isinstance(item, str) and item.strip())
    return list(dict.fromkeys(refs))


def has_image_ref(ev: Event) -> bool:
    """有没有图可搜：本条消息的图或引用消息里的图都算。"""
    return bool(_collect_own_refs(ev) or _collect_quoted_refs(ev))


async def _read_ref(ref: str) -> bytes | None:
    res_id = _resource_id(ref)
    if RM.has(res_id):
        try:
            return await RM.get(res_id)
        except ValueError as e:
            logger.warning(f"[WhosLink] 资源图片读取失败: {e}")
    try:
        data = await change_ev_image_to_bytes(ref)
    except (ValueError, OSError, TimeoutError, httpx2.HTTPError) as e:
        logger.warning(f"[WhosLink] 图片读取失败: {type(e).__name__}: {e}")
        return None
    return data if isinstance(data, bytes) else None


async def find_search_image(ev: Event) -> bytes | None:
    """优先用本条消息的图，没有再回退到引用消息里的图。"""
    for ref in _collect_own_refs(ev):
        data = await _read_ref(ref)
        if data is not None:
            return data
    for ref in _collect_quoted_refs(ev):
        data = await _read_ref(ref)
        if data is not None:
            return data
    return None
