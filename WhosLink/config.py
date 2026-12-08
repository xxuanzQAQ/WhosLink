"""插件配置：只剩验车相关。"""

from typing import Final

from gsuid_core.data_store import get_res_path
from gsuid_core.utils.plugins_config.models import (
    GSC,
    GsIntConfig,
    GsStrConfig,
    GsBoolConfig,
)
from gsuid_core.utils.plugins_config.gs_config import StringConfig

PLUGIN_NAME: Final = "WhosLink"
DATA_DIR: Final = get_res_path(PLUGIN_NAME)
CONFIG_PATH: Final = DATA_DIR / "config.json"
CACHE_DIR: Final = DATA_DIR / "cache"

DEFAULT_UA: Final = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

WHATSLINK_API: Final = "https://whatslink.info/api/v1/link"

CONFIG_DEFAULT: dict[str, GSC] = {
    "proxy_url": GsStrConfig(
        title="代理地址",
        desc="开启「验车走代理」时使用，例如 http://127.0.0.1:7890；留空表示直连。",
        data="http://127.0.0.1:7890",
        regex=r"^(|https?://[^\s]+|socks5://[^\s]+)$",
    ),
    "proxy_for_whatslink": GsBoolConfig(
        title="验车走代理",
        desc="whatslink.info 通常直连可用，遇到连不上再开。",
        data=False,
    ),
    "user_agent": GsStrConfig(
        title="请求 UA",
        desc="请求 whatslink 与下载截图时使用。",
        data=DEFAULT_UA,
    ),
    "whatslink_timeout": GsIntConfig(
        title="验车超时（秒）",
        desc="磁力解析偏慢，建议不低于 40。",
        data=60,
    ),
    "screenshot_count": GsIntConfig(
        title="验车截图数量",
        desc="最多取几张画面。",
        data=6,
        options=[1, 2, 3, 4, 6, 9],
    ),
    "auto_link_parse": GsBoolConfig(
        title="自动识别链接验车",
        desc="消息里出现 magnet/ed2k/视频直链时自动出验车卡，不必打命令。",
        data=True,
    ),
    "nsfw_mode": GsStrConfig(
        title="出图范围",
        desc="private=仅私聊出图，群里只发文字摘要；all=群里也出图；text=永远只发文字。",
        data="private",
        options=["private", "all", "text"],
    ),
    "cooldown_seconds": GsIntConfig(
        title="同用户冷却（秒）",
        desc="0 表示不限制。",
        data=10,
    ),
    "cache_ttl_link": GsIntConfig(
        title="验车缓存（秒）",
        desc="同一链接在该时间内不再打接口。",
        data=21600,
        options=[0, 600, 3600, 21600, 86400],
    ),
    "max_image_mb": GsIntConfig(
        title="单图上限（MB）",
        desc="截图超过该大小直接跳过，防止渲染卡死。",
        data=8,
        options=[2, 4, 8, 16],
    ),
    "send_text_summary": GsBoolConfig(
        title="附图同时发文字摘要",
        desc="开=图片+一段文字；关=只发图片。",
        data=True,
    ),
    "whos_email": GsStrConfig(
        title="whos.tv 账号",
        desc="图片搜片用的 whos.tv 登录邮箱；留空则关闭识图功能。",
        data="",
    ),
    "whos_password": GsStrConfig(
        title="whos.tv 密码",
        desc="与上面的邮箱配套；密码只保存在 data/WhosLink/config.json。",
        data="",
    ),
    "proxy_for_whos": GsBoolConfig(
        title="搜片走代理",
        desc="使用上面的「代理地址」访问 whos.tv；国内网络通常需要开启。",
        data=True,
    ),
    "whos_timeout": GsIntConfig(
        title="搜片超时（秒）",
        desc="上传后等待 whos.tv 出结果的时长。",
        data=90,
        options=[60, 90, 120, 180, 300],
    ),
    "whos_poll_interval": GsIntConfig(
        title="搜片轮询间隔（秒）",
        desc="等待结果时多久问一次 whos.tv，别设太小。",
        data=3,
        options=[2, 3, 5],
    ),
    "whos_result_limit": GsIntConfig(
        title="候选番号数量",
        desc="结果卡和文字摘要最多展示几个候选。",
        data=8,
        options=[5, 8, 10, 15, 20],
    ),
    "whos_download_covers": GsBoolConfig(
        title="结果卡下载封面",
        desc="开=结果卡带视频封面；关=只显示文字行，省流量。",
        data=True,
    ),
    "auto_image_parse": GsBoolConfig(
        title="图片自动搜片",
        desc="开启后，聊天里直接发图会自动识图；默认关，避免误触发。",
        data=False,
    ),
    "cf_bypass": GsBoolConfig(
        title="Cloudflare 验证绕过",
        desc="被 CF 拦时用 DrissionPage 真浏览器拿 clearance 再重试；需要 Chrome/Chromium，Linux 无桌面还要 Xvfb。",
        data=True,
    ),
    "cf_browser_path": GsStrConfig(
        title="CF 浏览器路径",
        desc="Chrome/Chromium 可执行文件路径；留空自动查找（含 Playwright 的 Chromium 缓存）。",
        data="",
    ),
    "cf_timeout": GsIntConfig(
        title="CF 验证超时（秒）",
        desc="等浏览器过 Cloudflare 的最长时间。",
        data=60,
        options=[30, 60, 90, 120],
    ),
}

whatslink_config: Final = StringConfig(PLUGIN_NAME, CONFIG_PATH, CONFIG_DEFAULT)


def conf(key: str):
    """热读单个配置项的值。"""
    try:
        return whatslink_config.get_config(key).data
    except Exception:
        default = CONFIG_DEFAULT.get(key)
        return getattr(default, "data", None)


def get_proxy(use_proxy: bool) -> str:
    if not use_proxy:
        return ""
    return (conf("proxy_url") or "").strip()
