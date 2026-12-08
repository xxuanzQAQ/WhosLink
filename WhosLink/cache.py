"""进程内 TTL 缓存 + 同用户冷却。重启即清，不落盘。"""

from __future__ import annotations

import time
from threading import Lock
from typing import Any, Optional

_store: dict[str, tuple[float, Any]] = {}
_lock = Lock()
_cooldown: dict[str, float] = {}


def put(key: str, value: Any, ttl: int) -> None:
    if ttl <= 0:
        return
    with _lock:
        _store[key] = (time.time() + ttl, value)


def get(key: str) -> Optional[Any]:
    with _lock:
        item = _store.get(key)
        if not item:
            return None
        expire_at, value = item
        if expire_at < time.time():
            _store.pop(key, None)
            return None
        return value


def cleanup() -> int:
    now = time.time()
    with _lock:
        dead = [k for k, (exp, _) in _store.items() if exp < now]
        for k in dead:
            _store.pop(k, None)
    return len(dead)


def stats() -> tuple[int, int]:
    """(有效条数, 冷却中的用户数)"""
    now = time.time()
    with _lock:
        valid = sum(1 for exp, _ in _store.values() if exp >= now)
        cooling = sum(1 for exp in _cooldown.values() if exp >= now)
    return valid, cooling


def hit_cooldown(identity: str, seconds: int) -> float:
    """命中冷却返回剩余秒数，否则占位并返回 0。"""
    if seconds <= 0:
        return 0.0
    now = time.time()
    with _lock:
        expire_at = _cooldown.get(identity, 0)
        if expire_at > now:
            return expire_at - now
        _cooldown[identity] = now + seconds
    return 0.0
