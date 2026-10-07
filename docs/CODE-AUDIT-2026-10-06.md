# 代码审计报告 · 2026-10-06（**登录链为重点**）

> 触发：用户指板「给我完整审计一遍，清理掉屎山」「混乱的调用就是当前问题的重要原因」「先记录，之后一并处理」。
> 状态：**只审计、未清理**（除 `normalize_bool` 一例已随 `64a77b5` 合并）。

## 0. 方法与可重跑

```bash
python tools/code_audit_dupes.py     # 本次新增并入库，幂等只读
```

输出五节：① 同作用域同名重复定义 ② 函数体逐字节相同 ③ 近似重复(≥0.85) ④ 真死代码 ⑤ 登录链浏览器生命周期责任图。

**三条判据（血泪，别删错）**：
1. **同名重复 ≠ 死代码**：FastAPI 的 `@app.get(...)` **在定义时即注册路由**，前一份函数**名字被覆盖但路由仍活着** ⇒ 删它 = 删线上接口。判据：先看 `decorator_list`（本次 3 组同名**全部带不同路由**）。
2. **函数体 md5 相同 ⇒ 真重复**，按「功能相同只应有一份定义」合并。
3. **近似(≥0.85)但不同 ⇒ 提取公共部分 + 薄封装**，不要直接删（`get_all_items` ×2 相似度 0.99 但分别服务 `/items` 与 `/itemReplays`）。

## 1. ★ 登录链浏览器生命周期责任图（本次审计的核心）

| 模块 | 开 ctx | 开 page | 关 page | 关 ctx | 滑块分支 |
|---|---|---|---|---|---|
| `XianyuAutoAsync.py` | 4 | 4 | **0** | 5 | 132 |
| `kernel/slider_stealth.py` | 5 | 10 | 6 | 4 | 225 |
| 其余登录链模块 | 0 | 0 | 0 | 0 | — |
| **合计** | **9** | **14** | **6** | **9** | |

**结论（这就是"谁关了页面"查不清的结构性根源）**：
- 登录链里 **9 个开上下文 / 14 个开页面 / 6 个关页面 / 9 个关上下文**，散落在两个大文件里；
- **`XianyuAutoAsync.py` 开了 4 个 ctx、4 个 page，`page.close()` 却是 0** —— 关页面全靠 `browser.close()/context.close()` ⇒ 任何 `page.is_closed()` 都可能是"上下文被整体关掉"的副作用，而**调用点互不知情**；
- **只有 `slider_stealth` 有滑块分支**；`XianyuAutoAsync` 自己的 4 个浏览器**完全没有**滑块处理（今天两个 bug 全在这里：`_refresh_cookies_via_browser` 与 `_refresh_cookies_via_browser_page`）。

## 2. 三类重复 + 死代码

### 2.1 同作用域同名重复定义（3 组，**均带不同路由 ⇒ 只能改名**）
| 函数 | 定义 1 | 定义 2 |
|---|---|---|
| `generate_captcha` | `@app.get('/captcha/generate')` L1340 | `@app.post('/generate-captcha')` L1925 |
| `get_all_items` | `@app.get("/items")` L8888 | `@app.get("/itemReplays")` L10034 |
| `get_items_by_cookie` | `/items/cookie/{cookie_id}` L9008 | `/itemReplays/cookie/{cookie_id}` L10048 |

### 2.2 函数体逐字节相同（真重复 → 各留一份）
| 组 | 位置 | 状态 |
|---|---|---|
| `_normalize_bool` ×2 | `blacklist_service` ≡ `message_filter_service` | ✅ **已合并**（`utils/value_utils.py`，`64a77b5`） |
| `_status_from_result` ×2 | `auto_rate_task` ≡ `auto_red_flower_task` | 待处理 |
| `root` ≡ `login_page` | `reply_server.py` L1328 / L1407 | 待处理 |
| `generate_mid` / `generate_uuid` / `generate_device_id` / `generate_sign` ×4 | `kernel/slider_fallback` ≡ `kernel/xianyu_utils` | ✅ **已查证：不合并**（见下） |

**★ 2026-10-06 查证结论：这 4 组刻意重复，不应合并。** 证据三条 ——
1. `kernel/slider_orchestrator.py:229` 有 `from kernel.slider_fallback import DrissionHandler` ⇒ **模块在被实际使用**；
2. `docs/handoff/L4-NOTES.md:184`：`kernel/slider_fallback.py \| 2,162 \| **A 保留**（已就位）` ⇒ **此前分级时被明确保留**；
3. `slider_fallback` 走的是 **DrissionPage**（另一套浏览器自动化库），与主路径的 Playwright **本就解耦**
   ⇒ 兜底模块**不依赖主路径的助手函数**是设计意图，复制签名函数是有意为之。

## 7. ★ 批次 B 施工单（2026-10-06 差异表已完成，下一步照此执行）

### 7.1 已查明的骨架（三段**完全一致**）

```
launch(headless=True) → new_context(UA=resolve_user_agent, viewport) → add_cookies
→ new_page → goto("https://www.goofish.com/im") → [滑块守卫：detect_slider] → reload
→ context.cookies() → protected_merge_cookie_dicts → 写回 → close
```

### 7.2 差异只在四处（合并时必须参数化）

| 差异点 | `refresh_cookies_from_qr_login` (442行, L14999) | `_refresh_cookies_via_browser_page` (296行, L15442) | `_refresh_cookies_via_browser` (370行, L15751) |
|---|---|---|---|
| 入参 | `qr_cookies_str, cookie_id, user_id` | `current_cookies_str, restart_on_success` | `triggered_by_refresh_token` |
| cookie 来源 | 传入的扫码串 | 传入的当前串 | `self.cookies_str` |
| 日志/凭据标识 | `target_cookie_id` / `target_user_id` | `self.cookie_id` | `self.cookie_id` + `_x5_fingerprint` |
| 额外处理 | x5 陈旧字段丢弃、账号切换判定、字段详单 | — | `browser_cookie_refreshed` 标志 |
| 写回时机 | 直接写库 | 按 `restart_on_success` | 按 `triggered_by_refresh_token` |

### 7.3 施工步骤（每步独立提交 + 门禁 918）

1. **抽 core**：新增 `_refresh_cookies_via_browser_core(self, cookies_str, *, log_id, on_success=None)`，
   把 `_refresh_cookies_via_browser`（**生产实际在跑的那个**，先以它为准）的骨架原样搬入，
   差异点全部参数化；**此时不删任何旧函数**。
2. **改第一个调用方**：`_refresh_cookies_via_browser` 改成薄封装（`on_success` 里设置
   `browser_cookie_refreshed` 标志）。跑门禁 + 用**凭证指纹日志**验证它仍拿新凭证。
3. **改第二个**：`_refresh_cookies_via_browser_page` 薄封装（`restart_on_success` 映射到 `on_success`）。
4. **改第三个**：`refresh_cookies_from_qr_login` 薄封装（x5 陈旧字段丢弃 + 账号切换判定
   放进它的前置/后置处理，不塞进 core）。
5. **删冗余**：确认三个薄封装都工作后，删掉 core 里已无用的分支与重复日志。

### 7.4 验收判据（缺一即不算完成）

- 每步门禁 918 全绿；
- `xianyu_slider_debug_<日期>.log` 里 `刷Cookie使用的凭证指纹` 与 `★ 滑块成功凭证指纹(基准)` **一致**；
- `距上次滑块成功不足 … 跳过本次浏览器刷Cookie` 仍会命中（C-5② 未被破坏）；
- `★ 退避计算输入` / `【链路就绪】` 等观测行不减少。

### 7.5 为什么必须先以 `_refresh_cookies_via_browser` 为准

它是**生产实际在跑的那一个**（`d208fa5` 修的就是它）—— 2026-10-06 那次"全绿后 12 秒又开浏览器"
就是它。兄弟函数 `_page` 当天只跑了 2 次。**先搬在跑的那份，才不会再犯"改错地方"**。

### 7.6 ★ 施工中的口径修订（2026-10-06 续轮，**先别按 7.3 第 2 步做**）

**B-1 已完成**（`3158e1b`）：`_refresh_cookies_via_browser` 抽出为
`_refresh_cookies_via_browser_core(self, on_success=None)` + 薄封装，行为逐行等价，门禁 918 全绿。

**但 7.3 第 2 步（把 `_refresh_cookies_via_browser_page` 也改成薄封装）经查证不可直接照做。**

骨架级差异表（7.2）说"差异面窄"，那只对 `_via_browser` 成立。**控制流级**再看 `_page`，
它的 `restart_on_success` 是**中段二选一 + 提前返回**，不是末尾回调：

```python
15668  if not changed_cookies and not new_cookies:
15669      if restart_on_success:
15670          logger.warning("Cookie无变化，可能当前cookie已失效")
15671          return False                      # ← 中段提前返回
15678  if restart_on_success:
15681      update_success = await self._update_cookies_and_restart(real_cookies_str)
15685      return True / 15688 return False      # ← 中段提前返回
15690  old_cookies_str = self.cookies_str          # ← 仅 restart_on_success=False 才走到
```

⇒ `on_success`（末尾触发）**无法表达**这种结构；硬套 core 会**改变行为**（这正是"不得留下
半应用的重构"要防的）。

**修订后的做法（推荐）**：不追求"三个整体薄封装"，改为抽**共享中段**——
把三份真正重复的部分（launch → new_context → add_cookies → new_page → goto("/im") →
滑块守卫 → reload → context.cookies() → protected_merge）抽成一个 helper，
**各自保留自己的成功/失败收尾**（`_page` 的中段二选一、`_via_browser` 的 on_success、
`_qr_login` 的 x5 陈旧字段丢弃 + 账号切换判定）。

## 附：批次 D 结论（2026-10-06 续轮 4）—— 同步/异步双份**不合并**

审计曾用函数体相似度把它列为 0.87 / 0.95 的近似重复。**逐行 diff 后结论相反。**

小对 `run_slider_strict` 与 `run_slider_async_strict`：共用逻辑只有 2 行 `validate_slider_result(...)`，
差异是**两套底层 API** —— 一个调 `slider.run`，一个 `await slider.async_run`。本质不同，不是重复。

大对 `run_slider_with_fallback`(83 行) 与 `run_slider_async_with_fallback`(103 行)：**diff 51 行**，
且差异是本质的异步适配 **加上异步版独有的行为** —— 异步版把兜底引擎包进 `asyncio.wait_for`，
并在 `except asyncio.TimeoutError` 时**直接返回主引擎结果**。**这一整段语义只存在于异步版。**
合并会把它删掉。

**判据补充（与 §2.2 的三类并列）：相似度高是文本指标，不是语义指标。** 判定重复必须看控制流
与行为差异；**同步/异步双 API 是设计，不是屎山**。

## 附二：批次 G 首次尝试（续轮 5）—— 触发 API 契约门禁，**已回滚**

做法：13 个 CRUD handler 共用**逐行相同**的 7 行前导（CookieManager 就绪 + user_id +
db_manager 导入 + 归属校验），抽成 `_require_cookie_permission(cid, current_user)`，
13 处替换为一行调用。AST 定位 13/13、编译通过。

**门禁第 1 道（AST 契约）判红 ⇒ 未提交，已从备份整体回滚**（`git status` 为空，
与已提交状态逐字节一致）。

**诊断**（本轮查清）：门禁那行「基线 206 / 现存 191 + 15 工厂运行时注册」是 gate.ps1 里
**写死的说明文字**，不是失败详情；真正的判据是 `python tools/api_contract.py check` 输出里
有没有「契约一致」。干净树上实测：基线 206 / 当前 191（15 条工厂运行时注册）+ **契约一致 ✓**。

**根因（决定性）**：`api_contract.py` 的输出里明写 ——
「四条 HTTPException 文案**刻意留在路由里**给 error_details 门禁钉」。
即：**这些 detail 文案是项目有意保留在每个路由内的用户可见契约**。我抽前导时把
`CookieManager 未就绪` / `无权限操作该Cookie` 挪进了 helper ⇒ **动了这条契约** ⇒ 判红。

**结论：G 的"共享前导"抽取不能照做**（会移走契约钉住的文案）。若仍要减少重复，
只能**保留每条 detail 在路由内**（例如 helper 接收文案参数），收益随之大幅下降。

## 附三：批次 G 收口（续轮 8）—— 契约把「响应键」也钉在路由级

G-2/G-3 已把「凭证前导」的重复全部收口（39 处 → 1 份，共 −66 行，契约一致 ✓）。

**G-4 试做最大的一对**（`get_risk_control_logs` ↔ `get_admin_risk_control_logs`，63/58 行、
diff 仅 2 处、可省约 52 行）：两函数 **11 个参数完全相同、try 内 39 行查询体逐行相同**，
差异只在 except 分支的文案。抽法明确（文案留在路由内）。

**但契约检查判红，而且是新的一类**：
```
- 响应键丢失: GET /admin/risk-control-logs (少了 [limit, offset])
- 响应键丢失: GET /risk-control-logs      (少了 [limit, offset])
```
⇒ 把**响应字典构造**搬进 helper 后，契约就**在路由级看不到那些响应键**了。
（已从备份恢复，`git status` 为空、契约一致 ✓。）

**⇒ 契约的两条硬约束（已实证）**：
1. **用户可见 `detail` 文案**必须留在路由内（G-1 教训）；
2. **响应键**必须在路由级可见（G-4 教训）。
⇒ **凡把「响应构造」搬出路由的抽取，一律不可行。**

**⇒ G 收口**：审计列的 18 对剩余相似，绝大多数是**响应构造**层面的相似（CRUD handler 都要
构造响应字典）⇒ **契约禁止**。可做的部分（前导）已全部做完。

**可复用判据（写进交接）**：改 reply_server 前先本地跑 `python tools/api_contract.py check`；
**只抽「准备」（取 user/cookie/权限），不抽「响应构造」**。

**另一条可复用的判据**：本仓 `api_contract` 是**冻结契约**（"一条能力都不删"，含用户可见文案）。
任何重构若改变了**路由级的可见文案归属**，都会被它拦下 —— **这门的红不是误报**。

**结论：批次 D 关闭，不合并。** 日后若要收敛，正确做法是给同步版**补上**超时保护（加能力），
而不是把两份合成一份（删能力）。

**验收不变**：每步独立提交 + 门禁 918 全绿；用 `刷Cookie使用的凭证指纹` 与
`★ 滑块成功凭证指纹(基准)` 对表验证凭证仍新鲜。
**⇒ 判据补充：判定"重复"之前必须先分清三类 —— ① 功能相同名字不同 ⇒ 合并；② 功能不同碰巧同名 ⇒ 改名；
③ 为解耦/兜底而刻意复制 ⇒ 不动。** 只看"函数体相同"就会把第 ③ 类误合并，破坏兜底独立性。
| `tools/*::call` ×10、`main.check` ×5 | 独立工具脚本 | **建议不动** |

### 2.3 近似重复 ≥0.85（**共 44 对，登录链内 30+**）
- **`reply_server.py` 内部是主体**：message_filter / personal_blacklist / comment_template / auto_comment / auto_red_flower / cookie 更新 / risk_control_logs / stream_* —— **典型"复制粘贴式 CRUD"**（0.81–0.99）；
- `slider_orchestrator.run_slider_with_fallback` ↔ `run_slider_async_with_fallback`（**0.87**）、`run_slider_strict` ↔ `run_slider_async_strict`（**0.95**）⇒ **同步/异步双份，正是"改错地方"的同源陷阱**；
- `XianyuAutoAsync.log_captcha_event` ↔ `slider_fallback.log_captcha_event`（0.90）；
- `auto_rate_task_loop` ↔ `auto_red_flower_task_loop`（0.95）。

### 2.4 真死代码（无装饰器 + 全仓仅 1 次出现 + 函数体>1 行）—— **仅 5 个**
```
kernel/slider_orchestrator.py::has_x5_cookie (L113)
kernel/slider_stealth.py::get_slider_stats (L14792)
services/notification_preview.py::missing_test_data_types (L103)
services/notification_preview.py::leftover_placeholders (L109)
utils/product_sku.py::build_sku_payload_fields (L248)
```
注：初版扫描报「115 个未被引用」是**假阳性** —— 绝大多数是 FastAPI 路由 handler（被框架按装饰器引用）。加"排除带装饰器"后只剩 5 个。

**★★ 2026-10-06 订正（本节的"5 个"是错的）**：

上述口径在**统计名字出现次数**时只统计了「能成功解析的文件」，漏掉的文件导致**计数偏低** ⇒
把一个**在仓内出现 3 次**的活函数（`kernel/slider_orchestrator.py::has_x5_cookie`）误判为死代码。
删除脚本的"断言命中次数"在写盘前就中止了它（**未改任何文件**，`git status` 已确认干净）。

**修正口径**（无论能否解析，全部 .py 都计入名字统计；297 个文件）后真实结果：**35 个**，
其中大块头：

| 位置 | 行数 | 说明 |
|---|---|---|
| `kernel/slider_stealth.py::login_with_password_headful` | **368** | **整条"有头密码登录"实现都是死的**（现行是 `login_with_password_playwright`） |
| `utils/item_search.py::search_items` | **168** | 死 |
| `utils/product_sku.py::build_sku_payload_fields` | 71 | 死 |
| `db_manager.py::send_verification_email` | 54 | 死 |
| `kernel/slider_stealth.py::_select_preferred_browser_profile` | 42 | 死 |
| `kernel/slider_fallback.py::adjust_y_offset_settings` | 32 | 死 |
| 其余 29 个 | 2–31 | 死（`db_manager` / `slider_stealth` / `conn/*` 等） |

**教训（已按 §12 归位：项目级）**：任何"未被引用"的判定，**名字统计必须覆盖全部文件**，
不能只覆盖"解析成功的文件"—— 否则计数偏低会把活代码判成死的。**且删除脚本必须先断言命中次数、
断言不过就整批放弃**（本条正是靠这道断言避免了误删线上代码）。

## 3. ★ "同一件事写了多份"（登录链的屎山主体）

**"开浏览器 → 访问 `https://www.goofish.com/im` → 取 cookie" 至少 3 份**：
```
XianyuAutoAsync.py:15084  _refresh_cookies_via_browser_page 的兄弟段（15102 前）
XianyuAutoAsync.py:15472  _refresh_cookies_via_browser_page
XianyuAutoAsync.py:15783  _refresh_cookies_via_browser   ← 生产实际在跑的那个
```
外加 `kernel/slider_stealth.py` 内 `/im` 访问点：`:6138 goto_im`、`:6151 fresh_page`、`:6481 probe_page`、`:5151 goto_im`、`:13550 target_url`。

⇒ **同一件事 6+ 处实现，各自管理浏览器生命周期，且只有 `slider_stealth` 那份有滑块处理**。

## 4. ★★ "不拿已获取的有效凭证去操作"（本轮新增维度，**待深挖**）

**凭证有两个面**：
- **内存面**：`self.cookies_str` / `self.cookies`（`XianyuAutoAsync.py:2101/2105` 初始化，`:3680-3681` 刷新时更新）
- **DB 面**：`update_config_cookies()`（`:9565`）写回；`_reload_latest_cookies_from_db()`（`:7522`）读回

**已知 reload（读 DB）点**：8147 轻量保活前 / 8363 token刷新前 / 8581 / 8735 滑块成功后稳定窗口 / 8882 / 8912 / **16654 `{api_name}调用前`**
**已知写回（写 DB）点**：7653 / 9334 / 9528 / 9554 / **15612** / **15945**（后两个就在 `_refresh_cookies_via_browser*` 内部）

**⇒ 必须查清的具体问题（下一步）**：
1. **`fetch_order_detail_info`（`XianyuAutoAsync.py:12545`，→ `:12588 fetch_order_detail_simple(...)`）在开浏览器前，传给 `order_detail_fetcher` 的 `cookie_string` 是「DB 最新」还是「内存 `self.cookies_str`」？** 该函数在 12545–12590 之间**没有** `_reload_latest_cookies_from_db` 调用（上表未列出）⇒ **高度可疑**。
2. **为什么这条要紧**：今天 **15:28:22** 滑块成功并写回 DB → **15:28:41**（19 秒后）`order_detail_fetcher` 开浏览器（`已设置 64 个Cookie`）→ 15:28:49「无法获取订单状态」→ 关浏览器。**若它拿的是旧快照，就是标准的"不拿已获取的有效凭证去操作"** ⇒ 用旧凭证访问 goofish ⇒ 再被挑战 ⇒ 零滑块处理 ⇒ 直接关。**与你观察到的现象完全同形。**
3. 同类待查：`:15612` / `:15945` 内部写回 DB 之后，**`self.cookies_str` 是否同步更新**（否则内存面继续用旧值）。

## 5. 建议清理批次（每批独立变更单元：基线 → 改 → 门禁 918 → 单独提交）

| 批 | 内容 | 风险 |
|---|---|---|
| **A** | 2.2 剩余 7 组逐字节相同去重（`_status_from_result` / `root≡login_page` / `signature`×4 等） | 低 |
| **B** | **登录链 `/im` 三份合一** + 统一「遇滑块即停 + 留痕」+ 并掉 `order_detail_fetcher` 的滑块处理 | 中 |
| **C** | **第 4 节的凭证新鲜度修复**（订单抓取改用 DB 最新凭证；写回后同步内存面） | **中高（登录链核心）** |
| **D** | 同步/异步 orchestrator 双份合一 | 已查证：不合并（见文末 D 结论） |
| **E** | 死代码 5 个删除 | 低 |
| **F** | 3 组同名改名（只改名、不动路由） | 零 |
| **G** | `reply_server` CRUD 提取公共部分 | 低优先（量大收益中） |

**不动的**：`tools/*.py` 内的 `call()` 重复（独立脚本，合并反增耦合）；FastAPI 同名不同路由（**改名可、合并不可**）。

## 6. ★ 观测盲区清单：还需要补哪些 DEBUG 日志（2026-10-06 排查中实测暴露）

判据：**"这个问题我能不能用现有日志判定"** —— 今天每一个答不上来的问题都在下面。

| # | 缺什么 | 现状（已核实） | 为什么必须补 |
|---|---|---|---|
| **A** | **WebSocket `close_code` / `close_reason` 全量落盘** | `XianyuAutoAsync.py:18663` **已经拿到 `self.ws` 却只判 `close_code is None`，从不记录它的值**；`:1904`/`:18642` 只做字符串匹配 `"no close frame received or sent"` | **"被踢/被顶号"唯一的一手依据**。今天用户问"是不是被踢"，我只能答"无证据"——**真因是根本没记**。补后可区分：正常重连 / 服务端主动断开 / 顶号（code+reason 不同） |
| **B** | **平台原始返回体** | token 刷新响应只在 `:8851`/`:9018`/`:9082` 被 `json.dumps` 存进 error_message 或局部变量；滑块侧只有**关键词匹配**（`检测到需要滑块验证的关键词: FAIL_SYS_USER_VALIDATE`） | "自动滑块为什么一直失败"**结构上答不了**。handoff 已记：`fail_code` 不是原因码（200 条失败 / 181 种码）。必须落**完整 ret + 正文**（脱敏后）才能做归因 |
| **C** | **四条链路就绪的输入时间戳** | 面板 `0/4` 来自 `reply_server.py:3701-3763` 的 `ws_ready`/`session_ready`/`token_ready`/`message_stream_ready` 窗口判定，但**各窗口的输入时间戳与阈值没落盘** | 面板显示"未就绪"时，能立刻知道**差的是哪一项、差多少秒**，而不是靠翻七八条日志反推 |
| **D** | **滑块交互的平台回执** | 拖动后只记"处理N次仍失败" | 与 B 同源：需要平台**对这一次拖动**返回了什么（错误码/文案），否则"参数怎么调"永远是盲调（handoff §11.4-1 明确禁止拍脑袋调参） |
| **E** | **退避计算的输入** | 只打结果（`将在 599 秒后重试`） | 无法判定退避是否按预期分支计算（今天多次需要反推"为什么这次是 599 秒"） |

**已经补好的（对照）**：
- 谁关了页面 → `★ 滑块页面 close 事件` + `close_browser 被调用 [page id/ctx id]`（2026-10-06 已加，16:13 实测指名成功）
- 用的是新凭证还是旧的 → `x5sec` 指纹三处对表（`e346e82`，16:13 实测一致 ⇒ 证伪"拿旧凭证"假设）
- 第二次开浏览器是谁 → DEBUG sink 放行 9 个登录模块（`5b37b42`）

**建议顺序**：**A + B** 优先（各一处、纯日志、零行为变更，却直接决定"被踢"与"为什么失败"两个核心问题能不能答）；C/D/E 次之。

### 6.1 各项收口情况（2026-10-06 续轮）

| # | 状态 | 证据 |
|---|---|---|
| A | 已补 | `★ WebSocket 关闭帧: close_code=… close_reason=…`（`XianyuAutoAsync.py` ~18676） |
| B | 已补 | `★ 触发风控的原始响应体`（~9113），2026-10-06 17:56:13 实测命中 |
| C | 已补 | `【链路就绪】`（`reply_server.py`，17:32:49 实测命中） |
| **D** | **经查证：无需再补**（见下） | 平台回执已在既有链路里落盘 |
| E | 已补 | `★ 退避计算输入`（两处调用点，17:55:12 实测命中） |

**D 的查证链（静态可验，逐跳有行号）**：
1. 平台回执被采集：`kernel/slider_stealth.py:2620-2623` 取 `ncFailCode`，写入 `self.last_verification_feedback`
   （含 message / fail_code / dom_error_text / source）；
2. 并入轨迹结果：`:1845-1855` 的 `current_trajectory_data[verification_result][feedback]`；
3. 派生成失败文案：`:1526-1532` ⇒ `last_slider_result_message`；
4. 落进风控日志：`XianyuAutoAsync.py:8791-8793` 把 `last_slider_result_message` 写进
   `processing_result` / `error_message`。

⇒ **平台对这一次拖动返回了什么，现在是可查的**（风控日志 + 轨迹 verification_result.feedback），
§6-D 原描述的现状（拖动后只记「处理N次仍失败」）**已不成立**。故不新增日志。

## 9. 计划⑤ 核实结果（2026-10-06 续轮 3）

### 9.1 生产实际走的轨迹分支 —— **有数据，不是推断**

数据源：`trajectory_history/strategy_stats.json`（NAS 落盘，2026-10-06 读取）

```
attempt_1_ultra_fast_optimized: total 260  success 0  fail 260
attempt_2_ultra_fast_optimized: total   4  success 0  fail   4
attempt_3_ultra_fast_optimized: total   4  success 0  fail   4
其余所有分支（attempt_1_default / _2_cautious / _3_fast / _3_slow 等）: total 全为 0
```

⇒ **生产只走 `*_ultra_fast_optimized` 这一条分支**，累计 **268 次尝试、0 成功**。
而 `言情诗心_success.json` 里的成功记录**全部**是 `trigger_scene=manual_takeover`
（note 为 `vnc_manual_wait` / `manual_slider_branch`）⇒ **成功全部来自人工接管**。

**这条数据的意义**：若日后要按真人分布校正轨迹，**目标分支就是 `ultra_fast_optimized`**，
不必在其他分支上做实验（它们根本没跑过）。

### 9.2 上游三项核实

| 上游 | 内容 | 本轮结论 | 依据 |
|---|---|---|---|
| `b490495c` | 滑块递归重试不收敛 + `os.sep` 看门狗失效 | **不需跟进** | 已评估（`UPSTREAM-DELTA-2026-10-01.md:73`）：本仓无 `slider_patch.py`；重试已收敛 1..4 |
| `b82a6a0c` | 人工验证与自动滑块争抢槽位 → 前端白屏 | **本轮核实：不需照搬** | 本仓滑块管理器有**同账号互斥**（`slider_stealth.py:785/797` 的 `same_account_active is None`），单账号不会自争；多账号共 3 槽时是**显式排队 + 超时日志**（`:1305` 「等待槽位超时」），与上游「白屏」不同 |
| `362938fa` | 拖动时间轴被机器性能拉长 → deadline 驱动 + 丢点追赶 | **从未评估** ⇒ **待评估** | 该串在 `UPSTREAM-DELTA-2026-10-01.md` 里**查无此条**（只有 handoff 的三处提及） |

### 9.3 `362938fa` 适用性：初步量测（2026-10-06 续轮 4）

**取证对象**：`trajectory_history/言情诗心_failure.json` 的 **200/200** 条记录，每条都带
`slide_behavior`（计划停顿参数 + 实际 `total_elapsed_time`）。

```
计划停顿合计（approach/precision 步数×停顿 + 各段 pause + server_judge_wait）: 中位 4.08s
实际总耗时（total_elapsed_time，脚本自己记的）:                      中位 6.67s
实际/计划 比值: 中位 1.44  最小 0.72  最大 3.56
比值 > 1.5 的记录: 91 / 200 = 46%
```

⇒ **本仓拖动的实际时间轴确实显著长于计划停顿**（中位 +44%，近半数超 1.5 倍）——
这与 `362938fa` 描述的现象**方向一致**。

**但必须如实区分（本轮不能下死结论）**：这个差额**同时包含**两部分 ——
1. **`mouse.move` 的固有开销**（playwright 每个 move 调用本身耗时，计划停顿里**不含**它）；
2. **机器性能导致的拉长**（`362938fa` 真正要解决的）。
现有记录里**只有总耗时、没有逐步时刻** ⇒ **两者分不开**。

**下一步（已定，成本低）**：在拖动循环里量 **每次 `mouse.move` 的调用耗时**并落盘，
即可把 (1) 与 (2) 分开：若 move 耗时稳定 ⇒ 差额是 (1)，`362938fa` **不适用**；
若 move 耗时本身波动大 / 有尖峰 ⇒ 差额是 (2)，**适用**，再谈 deadline 驱动 + 丢点追赶。

### 9.4 ① 硬拒绝判据的修正与**实证校验**（2026-10-06 续轮 6-7）

**问题**：① 的初版只判「文案含 `验证失败，点击框体重试`」；而本仓既有的硬拒绝判定
（`slider_stealth.py:1535`）要求三条同时成立（场景 = token_refresh / 该文案 / **有错误码**）。
只判文案会**把普通滑块失败也拉进账密恢复** —— 因为 `slider_stealth.py:2897` 明写
「阿里系 nocaptcha **常先落在**该文案态」⇒ 该文案在正常流程里也会出现。

**修正**（`8ace3ab`）：两处站点补上 `error:` 判定，复刻既有判据里此处可判的部分
（第 1 条按构造成立，已注释写明）。

**实证校验（200/200 条真实失败记录，`言情诗心_failure.json`）**：

```
有 feedback 的记录                : 200 / 200
  有 fail_code                    : 200
  文案含 error:                   : 200
  两者都有                        : 200
  只有 fail_code（修正后会漏判）  : 0      ← 无漏判
  文案含重试失败提示              : 200
真实格式样例: message = 验证失败，点击框体重试(error:NRuAw)   fail_code = NRuAw
```

⇒ 修正后**既不误判（普通失败不会被拉进恢复）也不漏判（error: 与 fail_code 恒同时出现）** ✓

### 9.5 ★ 计划② 的前提已过时：记录器一直在工作，真人样本已有 19 份（2026-10-06 续轮 8）

handoff §12.9-2 的原话是「manual_drags 里 manual_success 始终 0 份」。**本轮直接查目录后，
该前提不成立**：

```
manual_drags/ 文件数: 53
  按 outcome 分布: {manual_success: 1, verdict_failure: 52}      ← 不是 0 份
  含 run 的文件数: 53     run 总数: 69
  每 run 点数: 最小 15  最大 241  中位 136
  目标元素 t: nc_1_n1z（69/69，全部是滑块）
  按日期落盘: 10-04: 9   10-05: 18   10-06: 26
  run 的 auto 标志: False（真人）19   True（自动）22   无该字段 28
```

⇒ **记录器一直在正常落盘**；真人拖动样本**已确证 19 份**（另有 28 份缺 `auto` 字段，
可能来自该字段引入之前，**不计入确证真人**）。

**这意味着**：
1. 计划② 的字面目标（「把真人拖动录下来」）**已经达成**；
2. 真正待办的是其**下游**：按这 19+ 份真人样本的分布校正生成器
   （handoff 的动机就是「合成轨迹与真人三条指标完全不重叠」）；
3. 原先要修的「manual_success 路径漏采」，因数据本就从不只经该路径落盘，**影响被高估**。

### 9.6 真人 vs 自动的拖动分布（手上有样本了，量化对比）

样本：`manual_drags/` 里 **auto=False 19 份（确证真人）** vs **auto=True 22 份（自动）** ——
**同一条采集管线**，对比最干净。

| 指标 | 真人（19） | 自动（22） | 差异 |
|---|---|---|---|
| 点数 | 中位 **30**（15–83） | 中位 **178**（123–241） | ≈**6 倍** |
| x 跨度 | 中位 265（257–610） | 中位 270.6（266–276.5） | 相当 |
| y 跨度 | 中位 3.0（**0–504.5**，方差大） | 中位 3.9（2.4–7.4，稳定） | 真人**偶尔大动作** |
| 中位 abs(dx) | **7.0**（3–20.7） | **1.5**（1.1–2.1） | ≈**4.7 倍** |
| 中位 dy | 0.0（0–18.7） | 0.1（0.1–0.1） | 真人方差大 |
| **回退步数** | 中位 **0**（0–20） | 中位 **13.5**（9–23） | 自动版**每次都回退十几步** |
| 时长 | 中位 **751 ms**（321–2144） | 中位 **4940 ms**（3843–5965） | ≈**6.6 倍** |

⇒ 与 handoff 早先记的「回退步数：合成 100% ≥4 / 真人 0/5」**完全吻合**，并给出了更细的分布。

**由数据得出的调参目标（不是拍脑袋，handoff §11.4-1 禁止拍脑袋调参）**：
1. 点数 178 → **约 30**；2. 每步位移 1.5 → **约 7 px**；
3. **取消主动回退**（或降到极低概率）；4. 总时长 4.9s → **约 0.75s**；
5. y 抖动保留**大方差**（真人 0–504 跨度 vs 自动 2.4–7.4 稳定）。

**这是行为变更（反风控核心），我不擅自改** —— 需用户拍板后再动，并走完整门禁。

**★ 更正（续轮 10）**：上一轮说「改几个常量即可」**过于乐观**，实测证据如下 ——

在 `kernel/slider_stealth.py` 里搜 `back_steps`：**全文件只有 1 处命中，而且是注释**
（`:2319`，就是 handoff 那句记录「回退步数 back_steps：合成 100% ≥4；真人 0/5」）。
⇒ **`back_steps` 不是参数**，那 13.5 步回退是**从生成器数学里涌现的**（超调 + 回正 + 抖动叠加），
**没有单一旋钮可拧**。

因此调参的实际工作量 = **读懂生成器的轨迹数学**（`_generate_*_trajectory` 一族 +
`total_steps_range` 等区间常量 + `overshoot_ratio` 族），而不是改几个数字。
已定位的可调面：
· `total_steps_range`（`:1355` 极速档为 [5,8]，但落盘 run 有 178 点 ⇒ 执行侧还有插值/分步）；
· `overshoot_ratio` 族（`:320/368/377/386`）与 `max/min_overshoot_ratio`（`:404/405`）。

### 9.7 ★ `362938fa` 裁定：**适用**（2026-10-06 重启后，102 个直接测量样本）

探针上线后第一次真实自动拖动即产出数据（DEBUG sink，19:57:54~19:57:59）：

```
mouse.move 调用耗时: 中位 30.1ms   均值 39.2ms   最小 6.7ms   最大 441.8ms
  > 50ms 的样本: 16 / 102 = 16%      > 200ms: 2      > 500ms: 0
  合计 move 耗时: 3.99s（102 次调用）
```

⇒ **每次 move 平均 39ms、最慢 442ms，一次拖动光 move 就吃掉近 4 秒**；
这与 §9.3 从历史记录量到的「实际比计划停顿长 2.6s（中位）」**同量级**。

⇒ **裁定：`362938fa` 适用。**「时间轴被拉长」不再是推断 —— 有直接测量，
且**主要由 `mouse.move` 的开销主导**（无论该开销来自 playwright 插值还是机器负载，
`deadline 驱动 + 丢点追赶` 都是对症的修法：按墙钟算目标位置、把已过期的点丢掉）。

**仍未做**：把该修法**实现**（属行为变更，需用户拍板）。

**② 的状态（同一次 DEBUG 检查）**：4 条「拖动样本落盘」全是**旧格式**
（15:28 / 16:12 / 16:50 / 17:56），本轮 19:57 的 70 秒里**没有触发 `manual_success` 采集**
⇒ ② 的定因数据**仍需一次人工拖动**（那需要真人接管，自动流程不会产生）。

**下一步若要做**：先量**执行侧**为何把 5–8 步放大成 178 点（是 `steps=` 插值还是逐点循环），
再决定改哪一层 —— 不先弄清这一层，调生成器参数可能是**拧错了旋钮**。

**未知（如实标注）**：28 份缺 `auto` 字段的样本**不能确证**是真人还是自动；
19 份确证真人样本的**时间跨度只有 10-04~10-06 三天**。

**附带发现（需修正 §9.1 的措辞）**：失败记录里的 `strategy` 字段分布与 `strategy_stats.json`
**是两套命名** —— 记录侧为 `upstream_three_phase`(118) / `learned_with_jitter`(71) /
`standard`(6) / `aggressive`(5)；统计侧为 `attempt_N_ultra_fast_optimized`。
§9.1 的结论（**只有一条分支在跑**）以统计数据为准；两份命名的对应关系**尚未核实**，
不能混用。

**未知（如实标注）**：`b82a6a0c` 的结论基于本仓机制 + 交接文档对上upstream的描述，
**未读上游实际 diff**；`362938fa` 的适用性**尚未评估**。

**未知（如实标注）**：以上是**代码链路的静态证据**；因账号停用、无可复现的滑块事件，
**尚未**在真机上读到一次真实回执。要坐实需启用账号并遇到一次滑块。

## 10. 2026-10-06 夜：根因闭环（软通过假成功）与全部实测

> 本节记录当晚从「滑块过了为什么没用」到修复验证的完整链路，供后续复盘直接引用，避免重推。

### 10.1 根因：滑块「成功」判据只问「有没有 x5」，不问「是不是新的」

证据链（每一跳都有出处）：

1. 干净上下文启动时会注入账号历史 Cookie（含 `x5sec`）⇒ **「存在 x5sec」在任何时刻都为真**
   （本仓代码自述：`kernel/slider_stealth.py:12085-12086`）；
2. `kernel/slider_orchestrator.py:113-168 validate_slider_result` **只判存在、不判新旧**：
   `if not x5_cookies: return success=False` … 否则 `return success=True`；
3. ⇒ 自动滑块的「视觉通过」一律被判成功 ⇒ 记入风控日志 `slider_captcha_success`（**假阳性**）
   ⇒ 合并的 Cookie 其实没变 ⇒ 重刷 token ⇒ 服务端拒绝
   ⇒ `FAIL_SYS_ILLEGAL_ACCESS` / `FAIL_SYS_USER_VALIDATE`。

**与实测吻合**：当日自动「成功」12 次而 token **0 成功**；而 22:33 / 23:10 两次**人工**拖动
一次即成功（真人拖动真的让平台新签发了 x5）。也解释了「浏览器能看 /im、程序仍非法请求」。

**为什么一直没发现**：同一条判据 `_has_fresh_x5_credential` 在**登录分支**
（`slider_stealth.py:12730`）早已在用、软通过也被正确拒绝，**唯独没用在 token 刷新这条滑块路径上**
—— 同一个事实、两处判据不同步。

### 10.2 修复与验证

**修复**（`fe84d40`）：在 `_handle_captcha_verification` 的 `strict_result.success` 之后复检新鲜度
（复用滑块对象上现成的 `_has_fresh_x5_credential`），条件收紧为
`success and cookies and _fresh_x5_ok`；不通过则明确日志并**落回既有失败分支**，不新增路径。

**已验证（23:09 重启后一轮）**：
- 自动滑块命中硬拒绝 ⇒ **诚实失败**，不再伪装成功；
- 转人工接管 ⇒ 成功 ⇒ `更新的cookie字段: … , x5sec, …`（**新 x5 真的签发**）⇒ 复检**通过**
  ⇒ 「修复没有误伤真成功」✓；
- `Token刷新成功` ⇒ `连接状态: connected` ⇒ 端到端通。

**尚未验证**：软通过**被拦截**那一侧（本轮走的是硬拒绝，没到 `strict_result.success`）；
①硬拒绝→账密恢复也未触发（本轮失败后转人工并成功）。

### 10.3 当晚被推翻的两个假设（如实记录）

| 假设 | 推翻依据 |
|---|---|
| 「平台把账号按住了、解不开」 | 用户**扫码一次即恢复**（20:15 → 20:16 Token刷新成功、WS 就绪） |
| 「上游有替代取 token 路径，抄它即可」 | 子代理逐行查明：**A/B 两家在 `FAIL_SYS_ILLEGAL_ACCESS` 上同样只记失败+发通知、都不重登录**；三家签名逻辑逐字相同；**没有一家处理域歧义** |

另有一次「修复理由被自己的诊断推翻」：`_m_h5_tk` 域歧义假设 —— 探针实测候选顺序为
`[.taobao.com, .tmall.com, .goofish.com]`，**goofish 本就在最后**，按「同名后写覆盖前写」
修复前也已取到 goofish ⇒ 该机理**不解释**当晚故障；那笔改动（`3a0b108` 默认按 goofish 过滤）
仍有加固价值（与 `_flatten_cookies_by_domain_preference` docstring 自述的 2026-09-13 事故口径一致），
但**不算解药**。

### 10.4 当晚实测数据（可直接复用）

- **`362938fa` 裁定：适用** —— 探针 164 个样本，`mouse.move` 中位 34.5ms / 均值 43.2ms /
  最大 605.5ms / **合计 7.08s**；而计划停顿中位仅 4.08s（200 条历史记录）⇒ 时间轴被拉长由 move 开销主导。
- **真人 vs 自动拖动分布**（同一条采集管线，19 份确证真人 vs 22 份自动）：
  点数 30 vs 178（≈6×）· 中位每步位移 7.0 vs 1.5px（≈4.7×）· **回退步数 0 vs 13.5** ·
  时长 751ms vs 4940ms（≈6.6×）· y 跨度真人方差极大（0–504）。
- **`manual_drags` 现状**：53 份 / 69 run / **19 份确证真人**（`auto=False`）⇒ handoff 的
  「manual_success 始终 0 份」是**过期现状**。
- **`_m_h5_tk` 候选**：同一次快照可同时存在 `.taobao.com` / `.tmall.com` / `.goofish.com` 三份（各 46 字符）。

### 10.5 未结项清单

| # | 事项 | 性质 |
|---|---|---|
| 1 | 软通过**拦截侧**、①硬拒绝恢复 的实战验证 | 等触发条件自然出现 |
| 2 | **② 的真正修复**：拖动样本采集时机（诊断实测 `总0`，采集时 punish 页已不在） | 离线可做 |
| 3 | **`_tb_token_` 合并后仍缺失**（23:11:07 两条 WARNING） | 待查（可能影响签名/会话） |
| 4 | `slider_captcha_success` **历史指标失真**（含软通过假阳性）⇒ 旧统计需重新解读 | 认知修正 |
| 5 | 风控日志是否仍缺行（已接「非法请求」，captcha 触发类未验证） | 离线可查 |
| 6 | `browser_args` NameError 抛出点未定位（已补 `exception=True` 待下次） | 等复现 |
| 7 | `_reload_latest_cookies_from_db` 是否覆盖新 x5（子代理标「未验证」） | 离线可查 |
| 8 | 4 处 `_m_h5_tk` 取值重复（`8186/8412/11072/18987`） | 可收归 |
| 9 | `362938fa` 的 deadline 驱动 + 丢点追赶（裁定适用，未实现） | 行为变更，需拍板 |
| 10 | 拖动生成器分布校正（需先查清「5–8 步为何放大成 178 点」） | 先调查 |
| 11 | 上游两条可借鉴未做：`token_refetch`（新鲜验证链接）、「本机滑块不处理」开关 | 可选 |
| 12 | 上游 `GuDong2003` / `zhinianboke` 已克隆到 `%TEMP%\upstream-cmp`（**工作区外**，可随时复查） | 备忘 |

### 10.6 当晚提交（均过 919 例门禁，7/7 全绿）

```
ed2af66  非法请求连续计数（只记不动作，为阈值决策留观测）
0335ae0  扫码真实 cookie 链路补完整 traceback
e179406  未定义名守卫 + 修 reply_server 调 urlparse/parse_qs 却从未导入
f358ba0  4 处签名现场报出「用哪一份 _m_h5_tk」
3a0b108  Cookie 快照默认按 goofish 域优先（域歧义加固）
cb7cef6  连续 2 次非法请求 ⇒ 写风险管理日志（补观测缺口）
fe84d40  ★ 滑块「成功」从「有 x5」收紧为「本轮新签发的 x5」（当晚根因修复）
```


## 11. 10-07 凌晨续：人工介入被无视的根因、四笔修复、以及三档硬拒绝判据的登记

> 承接 §10。本节记录 10-07 00:00–07:00 的完整复盘与修复。**用户的四次纠正全部如实收录** ——
> 它们的价值高于结论本身。

### 11.1 现象（用户原话，逐条有日志佐证）

> 「代码把我拉去过闲鱼的，然而似乎又读取到了淘宝的拒绝，**立刻**（不是离开）就关掉了；
> 然后再次拉我去过闲鱼的；这样无限重复，直到撞上了内置的限制。」
> 「我确实过了一次闲鱼的滑块（或几次），但后续闲鱼的滑块**已经不给我操作的机会了，刚出现就被关闭了**。」

### 11.2 实测时间线（00:00–03:02 全时段，逐条来自日志）

| 时段 | 滑块出现 | nc 判负 | 人工成功 | 窗口开合 | Token失败/成功 |
|---|---|---|---|---|---|
| 00:00–01:22 | 8 | 5 | 2 | 10 | 16 / 4 |
| 01:22–03:02 | 3 | 2 | 1 | 5 | — |

单次节奏（典型）：

```
00:45:54 滑块出现 → 00:46:09 nc判负 → 00:46:10 关窗      （16 秒）
01:22:43 滑块出现 → 01:22:58 nc判负 → 01:22:59「提前结束当前滑块流程」→ 01:23:00 关窗（17 秒）
01:53:17 滑块出现 → 01:53:21 nc判负 → 01:53:55 ★用户成功★ → 01:54:12 关窗
01:54:21 重试（成功后 8 秒）→ Token刷新成功 → WS connected   ← 成功后立刻重试
```

判负证据（平台自己的错误码）：

```
01:53:21 找到验证失败提示: .errloading, 文本: 验证失败，点击框体重试(error:U8Lf7)
01:53:21 换段态识别[nc_rejected_retry_state]: 当前挑战被 nc 判负、widget 落在「点击框体重试」态，轨道已消失
```

### 11.3 根因（两层，都不是"平台不放行"这么简单）

1. **平台侧**：账号被风控标记后，nc 对**新挑战直接判负**（4~17 秒，用户还没碰它）⇒ 轨道消失，
   人没有东西可拖。「刚出现就被关闭」即此。
2. **代码侧（本轮可修的）**：命中判据即**提前结束并关窗**，且该判据**不看人工是否在场** ——
   于是"人还在、窗已关"。而该文案本身是**可重试态**（页面自己写着「点击框体重试」）。

### 11.4 四笔修复（各自独立提交、各自过 919 例门禁）

| 提交 | 内容 | 性质 |
|---|---|---|
| `73fa85b` | **D 第1步**：硬拒绝判据 **5 份内联 → 1 份定义**（`slider_orchestrator.is_hard_reject_message/feedback`） | 纯重构，零行为变更 |
| `759e558` | **A**：人工接管在场（VNC 已连接或 5 分钟内连过）⇒ 硬拒绝**不提前结束** | 行为变更 |
| `e2d8e11` | **C**：人工等待退出原因不再谎报（「页面已关闭」≠「超时 1800 秒」） | 仅日志 |
| `f428af6` | **B**：人工等待改「空闲计时」收口（凭据与页面态**都**无变化满 `XY_MANUAL_IDLE_CLOSE_SECONDS`=180 才关）+ CDP 快照降频到 5 秒 | 行为变更 |

**三笔共同的一条"未验证"**：**线上真实路径未复现**（账号按用户指令停用中）⇒ 只证明代码路径与
语义正确，**不等于线上行为已验证**。

### 11.5 三档硬拒绝判据：登记（依据 = 既有文档，不是猜测）

完整性复核（§2.2）发现同族判据有三档严格度。查证后确认**是有意设计**，故**登记**而非合并：

| 档 | 判据 | 用途 | 依据 |
|---|---|---|---|
| **A 严** | 文案 + 错误码 | ⇒ 转入**账密恢复** | `HANDOFF-2026-10-02-SESSION4.md:329`「这是有意设计」 |
| **B 中** | 只有文案 | ⇒ 禁止 **DrissionPage 兜底** / 跳过二次重试 | `恢复指引.md:54`「硬拒绝/风控门控禁止 DrissionPage 兜底」 |
| **C 宽** | 任意 `fail_code` | ⇒ **30 分钟风控冷却门控** | 偏向保守（多冷却=更安全），无文档但方向一致 |

⇒ **A/B 两档已有文档背书**；**C 档暂按保守解释登记** —— 若日后确认是漂移，再收敛到同一函数。

### 11.6 本轮的四个纠正（记录我判断错误的地方，避免重蹈）

| 我的说法 | 事实 | 教训 |
|---|---|---|
| 「600 秒一轮」 | 600 秒只是**兜底计时器**；真正触发的是**事件**（VNC 接管 ⇒ 提前结束退避立即重试、滑块成功 ⇒ 8 秒后重试、token 过期 ⇒ 重型恢复） | 拿次要路径当主线 |
| 「61 次检测 ≈ 每次会话 20 次」 | 检测计数是**轮询重复计数**；真实滑块出现 11 次、窗口开合 15 次 | 量之前先确认量的是不是被问的那件事 |
| 「你被叫去过一个解决不了问题的滑块」 | 用户**确实成功过 2 次**（00:50:18、01:53:55，两次都完整恢复 token+WS）；问题是**新挑战被 nc 秒判负**、且判据不认人工在场 | 未区分"滑块在但秒失效"与"根本没有滑块"两种变体 |
| 「窗口是你离开后关的」 | 是**立刻**关的（4~17 秒），与用户是否离开无关 | 用户纠正两次才听进去 |

### 11.7 仍未结（下一棒从这里开始）

1. **端到端验证 A/B/C**：需账号恢复 + 真实滑块；恢复方式用**扫码**（今晚两次验证有效）；
   恢复前**不要让程序"试一下"** —— 每试一次都可能刷新平台标记。
2. **C 档（`slider_stealth.py:3499` 风控冷却门控）** 与 **B 档第二处（`:14479`）** 未收敛到公共函数
   （有意保留，已在 §11.5 登记）。
3. **B 的 CPU 收益未实测**：改前窗口期满载 172%；降频后需在有窗口时再量一次。
4. `_manual_login_wait`（1800 秒那条）**尚未加空闲计时** —— 目前仍可能空等（实测 02:54 空等 6.5 分钟）。
5. 平台标记**多久过期**：无证据，未知。


## 12. 10-08 凌晨：token 策略的**线上验证**（用户实测 + 日志复核）

### 12.1 结论（用户实测 + 日志双向印证）

> 用户原话：「**经运行基本验证，缺少有效 token 的当下依然在有效运行**，所以必须使用 token 时再次去申请的策略是合理的」

日志复核（2026-10-08 02:08:07，自 10-07 20:15 重启后）：

```
【链路就绪】ws=True(心跳 9s前 / 窗口 60s) | session=True(保活 603s前 / 窗口 810s)
           | token=False(刷新 21038s前 ≈ 5.8 小时) | 业务流=False
```

| 指标 | 值 |
|---|---|
| `开始处理滑块验证` | **0 次** |
| `close_browser 被调用` | **0 次** |
| 收消息 / 订单 / 发货 / 发消息 | 526 / 115 / 37 / 1 |

⇒ **token 过期 5.8 小时内，业务全部正常，且一次滑块流程都没有触发** ✓

### 12.2 机制（为什么这成立）

`token` 的唯一用途是建立 WebSocket 时 `/reg` 请求头里的鉴权字段
（`XianyuAutoAsync.py:14138-14151`）。连接建好后，收发消息、订单、发货都不再依赖它。
因此正确的策略是：**只在"确实要建/重建连接"时才去申请 token**；
连接仍在线时，续签失败只是"预防性刷新没成功"，不该惊动滑块/重启/退避。

### 12.3 落地的改动

| 提交 | 内容 |
|---|---|
| `93d3027` | WS 在线时 `_should_abort...` 之前先拦：不启动滑块，状态记为 `token_refresh_deferred_ws_alive`（并入「长等待」分支，避免掉进 60 秒兜底频繁重试） |
| `759e558` (A) | 人工在场时硬拒绝不提前结束 |
| `f428af6` / `b66ba8f` (B) | 人工等待改「空闲计时」收口，凭据与页面态都无变化满 180 秒才关 |
| `8faefc6` (A) | URL 干净 ≠ 页面正常：处罚内容在 iframe 里，不再把真实验证要求当误判丢掉 |
| `69dfb45` (B) | 取不到二维码时不再静默，发通知请人工扫码 |

### 12.4 口径（以后别再退回旧结论）

* **"能浏览聊天页" 推不出 "能签发 token"**；两者是平台按**操作类型**分别判定的 ✓
* 项目签名用的 `_m_h5_tk` 与浏览器上下文里的**是同一份**（实测前缀一致）⇒ 会话不一致的假设已被排除 ✓
* `token` 的有效期由平台决定（实测 1 小时 / 3 小时两档）⇒ **续签是必然的**，问题只在"何时去签" ✓
* **不要在 WS 在线时为了 token 去动滑块** —— 那会把一次"预防性刷新失败"升级成一次平台风控交互 ✓

