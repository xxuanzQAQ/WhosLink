# WhosLink 上架前全面审计报告

- 审计对象：`/root/gsuid_core/gsuid_core/plugins/WhosLink`（19 个 `.py`，2617 行，约 74 KB + `ICON.png`）
- 审计时间：2026-12-03 21:42–21:55 (Asia/Shanghai)
- 运行环境：Python 3.13.12 / gsuid_core 0.12.x / ruff 0.16.6
- 目标：把插件作为独立仓库上传 GitHub，别人 clone 就能装、能跑、不漏私钥

---

## 0. 结论摘要

**代码质量可以发，但按现状直接 push 会有 5 个阻断项。** 其中 1 个是隐私/凭据风险，4 个是"别人装上就跑不起来"的工程缺口。

| 等级 | 数量 | 说明 |
|---|---|---|
| P0 阻断发布 | 5 | 明文凭据、`.pyc` 入库、无 LICENSE、未声明的硬依赖、测试脚本地化 |
| P1 功能缺陷 | 14 | 2 个已实测复现（卡片溢出、事件循环阻塞），其余为健壮性/资源泄漏 |
| P2 工程质量 | 6 | lint、CI、元数据、死代码、README 完整性 |

已跑通的验证：

- `tests/e2e.py` 离线段 **4/4 通过**（解析 / 搜片命令 / 引用图搜片 / 渲染）
- `ruff check`：**7 个错误**（5 个 import 排序，2 个超长行）
- 危险调用扫描：**无** `eval` / `exec` / `pickle` / `shell=True`；`subprocess` 只用于拉起 Xvfb，参数为 list，无注入面
- 仓库内**未发现**硬编码账号、密码、Cookie、token；`data/` 下的真实凭据未进入插件目录

---

## 1. P0 — 阻断发布（必须先处理）

### P0-1 真实账号密码以明文躺在磁盘上，且 WebUI 不遮罩

- 位置：`data/WhosLink/config.json`（配置落盘，非插件目录）＋ `WhosLink/config.py:91`
- 实测：该文件里 `whos_email` 长 16、`whos_password` 长 8，是**真实 whos.tv 凭据**；`secret` 字段为 `false`
- 关键代码：

```python
# WhosLink/config.py:91
    "whos_password": GsStrConfig(
        title="whos.tv 密码",
        desc="与上面的邮箱配套；密码只保存在 data/WhosLink/config.json。",
        data="",
    ),
```

`GsStrConfig` 本身支持 `secret: bool = False`（`gsuid_core/utils/plugins_config/models.py:23`），核心会把它写进 WebUI 配置项。这里没开，等于**密码在 WebUI 里明文回显**。

- 影响：只要有人截一张 WebUI 配置页的图、或者你把 `data/` 一起打包备份/换机，密码就外泄。GitHub issue 里贴配置截图是插件作者最常见的翻车姿势。
- 处置：
  1. 发布前确认 `git ls-files` 里没有 `data/`、`config.json`；
  2. 打开遮罩：

```diff
     "whos_password": GsStrConfig(
         title="whos.tv 密码",
         desc="与上面的邮箱配套；密码只保存在 data/WhosLink/config.json。",
         data="",
+        secret=True,
     ),
```

  3. 如果你曾经把这个插件目录连同 `data/` 一起 zip 过、或发给别人跑过，**去 whos.tv 改一次密码**再发布。这份明文从 12-03 18:45 起就存在了。

### P0-2 三个 `__pycache__` 目录会跟着进仓库

- 位置：`WhosLink/__pycache__/`、`WhosLink/api/__pycache__/`、`WhosLink/help/__pycache__/`、`WhosLink/render/__pycache__/`、`__pycache__/`
- 仓库里**没有 `.gitignore`**，`git add -A` 会把 `.pyc` 全带上。`.pyc` 里含绝对路径与编译时间，纯粹是脏东西，还会让 Windows/Linux 混装的人踩到 `bad magic number`。
- 处置：见 §5.1 的 `.gitignore`，然后 `git rm -r --cached` 清一遍。

### P0-3 声明了 MIT，但没有 LICENSE 文件

- 位置：`pyproject.toml:11` `license = { text = "MIT" }`，目录里**没有 `LICENSE`**
- 影响：GitHub 会显示"无许可证"，法律上默认 All rights reserved —— 别人**不能**合法 fork、改、二次分发。插件市场收录时也常卡这一条。
- 处置：加 `LICENSE`（内容见 §5.2）。

### P0-4 `httpx2` 是未声明的硬依赖，老核心上直接 ImportError

- 位置：`WhosLink/image_input.py:5` `import httpx2`
- 事实：`httpx2` 是 `pydantic/httpx2`（httpx 的下一代，0.12.x 线核心已整体迁移过去），本机 site-packages 里有，所以 e2e 能过。但 `pyproject.toml:8` 的依赖只有 `httpx, Pillow, beautifulsoup4, DrissionPage`，**没有 `httpx2`**；而仍在用 `httpx` 的老版 GsCore 上，这行 import 会直接抛 `ModuleNotFoundError`，整个插件无法加载。
- 处置（推荐，彻底解耦）：

```diff
--- a/WhosLink/image_input.py
+++ b/WhosLink/image_input.py
@@
-import httpx2
-
 from gsuid_core.logger import logger
@@
-    except (ValueError, OSError, TimeoutError, httpx2.HTTPError) as e:
+    except Exception as e:  # 核心不同版本的 HTTP 异常类不同，别绑死 httpx2
         logger.warning(f"[WhosLink] 图片读取失败: {type(e).__name__}: {e}")
         return None
```

同时在 README 写明最低核心版本（见 P2-1）。

### P0-5 `tests/e2e.py` 只能在这台机器上跑

- 位置：`tests/e2e.py:13-14` 硬编码 `/root/gsuid_core`；`tests/e2e.py:255` 在**模块顶层**直接 `asyncio.run(main())`
- 影响：别人 clone 后路径不存在；`import` 这个文件就会执行测试并报错；将来接 pytest 会收集到你不想跑的东西。
- 处置：

```diff
-import sys
+import os
+import sys
 import base64
 import asyncio
 from io import BytesIO
+from pathlib import Path
 
-sys.path.insert(0, "/root/gsuid_core")
-sys.path.insert(0, "/root/gsuid_core/gsuid_core/plugins")
+
+def _core_root() -> Path:
+    """从当前文件往上找含 gsuid_core/__init__.py 的目录。"""
+    env = os.environ.get("GSUID_CORE_ROOT")
+    if env:
+        return Path(env).expanduser().resolve()
+    for parent in Path(__file__).resolve().parents:
+        if (parent / "gsuid_core" / "__init__.py").is_file():
+            return parent
+    raise RuntimeError("找不到 gsuid_core 根目录，请设置环境变量 GSUID_CORE_ROOT")
+
+
+_ROOT = _core_root()
+sys.path.insert(0, str(_ROOT))
+sys.path.insert(0, str(_ROOT / "gsuid_core" / "plugins"))
@@
-asyncio.run(main())
+if __name__ == "__main__":
+    asyncio.run(main())
```

---

## 2. P1 — 功能与健壮性缺陷

### P1-1【已实测】候选 20 个时结果卡底部溢出，出现黑带

- 位置：`WhosLink/render/search_card.py:35` `MAX_H = 3000`
- 复现：`whos_result_limit` 允许 20（`config.py:113`），20 行 × (`ROW_H` 126 + `ROW_GAP` 14) = 2786，起于 226 → 页脚落到 3046，crop 到 3110，但画布只有 3000
- 实测输出：

```
n=8  card=(1000, 1430)  black edge pixels: 0
n=15 card=(1000, 2410)  black edge pixels: 0
n=20 card=(1000, 3110)  black edge pixels: 220   ← 110px 透明/黑带
```

- 修法（按行数动态算高度，别再写死）：

```diff
 W = 1000
 PAD = 48
-MAX_H = 3000
 ROW_H = 126
 ROW_GAP = 14
+
+
+def _canvas_height(row_count: int) -> int:
+    """头部 226 + 正文 + 分隔 34 + 页脚 64 + 16 余量。"""
+    body = row_count * (ROW_H + ROW_GAP) - ROW_GAP if row_count else 86
+    return 226 + body + 34 + 64 + 16
 
 
 def draw_search_card(query_image: bytes | Image.Image | None, result: ImageSearchResult) -> Image.Image:
-    canvas = vertical_gradient((W, MAX_H), BG_TOP, BG_BOTTOM)
+    canvas = vertical_gradient((W, _canvas_height(len(result.matches))), BG_TOP, BG_BOTTOM)
```

`link_card.py` 的 `MAX_H = 2600` 同理，虽然 9 图 ×3 列只有 3 行没溢出，但一旦改 `cols` 就会重现，建议一并改成动态。

### P1-2【已实测】`draw_link_card` 是 `async` 却不 await 任何东西，同步阻塞事件循环

- 位置：`WhosLink/render/link_card.py:42`（`async def draw_link_card`）＋ `WhosLink/commands.py:136`（`await draw_link_card(report)`）
- 实测（9 张 1280×720 截图、2600px 渐变画布、LANCZOS）：**110–124 ms 全程占住事件循环**。真实截图更大时会到数百毫秒，期间整个 bot 的所有群消息都在排队。
- 对比：`draw_search_card` 是同步函数，命令层用 `await asyncio.to_thread(...)` 调（`commands.py:223`）—— 正确的做法已经有了，`link_card` 漏了。
- 修法：

```diff
--- a/WhosLink/render/link_card.py
+++ b/WhosLink/render/link_card.py
@@
-async def draw_link_card(report: LinkReport) -> Image.Image:
+def draw_link_card(report: LinkReport) -> Image.Image:
```

```diff
--- a/WhosLink/commands.py
+++ b/WhosLink/commands.py
@@
-        card = await draw_link_card(report)
+        card = await asyncio.to_thread(draw_link_card, report)
```

### P1-3 进程内缓存永不清理，单条最多 72 MB

- 位置：`WhosLink/cache.py`；`cache.cleanup()` 和 `cache.stats()` **全项目零调用**
- 事实：`commands.py:133` 把整个 `LinkReport` 塞进缓存，而 `LinkReport.images` 是截图原始 bytes，`whatslink.py:49-52` 最多取 9 张、每张上限 8 MB（`max_image_mb`）→ 单条缓存上限 72 MB，默认 TTL 6 小时（`config.py:72`）。过期条目不删，只有 `get()` 命中同一 key 时才顺手清。
- 影响：一天里被人验 50 个不同磁力的群，进程内存就会挂着几个 GB。
- 修法（双管：只缓存元信息 + 加容量上限）：

```diff
--- a/WhosLink/commands.py
+++ b/WhosLink/commands.py
@@
-    if not cached:
-        cache.put(cache_key, report, int(conf("cache_ttl_link") or 0))
+    if not cached:
+        # 只缓存元信息：截图 bytes 是内存大头，命中缓存时按需重下
+        cache.put(cache_key, replace(report, images=[]), int(conf("cache_ttl_link") or 0))
```

```diff
--- a/WhosLink/cache.py
+++ b/WhosLink/cache.py
@@
 _store: dict[str, tuple[float, Any]] = {}
 _lock = Lock()
 _cooldown: dict[str, float] = {}
+_MAX_ENTRIES = 128
 
 
 def put(key: str, value: Any, ttl: int) -> None:
     if ttl <= 0:
         return
     with _lock:
-        _store[key] = (time.time() + ttl, value)
+        now = time.time()
+        for dead in [k for k, (exp, _) in _store.items() if exp < now]:
+            _store.pop(dead, None)
+        while len(_store) >= _MAX_ENTRIES:
+            _store.pop(next(iter(_store)), None)
+        _cooldown_sweep(now)
+        _store[key] = (now + ttl, value)
+
+
+def _cooldown_sweep(now: float) -> None:
+    """冷却表也要清，否则每个用户一条永久驻留。"""
+    for key in [k for k, exp in _cooldown.items() if exp < now]:
+        _cooldown.pop(key, None)
```

注意：缓存里不再存图后，`LinkReport.verdict()`（`models.py:57`）依赖 `self.images` 判断"真车/合集车"，命中缓存会误判成"疑似"。所以要一起改：

```diff
--- a/WhosLink/models.py
+++ b/WhosLink/models.py
@@
-            if self.file_type == "video" and self.images:
+            if self.file_type == "video" and (self.images or self.screenshots):
@@
-        if self.type == "FOLDER":
-            if self.images:
+        if self.type == "FOLDER":
+            if self.images or self.screenshots:
```

### P1-4 `LinkReport.from_json` 遇到脏数据直接抛未捕获异常

- 位置：`WhosLink/models.py:33-47`
- 三个雷：
  - `int(float(data.get("size") or 0))` —— 上游给 `"N/A"` / `"1,234"` 时 `ValueError`
  - `int(item.get("time") or 0)` —— `time` 给 `"00:12"` 时 `ValueError`
  - `item.get("screenshot")` —— `screenshots` 里混入非 dict 时 `AttributeError`
- 影响：外部接口抖一下，用户看到的是"验车失败：..."，日志里是裸 traceback。
- 修法：

```diff
+def _to_int(value: object) -> int:
+    try:
+        return int(float(str(value).replace(",", "")))
+    except (TypeError, ValueError):
+        return 0
+
+
 @dataclass
 class LinkReport:
@@
     @classmethod
     def from_json(cls, url: str, data: dict[str, Any]) -> "LinkReport":
-        shots = [
-            Screenshot(time=int(item.get("time") or 0), url=str(item.get("screenshot") or ""))
-            for item in (data.get("screenshots") or [])
-            if item.get("screenshot")
-        ]
+        shots: list[Screenshot] = []
+        for item in data.get("screenshots") or []:
+            if not isinstance(item, dict) or not item.get("screenshot"):
+                continue
+            shots.append(Screenshot(time=_to_int(item.get("time")), url=str(item["screenshot"])))
         return cls(
@@
-            size=int(float(data.get("size") or 0)),
-            count=int(float(data.get("count") or 0)),
+            size=_to_int(data.get("size")),
+            count=_to_int(data.get("count")),
```

### P1-5 PIL 解压炸弹异常漏接

- 位置：`whostv.py:273`、`whostv.py:297`、`render/link_card.py:38`、`render/search_card.py:48`
- 事实：`Image.DecompressionBombError` 的 MRO 是 `(DecompressionBombError, Exception, BaseException)` —— **不是** `OSError`/`ValueError`，现有 `except (OSError, ValueError)` 接不住。一张 3 万×3 万的白图（几百 KB）就能让命令层抛未捕获异常（`_do_search` 只 catch 了 `Whos*` 与 `httpx.HTTPError/OSError`）。
- 修法：把这几处收宽，并显式压上限：

```diff
-    except (OSError, ValueError):
+    except Exception:  # 含 PIL.DecompressionBombError
         return image_bytes
```

```python
# 建议放在 WhosLink/__init__.py 顶部
from PIL import Image as _Image
_Image.MAX_IMAGE_PIXELS = 40_000_000  # 40MP 以上直接判炸弹
```

### P1-6 CF 兜底只看 403

- 位置：`whostv.py:144` `if resp.status_code != 403: return`
- 事实：Cloudflare 的人机验证也会以 429 / 503 返回（`cf-chl`、`__cf_chl` 页面）。现在这两种情况会被当成普通业务错误，浏览器兜底不触发，用户只看到"搜片失败：HTTP 503"。
- 修法：

```diff
 def _check_cloudflare(resp: httpx.Response) -> None:
-    if resp.status_code != 403:
+    if resp.status_code not in (403, 429, 503):
         return
```

### P1-7 积分检查静默放行

- 位置：`whostv.py:412-413`
- 现象：`code != 200000` 时直接 `return`，等于"查不到积分就当作能搜"。积分耗尽时用户拿到的是上传后的一个含义不明的失败，而不是 `WhosQuotaError` 的"当前 X 分，需要 Y 分"。
- 修法：`code` 属于鉴权类（401/419/400002）时抛 `WhosAuthError`，其余至少 `logger.debug` 记一条，别静默。

### P1-8 `--no-sandbox` + 有头浏览器常驻

- 位置：`api/cf_solver.py:174` `options.set_argument("--no-sandbox")`、`:177` `options.headless(False)`
- 事实：DrissionPage 会在 `127.0.0.1:<随机端口>` 开 CDP。`--no-sandbox` 关掉了浏览器渲染进程的沙箱，而浏览器要渲染的是**外网站点**。同机其他用户若能连到那个 CDP 端口，就拿到了一个无沙箱浏览器。当前只在 Linux 上跑 Xvfb 时才会走到这条路，但发布后别人会照抄。
- 处置：
  - 只在确实以 root 跑 Linux 时加 `--no-sandbox`：`if platform.system() == "Linux" and os.geteuid() == 0`
  - 显式 `options.set_argument("--remote-debugging-address=127.0.0.1")`
  - user-data-dir 没清：建议 `options.set_user_data_path(tempfile.mkdtemp())`，并在 finally 里 `shutil.rmtree(..., ignore_errors=True)`
  - `_start_xvfb` 里全局改 `os.environ["DISPLAY"]` 只在本进程有效，可接受；`for...else` 冲突 20 次后已抛错，逻辑是对的

### P1-9 没有全局限流，只有 per-user 冷却

- 位置：`commands.py:70-76`、`config.py:64`
- 事实：`cooldown_seconds` 的 key 是 `<scope>:<user_id>:<g|d>`（`commands.py:49`、`cache.py:51`）。群里 10 个人轮流发磁力，就是 10 倍速率打 `whatslink.info`；`auto_link_parse` 默认 True，任何人发个磁力链接都会自动触发外部请求。whos.tv 有积分和风控，这种用法最先炸的是你的账号。
- 处置：加一个 per-group 令牌桶（每 N 秒最多 M 次），超限回一句"这个群刷太快了喵～"。

### P1-10 `help.json` 是死文件

- 位置：`WhosLink/help/help.json`
- 事实：`help/__init__.py` 只用了 `HELP_TEXT` 常量 + `register_help(...)` 注册图标，**没有任何代码读 `help.json`**；核心也没有按约定自动扫描 `help/help.json`（全仓 grep 只命中别的插件自己的加载器）。
- 处置：接上（用 `help.json` 生成帮助图）或删掉。留着会让后续维护者以为改了它就会生效。

### P1-11 未注册 `on_core_shutdown`，连接池随热重载泄漏

- 位置：`WhosLink/__init__.py`（整个文件 13 行，没有关闭钩子）；`api/client.py:40` 的 `close_all()` 零调用；`whostv.client` 的 `httpx.AsyncClient` 同样没人关
- 事实：核心提供 `from gsuid_core.server import on_core_shutdown`（`gsuid_core/handler.py:258`、`plugins/EndUID/EndUID/__init__.py:6` 在用），本插件没接。
- 修法：

```python
try:  # 老核心没有这个钩子
    from gsuid_core.server import on_core_shutdown

    @on_core_shutdown
    async def _close_http_clients() -> None:
        from .api import whostv
        from .api.client import close_all

        await whostv.client.close()
        await close_all()
except ImportError:
    pass
```

### P1-12 结果页 URL 未做 host 白名单（SSRF 面）

- 位置：`whostv.py:584-590` `_fetch_result_page(url)`；url 来自 whos.tv 返回的 `data.url`（`whostv.py:530-535`、`569-571`）
- 事实：`follow_redirects=False` 挡不住直连；如果服务端返回 `http://127.0.0.1:8080/...`，插件会带着会话去 GET 内网地址（cookie 域限定 `.whos.tv`，不会外发，但请求本身会发）。
- 修法：

```diff
     async def _fetch_result_page(self, url: str) -> str:
+        if not url.startswith(BASE_URL):
+            raise WhosSearchError("whos.tv 返回了非本站结果地址，已拒绝访问")
         client = await self._client_or_create()
```

### P1-13 客户端重建与在途请求有竞态

- 位置：`whostv.py:333-354` `_client_or_create`
- 现象：改了代理/超时导致 `proxy` 变化时，会 `await self._client.aclose()` 关掉旧 client，而此时别的协程可能正在用它发请求（同一个 `_client` 被并发使用）。结果是随机的 `RuntimeError: Cannot send a request, as the client has been closed`，用户看到"搜片失败"。
- 处置：旧 client 延迟关闭（别 await，交给 `asyncio.create_task(old.aclose())`），或者把 `proxy` 变更做成"只影响下次冷启动"。

### P1-14 封面/截图下载没有全局闸门

- 位置：`whostv.py:596-614`（`Semaphore(4)`，单张上限 `max_image_mb`）、`whatslink.py:56-71`（`Semaphore(6)`）
- 现象：单个请求最多 4×8 MB = 32 MB，`Semaphore` 是**每次调用新建**的，多个群同时搜片就是 N 倍并发。仓库界面上看不出来，线上就是出网被打满。
- 处置：把信号量提到模块级共享（`_COVER_SEM = asyncio.Semaphore(4)`），并加一个进程级的"同时在跑的搜片数"上限。

---

## 3. P2 — 工程质量与发布配套

### P2-1 元数据不全

`pyproject.toml` 现状：无 `[project.urls]`、无 `keywords`、无 `classifiers`、`DrissionPage` 是硬依赖（不用 CF 兜底的人被迫装）、没声明最低核心版本。

```toml
[project]
name = "whoslink"
version = "0.1.0"
description = "GsCore 插件：whatslink.info 验车 + whos.tv 图片搜片"
readme = "README.md"
license = { text = "MIT" }
license-files = ["LICENSE"]
requires-python = ">=3.11"
authors = [{ name = "XiaoAn" }]
keywords = ["gsuid-core", "gscore", "plugin", "qqbot", "magnet", "whatslink"]
classifiers = [
  "Programming Language :: Python :: 3.11",
  "Programming Language :: Python :: 3.12",
  "Programming Language :: Python :: 3.13",
  "License :: OSI Approved :: MIT License",
  "Operating System :: OS Independent",
]
dependencies = [
  "httpx>=0.23.0",
  "Pillow>=10.0.0",
  "beautifulsoup4>=4.12.0",
]

[project.optional-dependencies]
# 只有启用 cf_bypass 时才需要
cf = ["DrissionPage>=4.1.0"]

[project.urls]
Homepage = "https://github.com/USER/WhosLink"
Issues = "https://github.com/USER/WhosLink/issues"

[tool.pdm]
distribution = false

[tool.ruff]
line-length = 120
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "I", "W", "UP", "B"]
```

README 里补一句：**需要 gsuid_core ≥ 0.12（`image_tools` 已迁移到 `httpx2` 的版本线）；老版本请把 `image_input.py` 的 `httpx2` 换成 `httpx`。**

### P2-2 lint 7 条 / 缺 CI

```
WhosLink/__init__.py:12:1            I001
WhosLink/api/whatslink.py:3:1        I001
WhosLink/cache.py:3:1                I001
WhosLink/render/link_card.py:3:1     I001
WhosLink/render/theme.py:3:1         I001
WhosLink/render/theme.py:149:121     E501 (128 > 120)
WhosLink/render/theme.py:151:121     E501 (128 > 120)
```

`ruff check --fix` 能自动清 5 条，剩下两条把 `get_bytes(...)` 参数拆行即可。再加个 `pre-commit` 与 CI（见 §5.3 / §5.4）。

### P2-3 死代码

零引用的东西（`grep` 核实过，`get_text` 的 4 次命中是 bs4 的 `Tag.get_text`）：

| 位置 | 符号 |
|---|---|
| `api/client.py:74` / `:120` | `get_text()` / `post_json()` |
| `render/theme.py:64` / `:139` / `:176` / `:144` | `bottom_shade` / `shadow_panel` / `soft_glow` / `load_image` |
| `utils.py:49` / `:67` | `strip_noise` / `chunk` |
| `cache.py:33` / `:42` | `cleanup` / `stats`（见 P1-3，本该被调用） |

删掉能让 2617 行瘦到 ~2350 行，评审者第一眼也更舒服。

### P2-4 测试结构

- 全部塞在 `tests/e2e.py` 一个文件、无 pytest 结构、无 `conftest.py`
- `check_search_command` 与 `check_quoted_image_search` 共用同一个 `user_id=10001`，靠 monkeypatch `C._cooldown_hit` 才不撞冷却（12-03 18:47 那次跑挂就是被冷却打中：`AssertionError: 资源ID: 慢一点喵～还要等 10 秒`）—— 顺序敏感
- `--live` 会真的打 `whatslink.info`，CI 里必须默认不跑

建议拆分：`tests/test_parser.py`（只测 `parse_result_html` / `decode_cover_src` / `utils`，**不 import gsuid_core**，CI 可跑）＋ `tests/test_render.py`（测卡片尺寸，含 P1-1 的 20 行回归用例）＋ `tests/e2e_live.py`（要环境的，本地手动跑）。

补一条回归用例，防止 P1-1 复发：

```python
def test_search_card_20_rows_not_truncated():
    result = ImageSearchResult(matches=[SearchMatch(code=f"abc-{i:03d}") for i in range(20)])
    card = draw_search_card(None, result)
    assert card.size[1] >= 226 + 20 * 140 + 34 + 64
```

### P2-5 README 缺的东西

安装方式（放进 `gsuid_core/plugins/` 后重启 / WebUI 插件市场）、核心版本要求、完整配置表（现在只挑了重点写）、`data/WhosLink/config.json` 是**明文**存储、免责声明、第三方站点条款、配置截图（记得别拍到密码，见 P0-1）。

### P2-6 无 CHANGELOG / 无 `.editorconfig`

小仓库可不写，但 `version` 已经 0.1.0，配一个 `CHANGELOG.md` 三行也行。

---

## 4. 发布风险面（事实陈述）

以下不是劝阻，是"发上去之后会发生什么"的预判，你自己权衡：

1. **仓库托管风险**：README 直接写明"以图搜番号""无码/破解""搜片"，并且 `cf_bypass` 一节明确描述"绕过 Cloudflare 人机验证"。GitHub 对成人内容不禁止，但**明确教程化绕过第三方站点的反爬/人机验证**属于可能被投诉的范围；番号/封面截图还可能触发 DMCA。降低概率的做法：
   - README 与仓库里**不放任何真实封面/截图**（现在没有，保持住）
   - 把 CF 那节写成"通用浏览器兜底：部分站点需要真浏览器拿 cookie"，不点站点名做教程
   - `cf_bypass` 默认值改成 `False`（现在 `config.py:132` 是 `True`），让用户自己开
   - 加一句"仅供个人学习，请遵守目标站点条款"
2. **凭据/隐私**：`whos_password` 明文落盘是 gsuid_core 的配置机制决定的，README 里已经写了"只保存在 data/WhosLink/config.json"，补一句"该文件为明文，请勿提交或分享"。用户截图会上传第三方站点，README 已有提示，可以再加一次确认。
3. **作者信息**：`pyproject.toml:6` 是 `{ name = "XiaoAn", email = "" }`，发布前想清楚要不要挂这个 ID；`USER` 占位记得替换。

---

## 5. 上传前 checklist

### 5.1 `.gitignore`（新建）

```gitignore
# Python
__pycache__/
*.py[cod]
*$py.class
build/
dist/
*.egg-info/
.venv/
venv/

# 运行时产物 / 本机残留（绝不能进仓库）
data/
config.json
*.log
.dsh-remote-*.json
*.zip

# 编辑器 / 工具
.ruff_cache/
.pytest_cache/
.mypy_cache/
.idea/
.vscode/
.DS_Store
Thumbs.db
```

### 5.2 `LICENSE`（新建，MIT）

```
MIT License

Copyright (c) 2026 XiaoAn

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 5.3 `.github/workflows/ci.yml`（新建）

```yaml
name: ci

on:
  push:
  pull_request:

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install ruff
      - run: ruff check .
      - run: ruff format --check .
```

### 5.4 `.pre-commit-config.yaml`（可选）

```yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.16.6
    hooks:
      - id: ruff
        args: [--fix]
      - id: ruff-format
```

### 5.5 建仓与首次推送

```bash
cd /root/gsuid_core/gsuid_core/plugins/WhosLink

# 0) 先清干净
find . -name __pycache__ -type d -prune -exec rm -rf {} +
printf '%s\n' '__pycache__/' '*.pyc' 'data/' '*.log' > .gitignore

# 1) 独立仓库（注意：父目录 /root/gsuid_core 是另一个 git 仓库，
#    但 gsuid_core/plugins/* 已在父仓库 .gitignore:676 里忽略，不会打架）
git init -b main
git add -A
git status --short          # 肉眼过一遍，不该出现 data/ *.pyc
git commit -m "feat: WhosLink 0.1.0 — whos.tv 识图 + whatslink 验车"

# 2) 危险物扫描（把 a2678845 换成你自己的密码再扫）
git ls-files | grep -E '__pycache__|\.pyc$|config\.json|\.dsh-|\.log$' && echo "!! 有脏文件" || echo "OK 干净"
grep -rIn "你的密码" --exclude-dir=.git . && echo "!! 凭据泄漏" || echo "OK 无凭据"

# 3) 推
git remote add origin git@github.com:USER/WhosLink.git
git push -u origin main
```

### 5.6 发布前最后三件事

- [ ] `config.py` 的 `whos_password` 加上 `secret=True`
- [ ] README / 截图里没有任何真实邮箱、密码、番号、封面
- [ ] 如果这份目录曾被 zip / 发给别人跑过 → 去 whos.tv 改密码

---

## 6. 附录：本次审计的实测数据

| 项目 | 结果 |
|---|---|
| 代码规模 | 19 个 `.py` / 2617 行 / 最大单文件 `api/whostv.py` 642 行 |
| 离线 e2e | 4/4 通过（解析、搜片命令、引用图搜片、渲染 1000×590） |
| ruff | 7 errors（I001×5、E501×2），`--fix` 可清 5 条 |
| 卡片溢出 | 20 候选 → 3110px，超出 3000px 画布 110px（220 个黑边像素） |
| 渲染阻塞 | `draw_link_card` 9 图 1000×1173：**110–124 ms** 同步占住事件循环 |
| 缓存上限 | 单条 ≤ 9 × 8 MB = 72 MB，默认 TTL 21600 s，无自动回收 |
| 危险调用 | 无 `eval`/`exec`/`pickle`/`shell=True`；`subprocess.Popen` 仅 Xvfb（list 参数） |
| 外部出口 | `whos.tv`、`whatslink.info`、用户自填代理；无遥测、无后台上报 |
| 凭据扫描 | 插件目录内 0 命中；`data/WhosLink/config.json` 有真实凭据（未在仓库内） |

### 代码里值得夸的部分（别改坏了）

- 外部输入全部过 `_as_dict` / `_as_str` / `_as_int` / `_as_bool` 收窄（`whostv.py:104-140`），没有裸 `data["x"]` 式解析
- 异常分层清楚：`WhosConfigError` / `WhosAuthError` / `WhosCloudflareError` / `WhosQuotaError`（带余额与所需积分）/ `WhosSearchError`，命令层逐类给不同文案
- `decode_cover_src`（`whostv.py:155`）的十六进制 XOR 解码有长度与异常边界检查，URL 还做了 `http(s)://` 白名单
- `wrap_text` 按像素宽度断行（`theme.py:76`），中英混排不会溢出卡片
- `nsfw_mode` 三档（private/all/text）默认私聊才出图，群里只发文字 —— 这个默认值选得对，别动
