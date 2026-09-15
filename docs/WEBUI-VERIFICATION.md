# WebUI 实测验证记录（S1 进行中）

> 用户要求「webUI 需要逐一测试功能 * 结合你的识图能力」。
> 本文档记录**真实浏览器 + 截图识图**下发现的问题，与纯后端测试互补。

## 环境

- 测试容器 `xianyu-l4-test`（端口 8095），代码来自本仓库（bind-mount 到 `Z:\_NAS\_config\xianyu-l4`）
- 浏览器：headless Edge + CDP（`_webtest/l4cdp.js`，自写最小驱动，每条命令显式 exit）
- 登录：`使用默认账号` 按钮（admin / admin123），测试库已关闭登录验证码

## 第 1 轮（2026-09-15）

### 已修复

| 发现 | 来源 | 处理 |
|---|---|---|
| 右上角显示「版本: **v2.0.7**」 | `static/version.txt` 仍是上游版本号 | 改为 `v1.0.0` |
| 仪表盘「**v2.0.0 大版本升级提醒**」卡片，含上游升级教程 | `announcement.json` 里是上游公告 | 清空（改为本地维护，当前 0 条） |
| 「如有问题请 issue 反馈」 | 同上，指向上游仓库 | 一并移除 |
| 「这是第一条公告」/「历史公告测试」 | 同上，模板占位与测试数据 | 一并移除 |
| 更新日志通篇 `by @qum22` + `PR #109/#110/#111` | `static/update_log.txt`（314 行上游变更史） | 重写为本项目自己的 12 条变更记录 |
| 仪表盘账号列表出现 `TEST-F1-COOKIE` / `TEST-F6-COOKIE` | 我写的落库测试调 `save_cookie` 没清理 | 已从测试库删除；后续测试需自清理 |

### 验证（截图 + DOM 断言双证）

```
修复前: versionNumber = "v2.0.7"   dashboardAnnouncementSlot = "v2.0.0 大版本升级提醒…"
修复后: versionNumber = "v1.0.0"   dashboardAnnouncementSlot = ""（卡片不渲染）
```

> 注意：`reply_server` 对公告有 **300 秒进程内缓存**（`ANNOUNCEMENT_CACHE_TTL_SECONDS`），
> 改完公告文件后必须等缓存过期或重启进程，否则界面看不到变化。

### 渲染正常、无需处理

- 登录页：渐变背景、闲鱼 logo、三个登录 tab、默认账号提示块 —— 布局完好无破图
- 仪表盘：统计卡（全部账号 / 已启用 / 关键词 / 商品）、账号卡、订单数据看板、销售额趋势图
- 左侧菜单 21 项全部渲染

## 待处理（下一轮）

| 项 | 说明 |
|---|---|
| **D4 多用户登录入口** | 登录页有「邮箱/密码」「邮箱/验证码」两个 tab 与「还没有账号？立即注册」；对应后端路由仍在。删除需**前后端同步** |
| **热更新 UI 残留** | `app.js` 约 21111 行起仍有 `HOT_UPDATE_STORAGE_KEYS` / `remoteVersionInfo` / `getHotUpdateTargetVersion` 等；`/api/update/*` 还有 3 条活路由被前端调用。机制上已改为本地，代码尚未清干净 |
| **其余页面** | 账号管理 / 订单管理 / 自动发货 / 卡券管理 / 系统设置 等尚未逐页验证 |
## 第 2 轮（2026-09-15 续）

### 全页面巡检

脚本 `_webtest/l4sweep.js`：对左侧菜单全部 20 个 section 依次 `showSection` → 截图 →
收集 `Runtime.consoleAPICalled`(error/warning) 与 `Runtime.exceptionThrown`。

**结果：20/20 渲染成功，console 错误 = 0。**

| section | 内容高度 | 备注 |
|---|---|---|
| dashboard | 1848 | |
| accounts | 2537 | |
| item-publish | 1382 | |
| items | 714 | |
| orders | 834 | |
| auto-reply | 409 | 偏小，待细看 |
| message-filters | 1244 | |
| items-reply | 579 | |
| cards | 557 | |
| auto-delivery | 557 | |
| notification-channels | 1256 | |
| message-notifications | 1206 | |
| online-im | 1000 | |
| blacklist | 1027 | |
| system-settings | 3770 | |
| user-management | 713 | |
| logs | 1472 | |
| risk-control-logs | 793 | |
| data-management | 779 | |
| ~~about~~ | ~~175~~ → **573** | **已修复**（见下） |

### 已修复：关于页是空壳

`about-section` 的内容区高度 0，DOM 里 `<div class="content-body">` 完全空白。

**根因**：pre-L4 的 `about-section` 内容区里**只有那张作者打赏卡**
（`about-donate-card` + 两个 base64 收款码图片）。移除收款码后整个 `content-body` 就空了 ——
菜单里留了一个点进去什么都没有的死项。

**修复**：填入项目简介 / 运行信息 / 使用说明三张卡片（不含任何作者信息）。

**验证**：`offsetHeight` 0 → 573，识图确认三张卡片渲染正常。

### 下一轮待看

- `auto-reply` 只有 409px，需确认是内容精简还是缺失
- `cards` 与 `auto-delivery` 都是 557px，需确认是否正常
### 小页面复核结论（同日）

对各偏小 section 取 `innerText` 核对，**内容均正确**，高度小是因为它们都是
「先选账号再看内容」的筛选式布局，未选账号时只有筛选卡：

| section | 内容 | 结论 |
|---|---|---|
| auto-reply | 自动回复 / 设置账号的关键词自动回复 / 选择账号 + 刷新列表 | ✅ 设计如此 |
| auto-delivery | 自动发货 / 根据商品关键字自动匹配卡券进行发货 / 发货规则 | ✅ 正常 |
| cards | 卡券管理 / 管理虚拟商品的卡券数据，支持API、固定文字和批量数据 / 卡券列表 | ✅ 正常 |
| items | 商品管理 / 管理各账号的商品信息 / 筛选账号 | ✅ 正常 |
| orders | 订单管理 / 查看和管理所有订单信息 / 筛选账号 + 所有账号 | ✅ 正常 |
| user-management | 用户管理 / 管理系统中的所有用户账号 / 总用户… | ✅ 正常 |

**20/20 页面验证完毕，除「关于」页外未发现渲染缺陷。**
## 第 3 轮（2026-09-15 续）

### 在线更新通道已彻底移除

可达性论证后只删了不可达的两条：

| 路由 | 触发链 | 可达性 | 处置 |
|---|---|---|---|
| `/api/update/restart` | 「重启系统」按钮（index.html:3560） | **可达** | 保留（本地功能，不依赖 auto_updater） |
| `/api/update/check` | `checkHotUpdate` ← `performHotUpdate` ← 公告 action_type=update | 不可达（公告已清空） | **删除** |
| `/api/update/apply` | 同上 | 不可达 | **删除** |

同时删除 `auto_updater.py`（1,056）与 `generate_update_manifest.py`（423）。

### 修复：更新日志弹窗显示「暂无本地更新日志」

`app.js:parseLocalUpdateLog` 的版本头正则要求 `发布 vX.Y.Z` 后**直接跟冒号或日期括号**；
我原先写的 `（独立版基线）` 让整条正则不匹配 → `currentRelease` 为 null → 全部条目被跳过。
改为 `（2026-09-15）` 后正常。

> **后端文件写对了不等于前端能显示** —— 只有真的点开看才发现。

### WebUI 验证结果

| 检查项 | 结果 |
|---|---|
| 版本徽章 | `v1.0.0` ✅ |
| 热更新分组元素 | `hotGroup=false`, `hotBtn=false`（DOM 里不存在）✅ |
| 检查/立即/执行更新按钮 | **0 个** ✅ |
| 重启系统按钮 | **1 个**（保留）✅ |
| 更新日志弹窗 | `v1.0.0` / `2026-09-15` / 12 条本项目记录，无 `@qum22`、无 PR 编号 ✅ |
