# WebUI 实测验证记录（S1 进行中）

> 🕓 **历史快照（写于 2026-09-15 起，至 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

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
## 第 4 轮（2026-09-15 续）· 交互链路验证

前几轮验证的是**渲染**；这一轮开始跑「点按钮 → 调接口 → 出结果」的完整链路。

### 卡券管理（全链路通过）

| 步骤 | 操作 | 结果 |
|---|---|---|
| 新建 | 填写「固定文字」卡券并保存 | `POST /cards` → **200**，返回 `{id:55, name:"L4-TEST-CARD", type:"text", text_content:"L4 自动化测试卡密 ABC-123", enabled:true}` |
| 列表 | 刷新后查看 | 行内容 `L4-TEST-CARD / 固定文字 / 普通卡券 / 1 / 立即 / 启用 / 2026-9-15 23:07:22` ✅ |
| 删除 | 点行内删除（`deleteCard(55)`） | `DELETE` → **200**，返回 `[]` ✅ |
| 空状态 | 删除后 | 表格显示占位行「暂无卡券数据 / 点击"添加卡券"开始创建您的第一个卡券」✅ |

### 自动发货规则（新建 / 删除通过，编辑未验证）

| 步骤 | 操作 | 结果 |
|---|---|---|
| 前置 | 先建一张卡券 | `id=56 L4-RULE-CARD`，并出现在规则弹窗的「匹配卡券」下拉中 ✅ |
| 新建 | 关键字 + 选卡券 + 启用 + 保存 | 规则列表出现 `L4-TEST-ITEM / L4 自动化测试规则 / L4-RULE-CARD / 固定文字 / 启用 / 0` ✅ |
| API 复核 | `GET /delivery-rules` | `[{id:1, keyword:"L4-TEST-ITEM", card_id:56, delivery_count:1, enabled:true, description:"L4 自动化测试规则"}]` ✅ |
| 删除 | `deleteDeliveryRule(1)` | 列表回到「暂无发货规则」占位 ✅，`GET /delivery-rules` → `[]`（无重复残留）✅ |
| **编辑** | `editDeliveryRule(1)` | **未验证** —— 见下 |

### 编辑链路为什么没测成（是我的测试写错，不是产品缺陷）

`editDeliveryRule()` 打开的是**另一个弹窗** `editDeliveryRuleModal`，字段 ID 也整套不同：

```
新增弹窗: cardName / productKeyword / selectedCard / deliveryCount / ruleEnabled / ruleDescription
编辑弹窗: editRuleId / editProductKeyword / editSelectedCard / editDeliveryCount / editRuleEnabled / editRuleDescription
```

我沿用了新增弹窗的 ID 去填编辑弹窗，`#productKeyword` 取到的是**新增弹窗里残留的旧值**，
随后又调了新增的保存函数 `saveDeliveryRule()`（而非编辑的保存函数）—— 等于什么都没改。
列表行保持 `L4-TEST-ITEM` 不变，说明**编辑没有被触发**，而不是编辑失败。

事后用 `GET /delivery-rules` 复核确认**没有产生重复规则**（`[]`），测试数据已清理完毕。

### 本轮结论

- 「卡券管理」的**增 / 查 / 删**三条链路完整可用，含空状态渲染
- 「自动发货规则」的**增 / 查 / 删**三条链路完整可用
- 编辑链路**待下一轮用正确的字段 ID 重测**

### 测试数据清理

所有测试产生的卡券与规则已删除，`GET /cards` 与 `GET /delivery-rules` 均返回 `[]`。
## 第 5 轮（2026-09-15 续）· 系统设置 / 菜单设置链路

### 结论：功能正常，**本轮未发现产品缺陷**

但产出两条**测试方法论教训**，都是我自己踩的坑，记下来避免后续重复。

### 教材 1：不要用 JS 强改**禁用控件** —— 会造出假缺陷

我一度以为发现了缺陷：给 `#menu-about` 置 `checked=false` 并保存，菜单没变化，
于是怀疑「保存时忽略了 required 项」。

核对渲染代码后发现是**我错了**：

```js
${item.required ? '<span class="badge bg-secondary">必选</span>' : ''}
<input type="checkbox" id="menu-${item.id}"
    ${item.required ? 'checked disabled' : (menuSettings[item.id] !== false ? 'checked' : '')}>
```

required 项本来就是 **`checked disabled`** + 「必选」徽章 —— 真实用户**点不动**。
实测确认：

```
menu-dashboard       => checked=true disabled=true    ← 必选
menu-accounts        => checked=true disabled=false   ← 可编辑
menu-about           => checked=true disabled=true    ← 必选
menu-system-settings => checked=true disabled=true    ← 必选
```

**规则：交互测试必须先看 `disabled`，再动手。**

### 教材 2：断言可见性，别断言 DOM 存在性

接着我用**可编辑**的 `#menu-accounts` 跑真链路：复选框 `true→false` ✓、
`PUT /user-settings/menu_visibility` 200 ✓、存储值 `{"accounts":false}` ✓，
但重新加载后我断言「菜单里还有 accounts」→ 又以为有缺陷。

再核对 `applyMenuSettings()`：

```js
if (!item.required) {
    const isVisible = menuSettings[item.id] !== false;
    menuItem.style.display = isVisible ? '' : 'none';   // ← CSS 隐藏，元素仍在 DOM
}
```

**菜单项是 CSS 隐藏、元素仍在 DOM 里**，
而我的断言用的是 `querySelectorAll('[onclick*=showSection]')` —— 查的是 DOM 存在性。
改成计算样式后：

```
隐藏时: {"total":20,"hidden":["accounts"]}     ✓ 只有 accounts 被隐藏
恢复后: {"total":20,"hidden":[]}               ✓ 全部可见
```

**规则：可见性断言用 `offsetParent !== null && getComputedStyle(el).display !== 'none'`。**

### 链路验证记录（系统设置）

| 操作 | 结果 |
|---|---|
| 切换 `#menu-accounts` + `saveMenuSettings()` | `PUT /user-settings/menu_visibility` **200**、`PUT /user-settings/menu_order` **200** |
| 存储值回读 | `{"keys":13,"accounts":false}` ✓ |
| 重新加载后 | `accounts` 被隐藏、其余 19 项正常 ✓ |
| 恢复 | `hidden: []` ✓ |

### 顺带发现（供 D4 使用）

设置页有 3 个**登录相关开关**，其中 `registrationEnabled`（默认 `true`）
正是计划 D4「多用户登录入口移除」要处理的对象：

```
registrationEnabled   = true    ← 注册入口（D4 移除目标）
showDefaultLoginInfo  = true
loginCaptchaEnabled   = false   ← 测试容器关掉它才能用 admin/admin123 登录
```

### 工具改进

给 `_webtest/l4cdp.js` 加了 `evalfile <js文件>` 命令 ——
复杂表达式写文件再执行，彻底摆脱 PowerShell 嵌套引号的反复失败。
## 第 6 轮（2026-09-15 续）· 黑名单 / 通知渠道链路

### 结论：两条链路均正常，**本轮未发现产品缺陷**

### 黑名单管理（增 / 查 / 删 全通）

| 步骤 | 操作 | 结果 |
|---|---|---|
| 新增 | 填买家ID + 昵称 + 原因，点保存 | `POST /api/blacklist/personal` **200**，`{"success":true,"message":"成功添加 1 条黑名单","data":{"count":1}}` |
| 自动刷新 | 保存后自动重新拉列表 | `GET /api/blacklist/personal?page=1&page_size=20` **200** |
| 列表 | 检查行内容 | `用户级 L4TESTBUYER001 L4测试买家 全部账号 L4 自动化测试 2026/9/15 23:49:17`，表头 `共 1 条` ✓ |
| 删除 | `deletePersonalBlacklist(1)` | `DELETE /api/blacklist/personal/1` **200** `{"success":true,"message":"删除成功"}` |
| 删除后 | 列表回读 | `{"data":[],"total":0}`，表头 `共 0 条` ✓ |
| 筛选 | 填过滤条件 + `loadPersonalBlacklist(1)` | 正常发起（0 条时无可筛内容） |

顺带确认了几个**禁用状态是对的**：
  * 「批量删除」在无选中项时 `disabled=true` ✓
  * 分页「第 2 页」在只有 1 页时 `disabled=true` ✓

### 通知渠道（新增全通）

| 步骤 | 操作 | 结果 |
|---|---|---|
| 打开配置 | Webhook 卡片的「配置」按钮 | 弹窗「添加Webhook通知」，字段：channelName / channelEnabled / add_webhook_url / add_http_method / add_headers ✓ |
| 保存 | 填名称 + URL，`saveNotificationChannel()` | `POST /notification-channels` **200** `{"msg":"notification channel created","id":1}` |
| 列表 | 自动刷新 | `1 | L4测试渠道 | Webhook通知 | webhook_url: https://example.invalid/l4-tes... http_method: POST | 启用` ✓ |
| 清理 | `deleteNotificationChannel(1)` | 回读 `[]` ✓ |

### 教材 3：fetch 仪表包装会**叠加** —— 请求计数会翻倍

通知渠道的保存只调用了一次 `saveNotificationChannel()`，但我的计数显示 **3 次 POST**，
一度怀疑「一次点击发三个请求」。核对后确认**是仪表的问题**：

```js
// 我在每个测试脚本里都这样装一层：
var of = window.fetch;
window.fetch = function(){ ...记录...; return of.apply(this, a); };
```

而黑名单那组装了 **2 层**且从未还原，页面也没重载（我用的是 `showSection` 而非 `goto`），
通知渠道再装 1 层 → **3 层包装 → 1 次真实请求被记录 3 次**。
数字对得上：2 + 1 = 3。

代码侧证据：`saveNotificationChannel` 里只有**一个** `fetch` 调用（app.js:7758），
且只在**一处**被绑定。

**规则：**
  * 每组测试前先重载页面（或显式还原 `window.fetch`）；
  * 安装仪表时打标记（`window.__l4wrapped`），重复安装直接报错而不是静默叠加；
  * **看到异常调用次数先怀疑仪表，再怀疑代码**。

### 三条方法论教训汇总（都记在本文档里）

| # | 教训 | 触发场景 |
|---|---|---|
| 1 | 交互前先看 `disabled` —— 不能强改禁用控件 | 误判「必选菜单项保存被忽略」 |
| 2 | 断言可见性，不断言 DOM 存在性 | 误判「菜单隐藏不生效」（实为 CSS 隐藏） |
| 3 | 仪表包装会叠加，计数先怀疑仪表 | 误判「保存一次发三个请求」 |

三条的共同点：**都是测试侧的观测方法有问题，不是产品有问题。**
在把发现写进缺陷清单之前，先验证「我看到的」是不是「真实发生的」。
## 第 7 轮（2026-09-15 续）· 订单管理链路 + 测试数据自清理

### 订单管理：链路全部正常

| 操作 | 结果 |
|---|---|
| `refreshOrders()` | `GET /api/orders` 200 |
| 状态筛选 = `completed` | 12 条 → **1 条**，表头「共 1 条」 |
| 搜索不存在的订单 | → **0 条**，表头「共 0 条」 |
| 清空筛选 | 回到 **12 条** ✓ |

状态/关键字筛选是**前端过滤**（不发查询参数，符合设计）。

### 修掉测试污染

订单列表里躺着 **17 条 `TEST-*` 订单**。新增 `tests/l4_test_cleanup.py`，
给 5 个会写库的测试文件加清理，并清掉了现存残留。

**决定性验证**：跑完 199 个测试后 `RESIDUE orders=0 total=0`，账号只剩 `default`。

### 教材 4：清理钩子要放**模块级**

第一版用正则把 `tearDownClass` 插到「文件里第一个 `setUpClass`」之后，
结果装到了**不写库**的契约类上，而真正建订单的是 Runtime 类 → `TEST-F7-C` 残留。
改为模块级 `tearDownModule()` 后必然执行。

### 四条方法论教训

| # | 教训 | 触发场景 |
|---|---|---|
| 1 | 交互前先看 `disabled` | 误判「必选菜单项保存被忽略」 |
| 2 | 断言可见性，不断言 DOM 存在性 | 误判「菜单隐藏不生效」 |
| 3 | fetch 仪表只能装一层 | 误判「保存一次发三个请求」 |
| 4 | 清理钩子放模块级 | 订单残留（TEST-F7-C） |

前三条是「观测方法错」，第四条是「工具放置位置错」，本质相同：
**在把发现写进缺陷清单之前，先验证「我看到的」是不是「真实发生的」。**
## 第 8 轮（2026-09-15 续）· 剩余页面健全性巡检 + 数据表清单

### 7 个剩余页面：交互健全性全部通过

巡检判据（用已固化的脚手架）：每个 section 的**可见**按钮里，
"既没有 onclick、也没有 id、也不是 submit"的 = 疑似绑定缺失。

| section | 文本长度 | 可见按钮 | 禁用 | **未绑定** | 备注 |
|---|---|---|---|---|---|
| items | 245 | 8 | 5 | **0** | 无商品数据，批量类按钮正确禁用 |
| item-publish | 481 | 7 | 0 | **0** | 素材库/发布记录均为空（测试容器正常） |
| online-im | 79 | 3 | 0 | **0** | 「请先选择账号」引导正确 |
| data-management | 540 | 2 | 1 | **0** | 列出全部数据表 |
| message-filters | 254 | 8 | 2 | **0** | 空态 + 分页正确 |
| items-reply | 118 | 3 | 1 | **0** | 账号筛选式布局 |
| auto-reply | 81 | 1 | 0 | **0** | 需先选账号 |

**7/7 未绑定按钮数为 0** —— 没有发现"按钮点了没反应"的情况。

### 数据表清单（P6 输入）

测试容器实测：**38 张表，31 张空、7 张非空**。

但**空 ≠ 未用**（测试容器没有真实业务流量，生产库里这些表是有数据的）。
真正有意义的信号是**代码引用**。逐表扫描全仓库 .py/.js/.html 的标识符引用：

```
引用最多的: keywords 215 / orders 179 / cards 119 / item_info 102 / users 91
引用最少的: xy_platform_blacklist 5 / conversation_cid_cache 6 /
            scheduled_task_logs 7 / scheduled_rate_logs 8
```

**结论：37 张表全部有代码引用，一张都删不掉。**

这意味着计划里 P6 的「`store/` 只保留在用表」这一条 ——
在当前代码结构下**减行收益为零**。（真正能减的是把这些表的 CRUD 方法重写精简，
而那属于 P5 的重写工作量，不是"删表"。）

### 顺带确认：平台黑名单是有意保留的休眠链路

第 18 轮删掉了 `/api/blacklist/platform` 路由（前端零引用 ✓）。
但表 `xy_platform_blacklist` 与其 db 方法仍在，链路为：

```
blacklist_service.list_platform_blacklist   (D5：保留不启用)
  -> db_manager.list_platform_blacklist      (db_manager.py:10711)
     -> xy_platform_blacklist 表
```

`blacklist_service` 属 D5「保留代码但不启用」，所以这是**有意休眠**而非死代码 ✓ 无需处理。

### D4 的具体落点（继续积累证据）

多用户登录入口涉及：

| 项 | 位置 |
|---|---|
| `registrationEnabled` 开关 | 系统设置页（默认 `true`） |
| 登录页「邮箱/密码」「邮箱/验证码」两个 tab + 「还没有账号？立即注册」 | `static/login.html` |
| 注册页（独立整页） | `static/register.html` |
| `users` / `email_verifications` / `captcha_codes` 三张表 | `db_manager.py` |
| 对应路由（注册/验证码/邮件验证/找回密码） | `reply_server.py` |

删除需要**前后端同步**（前端有引用，不能只删后端），属 P5b 前端改造。

> **第 40 轮已完成**（见文末「第 10 轮 · P5b（D4）」）。`users` 表与 `captcha_codes`
> （单用户登录验证码）**保留** —— 前者装管理员账号，后者不属于多用户登录能力。
## 第 9 轮（2026-09-16）· 对抗性自审

35 轮里所有测试都是我自己写的 —— **自己验自己有盲区**。
收尾前做一轮对抗性审查：逐条问「这个修复会不会引入新问题」。

### 发现 1（真问题，已修）

**被状态机拒绝的写入仍会广播 `order.updated` 事件。**

```python
success = True
...
if allowed:
    success = db_manager.insert_or_update_order(...)
else:
    logger.warning("拒绝用发货进度覆盖订单状态...")     # ← 没动 success

if success and status_to_write in {...} and fresh_status != status_to_write:
    publish_order_update_event(...)                      # ← 照发不误
```

`success` 初值是 `True`，所以写入被拒绝时仍会为**一次没有发生的变更**发事件 ——
多标签页会据此刷出一个并不存在的状态。已修（拒绝分支置 `success = False`）。

### 发现 2（不是问题，但记录）

**跨事件循环 `ws.send()` 的实测结论。**

`Start.py:574` 把 uvicorn 跑在独立线程 + 独立事件循环；F-1 修复后手动发货接口
会经 `ConnectionGuard` 拿到**主连接**的 socket 再发送。写了决定性实验验证：

```
跨循环调用结果: {'ok': True}
连接数 1 -> 1        ← F-1 单连接原则成立
发出的发送帧 = 1     ← 发货帧确实经主连接发出
```

**结论：跨循环发送在本环境下可用，F-1 的手动发货路径安全。**

补充：这个模式**本来就有**（`reply_server.py:2331 / 13741` 从 API 路由直接碰
`live_instance.ws`）。严格说 asyncio transport 不保证跨线程安全，
但替代方案是"额外建连"——那正是 F-1 要消灭的东西。两害相权取其轻。

### 教材 5：异步上下文里不能同步等待线程

实验第一版写了 `t.join(timeout=25)`，在 async 函数里**同步阻塞事件循环** →
心跳停发 8 秒 → 看门狗触发重连 → 输出显示「连接数 1 → 2」，
一度以为是「多了一条连接」。改用 `await asyncio.to_thread(t.join, 25)` 后稳定为 1。
### 第 9 轮续（自审二）

**发现 4（真问题，已修）**：纯图片卡券会被落地校验误拦。

打标记点用「第一个文本步骤的内容」做探针；纯图片卡券的探针是空串，
而 `_await_delivery_landing` 对空串立即返回 False →
一旦打开 `XY_DELIVERY_LANDING_REQUIRED`，**所有图片发货都会被拒绝**。
已修：空探针视为「无法校验」而非「未投递」，不阻断打标记。

**复审 C-06**：`_reset_background_tasks` 的 docstring 与实现都表明它**只重置心跳任务**，
而 `ensure_heartbeat` 做同一件事且多一步 `await` → 严格更好，无回归。

**复审 F2**：逐值推演 `max_attempts=3 / base=600` → go / backoff / go / go / exhausted ✓；
`float(os.environ.get(K, "7") or 7)` 在设为 `"0"` 时正确得到 `0.0`（非空字符串是真值）✓。

**附带记录**：落地校验给每次自动发货带来最多 8 秒延迟（await，不阻塞事件循环）——
这是为了让「确认发货」建立在真实回执之上，与计划的设计红线一致。

---

## 第 10 轮（2026-09-16）· P5b：D4 多用户登录入口整体移除

### 改了什么

| 层 | 移除内容 | 证据 |
|---|---|---|
| 后端 | `POST /register`、`POST /send-verification-code`、`GET /register.html`、`PUT /registration-settings` + `RegisterRequest`/`SendCodeRequest`/`RegistrationSettingUpdate` 三个模型 | 路由装饰器 222 → 218 |
| 后端 | `GET /registration-status` **保留但固定返回 enabled=false**，且不再读 `system_settings` | 登录页 JS 仍在调用它，删掉会让登录页报错 |
| 页面 | `static/register.html` 整页删除 | `/register.html` → **404** |
| 登录页 | 两个邮箱 tab、两个邮箱表单块、「立即注册」区块、`sendVerificationCode()` | 961 → 830 行 |
| 设置页 | 「开启用户注册」开关 + `loadRegistrationSettings()` + 保存分支 | `index.html` −3 行、`app.js` −40 行 |

### 为什么登录页保留两个**空**容器 + 一个隐藏单选

登录页既有 JS 在 `switchLoginType()` / `showSecurityCaptcha()` 里按 id 取用
`emailPasswordLoginForm` / `emailCodeLoginForm`，并读 `input[name="loginType"]:checked`
的值做分支。**直接删节点会让它抛 TypeError 并打断登录流程** —— 所以：

* 两个表单块保留为 `display:none` 的空 div（同名 id 不变）；
* 保留一个 `class="d-none"` 的 username 单选，值仍是 `username`。

这条约束写进了回归测试（`test_login_page_keeps_js_contract_nodes`），
避免后来者「顺手清理」时把登录页打死。

### 验证（截图 + 识图 + 路由探测）

```
GET /                  -> 200
GET /register.html     -> 404      ← 路由与页面都已删除
GET /static/login.html -> 200
```

* 登录页识图复核：只有「用户名 / 密码 / 登录」+ 默认账号提示，
  **没有**三个 tab、**没有**「还没有账号？立即注册」（`_webtest/l4/d4-login.png`）；
* 实际登录一次：`admin` / `admin123` → 跳转 `/admin`，仪表盘正常（`d4-dashboard.png`）；
* 系统设置页识图复核：卡片标题已是「**登录设置**」，只剩「显示默认登录信息」与
  「登录页面安全验证」两个开关，「开启用户注册」已消失（`d4-settings4.png`）。

### 踩坑记录（同类第 3 次）

断言「某文案/路径已消失」时**必须先去注释**：

1. `reply_server.py` 里我写的解释性 docstring 提到 `/register.html` → 假失败；
2. `index.html` 里我写的 HTML 注释提到「开启用户注册」→ 假失败；
3. 更早的 C-08 / F10 / F9 也是同类（注释里提到旧代码）。

现在的测试统一走 `python_code_only()`（先 `ast` 去 docstring，再正则去 `#` 注释 ——
顺序不能反，反了会因字符串里的 `#` 被截断而 `SyntaxError`）与 `html_without_comments()`。

### 测试

新增 `tests/test_api_single_user_login.py`（9 个用例）。容器全量 **269 个用例全过**
（0 失败 / 0 跳过）。

---

## 第 11 轮（2026-09-16）· S2：热更新残留清理 + 20 页全量巡检

### 改了什么（净 −894 行，全部在静态层）

| 区块 | 原位置 | 处置 |
|---|---|---|
| 仪表盘公告里 `action_type === 'update'` 动作 | `app.js:441` | 删 |
| 系统设置页显示热更新按钮组 | `6522 / 16348·16368·16374·16386·16393` | 删（`index.html` 里早已没有该元素 → 纯死引用） |
| `remoteVersionInfo` + **两个 localStorage 键**（`hot_update_auto_check_disabled` / `hot_update_ignored_version`）+ 全部「自动检查 / 忽略版本」偏好函数 | `21144–21247` | 删 |
| `showUpdateInfo()`（更新提示弹窗，内含 `hotUpdateBtn`） | `21402–21566` | 删（**已无调用者**） |
| `showBenefitsModal()` + `getBenefitsInfo()` | `21663–21797` | 删 —— 里面**硬编码了 `http://116.196.116.76/version.php`**（S0「切断远端」漏网的作者侧查询；`benefitsBadge` 在 `index.html` 早已被注释掉） |
| 「热更新功能」整块：`checkHotUpdate` / `performHotUpdate` / 确认·进度·重启三个弹窗 / 注入的 `.spin` 样式 | `22272–22727` | 删 |
| `index.html` 里被注释掉的权益徽章 | `244–249` | 删（休眠地雷 + 作者品牌残件） |

**保留**（交接文档要求的）：`/api/update/restart`（本地重启，系统设置页用）、
`/static/version.txt` + `/static/update_log.txt` 的本地版本与日志展示（版本徽章 → 更新日志弹窗）。
被删的 `.spin` 注入样式是**重复定义** —— `static/css/components.css` 里本来就有同名 keyframes。

### 做法（沿用本项目纪律）

2.4 万行文件不手改：写**带锚点断言**的脚本（12 段删除逐段按「行号 + 内容」双重锚定，
任一不符即整份放弃、不写盘；改完断言 30 个待删符号归零、8 个待保留符号仍在），
再叠加 **`node --check`** 语法门禁。

### 验证

* `node --check static/js/app.js` 通过；
* **20 个页面全量巡检**：逐页 `showSection()` 激活 → 容器存在 / 内容量 / **0 个 JS 错误**
  （探针同时挂 `window.onerror` + `unhandledrejection` + `console.error` 三个钩子；
  若某页 id 不存在，`showSection` 自己会 `console.error('找不到页面元素')` —— 本轮一次都没出现）；
* 运行时断言：`typeof performHotUpdate / checkHotUpdate / showUpdateInfo / showBenefitsModal /
  getBenefitsInfo / refreshHotUpdateButtonState` 全为 `undefined`；
  `showChangelogModal / loadSystemVersion / showVersionInfo` 仍为 `function`；
* 保留链路实测：点版本徽章 → 更新日志弹窗打开且可见；版本号读到本地 `v1.0.0`；`.spin` 动画仍在（computed `animationName === 'spin'`）；
* 识图复核：商品发布 / 消息过滤 / 在线客服 逐张核对（在线客服与消息过滤是**合理空态**，不是白屏 ——
  探针的 `内容量 < 80` 判据会把空态误报成"空页"，识图才是准的）；
* 门禁：AST 契约一致 · 运行时路由表 **216/216** · 容器全量 **354 用例全过** · `scan_residue` 为空。

### 教材 6：删「残留」前先分清三类

| 类型 | 判据 | 本轮的实例 |
|---|---|---|
| **死引用** | 元素是否可能命中（`getElementById` + DOM 里是否存在） | `dashboardHotUpdateGroup`（元素早已不在 `index.html`） |
| **死代码** | 调用图里还有没有调用者 | `showUpdateInfo()`（无调用者）、`showBenefitsModal()`（唯一入口在 HTML 注释里） |
| **休眠地雷** | 被注释掉的 UI/文本是否指向已删符号 | 注释掉的 `benefitsBadge` → 已删的 `showBenefitsModal()` |

三类都要清，但只有**第三类**必须靠「全仓 grep + 人判断」——它不会报错、也不会出现在调用图里。

---

## 第 12 轮（2026-09-16）· S2 加深：消息过滤页**真实 CRUD 全链路**（不是渲染巡检）

### 为什么补这一轮

第 8 轮做过"剩余页面交互健全性巡检"、第 11 轮做过 20 页全量巡检（0 JS 错误），但两者都在
**渲染/健壮性**层面 —— 没有一条"在真实页面上把数据真的增删改成功"的证据。
本轮补上：**走页面自己的函数**（不是绕过 UI 直接打接口），全程 `TEST-` 前缀，事后残留必须为空。

### 对象与判据

选「消息过滤」：它直接影响"跳过自动回复 / 跳过 AI / 暂停会话"，静默失效的表现是
"规则配了但没生效"——属于最难从日志里发现的那类失效。

每步都以**接口回读**为准，DOM 只作辅助：

| 步骤 | 操作 | 证据（实测） |
|---|---|---|
| 新增 | 填表 + `saveMessageFilterRule()`（POST） | `total` 0→1；`patterns` 按行拆成 `['TEST-S2-关键词','TEST-S2-第二行']`；`pause=15`；`notify/skipAuto=true`；toast「消息过滤规则已保存」；列表 1 行 |
| 编辑 | `editMessageFilterRule(记录)` 回填 → 改 `pause 15→30`、`skipAi true→false` → 保存（PUT） | 回读 `pause=30`、`skipAi=false`；toast「消息过滤规则已更新」 |
| 删除 | `deleteMessageFilter(id)`（DELETE；无头环境里 `confirm` 自动放行） | `total` 1→0；`stillThere=false`；列表回到「暂无过滤规则」；toast「删除成功」 |
| 全程 | — | `jsErrors = 0` |

截图：`_webtest/l4/s2crud-filter-created.png`（列表 1 行：范围/规则/匹配/动作/状态/时间/操作 + 保存成功 toast）

### 结论与边界

* 消息过滤页：**新增 / 编辑 / 删除三条真实链路全部通过**；匹配方式、消息来源、多行 patterns、
  三个动作开关、暂停分钟、启用开关逐一回读一致；
* 商品发布 / 在线客服：只能做**渲染级**验证（前者需真实账号与素材、后者需活跃会话），第 11 轮已覆盖；
* 残留：CRUD 数据一律 `TEST-` 前缀，跑完 `scan_residue = {}`；
* 本批**未改任何产品代码**（纯验证）；门禁照跑以证明基线未漂移：AST 契约一致 ·
  运行时 **216/216** · 容器全量 **366 用例**全过。

---

## 第 13 轮（2026-09-16）· S2 加深：卡券管理 + 自动回复的真实 CRUD / 改完还原

### 卡券管理：新增 / 编辑 / 删除全链路（**走页面自己的函数**）

| 步骤 | 实测 |
|---|---|
| 新增 | `showAddCardModal()` → `#cardName` + `#cardType=text` + `#textContent` → `saveCard()`：列表 0→1，记录 `{id:165, name:'TEST-S2-卡券', type:'text', text:'TEST-S2-固定文字内容', enabled:true}`，toast「卡券保存成功」 |
| 编辑 | `editCard(id)` 回填 → 改文字 → `updateCard()`：回读 `TEST-S2-固定文字内容已编辑`，toast「卡券更新成功」 |
| 删除 | `deleteCard(id)`：列表 1→0，DOM 回到「暂无卡券数据」 |
| 全程 | `jsErrors = 0`；识图 `_webtest/l4/s2crud-cards.png`（列表 1 行 + 统计「总卡券数 1 / 固定文字 1」+ 保存成功 toast） |

### 自动回复：**改完还原**（它不是一次性测试数据，而是账号配置）

`default_replies` 以 `cookie_id` 为主键（**按账号一行**，不是命名实体），所以验证方式不是"建了再删"，
而是 **记录 → 设值 → 校验 → 还原 → 再校验**：

| 步骤 | 实测 |
|---|---|
| 记录原始 | `{'enabled': false, 'reply_content': '', 'reply_once': false}` |
| 设值 | 走页面 `saveDefaultReply()`（PUT）→ 回读 `reply_content='TEST-S2-默认回复内容（请忽略）'`、`enabled=true` |
| 还原 | 三个字段写回原值 → 回读一致 ⇒ **`restoredExactly = true`**（逐字段 JSON 比对） |
| 直查库 | `default_replies = [('default', 0, None, 0)]` ⇒ 确实还原（API 的 `''` 与库里的 `NULL` 等价） |

### 顺带加固：把"按账号一行"的表纳入残留扫描

`default_replies` 原本**不在** `l4_test_cleanup` 的残留扫描表里 —— 这类"按账号一行"的表最容易漏
（清理脚本只管有名字的实体）。已登记 `("default_replies", ("cookie_id", "reply_content"))`，
于是"万一没还原"也能被 `scan_residue` 抓出来（同类的 `conversation_cid_cache` 是上一轮加的）。

### 验证

* 残留：`scan_residue = {}`（卡券已删、默认回复已还原）✓
* 容器全量 **366 用例全过**（本批动了测试支撑文件，故照跑）· AST 契约一致 · 运行时 **216/216**

---

## 第 14 轮（2026-09-16）· S2 加深：黑名单管理真实 CRUD（批量新增 / 停用 / 删除）

### 为什么挑这一页

黑名单是**风控相关**页面：F-1「黑名单误拦」是历史真实缺陷，而这里是它的数据源头。
列表与开关一旦和实际拦截逻辑不一致，表现是"该拦的没拦 / 不该拦的被拦"——两种都很难从日志看出来。

### 走页面自己的函数（不绕过 UI）

| 步骤 | 实测 |
|---|---|
| 批量新增 | `#blacklistBuyerIds` 填两行 → `createPersonalBlacklist()`（POST）：`total` 0→2，buyer_id = `TEST-S2-BUYER1/2`，nick / reason / `is_enabled=true` 逐项正确，toast「成功添加 2 条黑名单」，列表 2 行 |
| 停用 | `togglePersonalBlacklist(id,false)`（**PATCH** `/{id}/toggle`）→ 回读 `is_enabled=false`，toast「黑名单已禁用」 |
| 删除 | `deletePersonalBlacklist(id)` → `total` 2→0，DOM 回到「暂无黑名单记录」 |
| 全程 | `jsErrors = 0`；识图 `_webtest/l4/s2crud-blacklist.png`（列表 2 行 + 状态开关 + 成功 toast） |

### 顺手核了一遍「UI 调用的方法 vs 路由声明」

`app.js` 用 `PATCH` 调 `/api/blacklist/personal/{id}/toggle`，后端声明也是 `@app.patch(...)` ✓ 一致。
（这条检查有来由：前端调用、后端没有的**死接口**真出现过 —— 上一轮铲掉的 `getBenefitsInfo` 就是。
顺带暴露我自己的一次误判：第一次 grep 只搜了 `get|post|put|delete`、没带 `patch`，差点把 toggle 误判成死接口。
**判据不全 = 假结论**，这是本项目第 4 次同类教训。）

### 加固

`xy_personal_blacklist` 原本不在残留扫描表里 —— 已登记
`("xy_personal_blacklist", ("buyer_id", "buyer_nick", "reason", "cookie_id", "item_id"))`。
直查应用库复核：黑名单空、`default_replies` 已还原、`cards` 空 ⇒ **`scan_residue = {}`**。

### 验证

容器全量 **366 用例全过**（本批动了测试支撑文件）· AST 契约一致 · 运行时 **216/216**
