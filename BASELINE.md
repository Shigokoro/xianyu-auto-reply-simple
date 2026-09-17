# L4 项目基线（S0 冻结）

**冻结时间**：2026-09-15 00:40 CST
**冻结提交**：`1a3c2d0`  **tag**：`pre-L4`
**来源**：`xianyu-auto-reply-audit/deployed`（已逐文件 MD5 校验 == 线上部署 `Z:\_NAS\_config\xianyu-auto-reply-fix`）
**仓库**：`G:\AI\dsh_projectWorkArea\xianyu-l4`（117 个跟踪文件，工作区干净）　—— 注：该路径已于 2026-09-16 改名为 `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple`（历史路径保留原样）

> ⚠️ 本仓库是**唯一**工作目标。P7 之前**绝不**改动线上 bind-mount。

---

## 一、基线规模（\n 计数，排除 static/lib）

| 类型 | 文件 | 行数 |
|---|---|---|
| **.py** | 53 | **85,212** ← 计划里的「现状」 |
| .js | 5 | 25,679（`static/js/app.js` 24,262） |
| .html | 4 | 8,019（`static/index.html` 5,917） |
| .css | 12 | 8,842 |
| 代码合计 | 74 | 127,752 |

**S1 目标**：.py 85,212 → **40,000 ~ 45,000**

## 二、关键文件基线

| 文件 | 行数 | 计划归类 |
|---|---|---|
| `XianyuAutoAsync.py` | 19,000 | B 重写 → `conn/` + `domain/` + `main.py`（目标 ~7,000） |
| `reply_server.py` | 16,351 | B 重写 → `api/`（目标 ~4,500，路由 128 → ~40） |
| `utils/xianyu_slider_stealth.py` | 13,889 | **A 原样保留**（滑块内核） |
| `db_manager.py` | 11,462 | B 重写 → `store/`（目标 ~4,500） |
| `order_status_handler.py` | 1,759 | B 重写 → `domain/orders.py`（目标 ~1,200） |
| `auto_updater.py` | 1,056 | **C 移除**（独立化必需） |
| `utils/item_publisher.py` | 944 | **C 移除**（D2，边界=仅发布本体） |
| `utils/slider_patch.py` | 2,151 | **C 移除**（死代码） |

## 三、A 组：原样保留（改一行都要有理由）

`utils/xianyu_slider_stealth.py` 13,889 · `utils/refresh_util.py` 2,162 · `utils/slider_orchestrator.py` 465 ·
`utils/xianyu_utils.py` 385 · `utils/time_utils.py` 118 · `ai_reply_engine.py` 628 ·
`message_filter_service.py` 248 · `blacklist_service.py` 193 · `utils/rate_service.py` + `auto_rate_task.py` 634 ·
`utils/red_flower_service.py` + `auto_red_flower_task.py` 405 · `utils/notification_dispatcher.py` 599 → **小计 19,726**

## 四、D1~D6 决策（已拍板，不再讨论）

| # | 议题 | 决定 |
|---|---|---|
| D1 | 精简深度 | L4：保留滑块内核 + 重写编排层 |
| D2 | 商品发布 | 去除（边界：**仅** `utils/item_publisher.py` 944 行） |
| D3 | 求小红花 | 保留 |
| D4 | 账号体系 | 多个闲鱼账户保留；多个 Web 登录账号移除 |
| D5 | AI回复/黑白名单/消息过滤 | 保留代码，**不启用** |
| D6 | 远程滑块/扫码登录/图片工具/免拼发货 | **全部保留**（PLAN-L4 §7 的三问已由 D6 回答：全部保留） |

## 五、本仓库的 .gitignore 补充

上游 `.gitignore` 已覆盖 `data/ logs/ browser_data/ backups/ update_backup/ trajectory_history/ __pycache__/ static/uploads/`；
本地补充了 `nginx/ *.log realtime*.log qr_screenshots/`。
`tests/` 与两个 `debug_manual_*.py` 上游默认忽略，S0 已用 `git add -f` 强制纳入跟踪，保证可一键还原。

## 六、冻结门（已达成）

```bash
cd G:\AI\dsh_projectWorkArea\xianyu-l4
# 注：该路径已于 2026-09-16 改名为 G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple（历史命令保留原样）
git checkout pre-L4     # 一键回到本基线
```

## 七、工作约定（硬约束）

1. **只在本仓库改**；P7 之前不碰 `Z:\_NAS\_config\xianyu-auto-reply-fix`
2. 每个阶段一个提交，阶段可独立回退
3. 改 Python → `py_compile` 全绿才算过
4. 改前端 → 起**新容器**（独立端口、独立数据、**不连闲鱼账号**）用截图 + 识图逐功能验证
5. DB schema 向后兼容：**不删列、不改类型**；删表先备份且确认无代码引用
6. 不为同一账号额外建 WS（单连接原则）
