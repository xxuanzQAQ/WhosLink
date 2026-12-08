"""用 DrissionPage（真浏览器）过 whos.tv 的 Cloudflare 自动验证。

思路来自 CloudflareBypassForScraping：浏览器本身不是 webdriver，CF 不会一直卡在
"Just a moment"。这里只负责拿 cf_clearance + 浏览器 UA，后续请求仍交给 httpx。
"""

from __future__ import annotations

import os
import time
import atexit
import random
import shutil
import platform
import subprocess
from glob import glob
from typing import Final
from pathlib import Path
from dataclasses import dataclass

BASE_URL: Final = "https://whos.tv"
_CHALLENGE_MARKERS: Final = ("Just a moment", "请稍候", "正在进行安全验证")

_XVFB_PROC: subprocess.Popen[bytes] | None = None
_XVFB_DISPLAY = ""


class CfSolveError(Exception):
    """CF 验证求解失败。"""


@dataclass
class CfSolution:
    cookies: dict[str, str]
    user_agent: str


def _candidate_browsers() -> list[str]:
    system = platform.system()
    candidates: list[str] = []
    if system == "Windows":
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates += [
            rf"{program_files}\Google\Chrome\Application\chrome.exe",
            rf"{program_files_x86}\Google\Chrome\Application\chrome.exe",
            rf"{local_app}\Google\Chrome\Application\chrome.exe",
            rf"{program_files}\Microsoft\Edge\Application\msedge.exe",
        ]
    elif system == "Darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    else:
        candidates += [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/snap/bin/chromium",
        ]

    playwright_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    patterns = [
        "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
        "~/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
        "/root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
        "/root/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
        "/home/*/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
        "/home/*/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
    ]
    if playwright_root:
        patterns += [
            f"{playwright_root}/chromium-*/chrome-linux*/chrome",
            f"{playwright_root}/chromium-*/chrome-linux/chrome",
        ]
    for pattern in patterns:
        candidates += sorted(glob(str(Path(pattern).expanduser())), reverse=True)
    return candidates


def find_browser_path(explicit: str) -> str:
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return str(path)
        raise CfSolveError(f"cf_browser_path 指向的文件不存在：{explicit}")
    for candidate in _candidate_browsers():
        if Path(candidate).is_file():
            return candidate
    raise CfSolveError("找不到 Chrome/Chromium。装一个 Chrome，或在配置 cf_browser_path 里填浏览器路径。")


def _stop_xvfb() -> None:
    global _XVFB_PROC
    if _XVFB_PROC is not None and _XVFB_PROC.poll() is None:
        _XVFB_PROC.terminate()
        try:
            _XVFB_PROC.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _XVFB_PROC.kill()
    _XVFB_PROC = None


def _start_xvfb() -> None:
    """Linux 无桌面时起一个 Xvfb；有头浏览器才过得了 CF。"""
    global _XVFB_PROC, _XVFB_DISPLAY
    if os.environ.get("DISPLAY"):
        return
    if platform.system() != "Linux":
        return
    if _XVFB_PROC is not None and _XVFB_PROC.poll() is None:
        os.environ["DISPLAY"] = _XVFB_DISPLAY
        return
    xvfb = shutil.which("Xvfb")
    if not xvfb:
        raise CfSolveError("Linux 下需要 Xvfb 才能有头运行浏览器，安装：sudo apt install -y xvfb")
    for _ in range(20):
        number = random.randint(90, 199)
        if not Path(f"/tmp/.X11-unix/X{number}").exists():
            break
    else:
        raise CfSolveError("找不到空闲的 Xvfb display")
    display = f":{number}"
    proc = subprocess.Popen(
        [xvfb, display, "-screen", "0", "1366x900x24", "-nolisten", "tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    socket_path = Path(f"/tmp/.X11-unix/X{number}")
    for _ in range(30):
        if socket_path.exists() or proc.poll() is not None:
            break
        time.sleep(0.1)
    if proc.poll() is not None:
        raise CfSolveError("Xvfb 启动失败")
    _XVFB_PROC = proc
    _XVFB_DISPLAY = display
    os.environ["DISPLAY"] = display
    atexit.register(_stop_xvfb)


def _is_challenge(title: str, page_source: str) -> bool:
    text = f"{title}\n{page_source[:4000]}"
    return any(marker in text for marker in _CHALLENGE_MARKERS)


def _extract_cookies(items: list[dict[str, object]]) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for item in items:
        name = item.get("name")
        value = item.get("value")
        if isinstance(name, str) and isinstance(value, str):
            cookies[name] = value
    return cookies


def solve_cloudflare(proxy: str, timeout: int, browser_path: str) -> CfSolution:
    try:
        from DrissionPage import ChromiumPage, ChromiumOptions
    except ImportError as e:
        raise CfSolveError("没装 DrissionPage，执行：pip install DrissionPage") from e

    try:
        _start_xvfb()
        path = find_browser_path(browser_path)
        options = ChromiumOptions()
        options.set_browser_path(path)
        if proxy:
            options.set_proxy(proxy)
        options.set_argument("--no-sandbox")
        options.set_argument("--disable-blink-features=AutomationControlled")
        options.set_argument("--window-size=1366,900")
        options.headless(False)
        options.auto_port(True)
        options.set_timeouts(base=10, page_load=max(20, timeout))

        page = ChromiumPage(options)
        try:
            page.get(f"{BASE_URL}/", timeout=max(20, timeout))
            deadline = time.monotonic() + max(15, timeout)
            cookies: dict[str, str] = {}
            user_agent = ""
            while time.monotonic() < deadline:
                title = page.title or ""
                cookies = _extract_cookies(page.cookies(all_domains=True))
                if "cf_clearance" in cookies and not _is_challenge(title, page.html or ""):
                    break
                time.sleep(2)
            if "cf_clearance" not in cookies:
                raise CfSolveError("等不到 cf_clearance，可能是代理 IP 被 CF 拉黑了")
            ua = page.run_js("return navigator.userAgent")
            user_agent = ua.strip() if isinstance(ua, str) else ""
            if not user_agent:
                raise CfSolveError("拿不到浏览器 User-Agent")
            picked = {
                name: value
                for name, value in cookies.items()
                if name in ("cf_clearance", "__cf_bm", "whostv_cache_bypass")
            }
            return CfSolution(cookies=picked, user_agent=user_agent)
        finally:
            page.quit()
    except CfSolveError:
        raise
    except Exception as e:
        raise CfSolveError(f"浏览器启动/访问失败：{type(e).__name__}: {e}") from e
