# WhosLink

gsuid_core 插件：**whatslink.info 验车 + whos.tv 图片搜片**。

## 命令

| 命令 | 作用 |
|---|---|
| `验车 <链接>` / `验片 <链接>` | 磁力 / ed2k / 视频直链 → 验车卡（类型·大小·条目·截图墙·判定） |
| `搜片 <图片>` / `以图搜片 <图片>` | 截图 → whos.tv 候选番号（标题·匹配度，不输出网址）；也支持引用图片发命令 |
| 直接发磁力/ed2k/直链 | 自动验车（配置 `auto_link_parse` 控制） |
| `whos帮助` / `验车帮助` / `搜片帮助` | 命令表 |

## 判定规则

| 条件 | 文案 |
|---|---|
| `FILE` + `video` + 有截图 | ✅ 真车 · 有画面，是视频文件 |
| `FOLDER` + 有截图 | ✅ 合集车 · 内含 N 个文件 |
| 有元信息但 0 截图（ed2k 必现） | ⚠️ 只验到「身份」，画面靠你自己看 |
| `UNKNOWN` | ❌ 空车 |

## 图片搜片

`搜片 <图片>` 会走 whos.tv 的识图接口：

1. `POST /api/login` 登录（账号是 whos.tv 的邮箱/密码，不是 QQ 账号）。
2. `GET /api/user/points/can-search?action=search_screenshot` 查积分。
3. `POST /api/upload-image-v2` 上传截图，拿到 `search_xxx.jpg`。
4. `POST /upload-search-v2` 建搜索任务；返回 `id` 时轮询 `GET /search-info/<id>`。
5. 从结果页 / 结果片段里抽 `/videos/<番号>`，还原封面（`data-cover-src` 十六进制异或），渲染结果卡。

> 图片会上传到 whos.tv，别发包含个人信息的截图。

> **Cloudflare**：`/api/*` 通常能直连，但 `/upload-search-v2`、`/search-info` 在部分出口 IP 上会被 CF 拦。
> 插件内置 **DrissionPage 真浏览器兜底**（思路来自 [CloudflareBypassForScraping](https://github.com/sarperavci/CloudflareBypassForScraping)，底层是 [DrissionPage](https://github.com/g1879/DrissionPage)）：
> 被拦时自动起有头浏览器过验证、拿 `cf_clearance`，再交给 httpx 重试。
> 需要 Chrome/Chromium；Linux 无桌面时还会自动起 Xvfb（`sudo apt install -y xvfb`）。
> 浏览器路径留空会自动查找，找不到就在 `cf_browser_path` 里填。
> 积分不足时会直接返回当前积分和所需积分。

## 通道说明（实测）

| 通道 | 地址 | 鉴权 | 备注 |
|---|---|---|---|
| 验车 | `GET https://whatslink.info/api/v1/link?url=` | 无 | 返回 `{type,file_type,name,size,count,screenshots[]}` |
| 截图 | `https://whatslink.info/image/<md5>` | 无 | 直下 `image/jpeg` |

支持矩阵（实测）：

| 输入 | 结果 |
|---|---|
| `magnet:?xt=urn:btih:...` | `FOLDER` + 5 张截图 ✅ |
| `ed2k://|file|xxx.mp4|size|hash|/` | `FILE` + 元信息 ✅（无截图） |
| `https://.../xxx.mp4` 直链 | `FILE` + `video` + 截图 ✅ |
| `thunder://` / 网盘分享页 / 普通网页 | `UNKNOWN` ❌（插件层直接拦） |

## 配置要点

验车：

- `proxy_for_whatslink`：默认关，直连即可；连不上再开。
- `nsfw_mode`：`private`（默认，群里只发文字）/ `all` / `text`。
- `screenshot_count`：截图最多取几张。
- `cache_ttl_link`：同一链接的结果缓存（默认 6 小时）。

搜片：

- `whos_email` / `whos_password`：whos.tv 登录邮箱和密码；留空则关掉识图。
- `proxy_for_whos`：默认开，使用 `proxy_url` 访问 whos.tv；国内网络通常需要。
- `whos_timeout` / `whos_poll_interval`：等结果的总时长 / 轮询间隔。
- `whos_result_limit`：结果卡和文字摘要最多展示几个候选。
- `whos_download_covers`：结果卡是否下载视频封面。
- `auto_image_parse`：默认关；开启后聊天里直接发图会自动搜片。
- `cf_bypass`：默认开；搜片页被 CF 拦时用 DrissionPage 真浏览器拿 clearance 后重试。
- `cf_browser_path`：Chrome/Chromium 路径；留空自动查找（含 Playwright 缓存）。
- `cf_timeout`：等浏览器过 CF 的超时时间。

## 目录

```
WhosLink/
├── __init__.py
├── pyproject.toml
├── ICON.png
├── README.md
├── tests/e2e.py
└── WhosLink/
    ├── __init__.py
    ├── config.py
    ├── commands.py
    ├── models.py
    ├── utils.py
    ├── cache.py
    ├── api/
    │   ├── client.py
    │   ├── whatslink.py
    │   ├── whostv.py
    │   └── cf_solver.py
    ├── render/
    │   ├── theme.py
    │   ├── link_card.py
    │   └── search_card.py
    └── help/
        ├── __init__.py
        └── help.json
```

## 自测

```bash
cd /root/gsuid_core
.venv/bin/python3 gsuid_core/plugins/WhosLink/tests/e2e.py
```
