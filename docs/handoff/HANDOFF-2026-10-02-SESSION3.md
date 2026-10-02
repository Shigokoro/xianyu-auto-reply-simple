# 交接提示词 — xianyu-auto-reply-simple（2026-10-02 第四棒 · P0 / A4 / 尝试次数自适应 / P2 / P3 之后）

本文件只交接**未修的部分**与新会话必须知道的坐标/坑。数字都是当时实测，以现场复跑为准。

## 0. 第一件事（顺序不要换）

1. 读 `docs/DESIGN-REQUIREMENTS.md` —— 唯一真源。第 0 条：结论必须能指出出处，禁止猜测；第 1 条：改生产先经用户确认（只读取证不用）。
2. ★ **本次任务（用户 2026-10-02 直接指派）：修复自动逻辑对「风控跳转滑块」的处理** ——
   完整定义、判据与验收见 **§9**。先读 §9，再决定第一步做什么。
3. ★ **重建每日提醒**（本棒那条是挂在上一个会话上的，用户已要求迁移）—— 完整内容见 **§10**，
   用 `schedule_create`（daily 10:00 Asia/Shanghai）重建，并在判据闭合后自行删除。
4. 读 `docs/恢复指引.md` —— 自动/人工判定的正确流程。
5. 跑门禁订基线：`& '.\tools\gate.ps1'` → 期望 **859 用例全过 · 7 项全绿**。
   ★ 若最近一笔提交只改了 `docs/`，「部署源一致」会显示 **SKIP** —— 跳过 ≠ 通过（本棒实测过这个形态，见 §5-7）。不是 850/7 就先修基线。
6. 若报 Z: 不存在：`net use Z: \\10.0.0.1\sda1 /user:root asd12345610 /y`

## 1. 环境坐标（照抄）

| 项 | 值 |
|---|---|
| 本地仓库 | `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple`（纯本地 git，master，无 remote） |
| 本棒提交 | `1c7be50`(P0) · `8d8ea5a`(尝试次数自适应) · `ed2b8ad`(A4) · `7f446c3`(P2+P3) · 本文件所在 docs 提交 |
| 运行时 | `7f446c3`；容器 2026-10-02 **16:41:26 +08** 重启（本棒第 4 次），healthy、/health 200、Traceback 0 |
| NAS 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（bind 到容器 /app） |
| NAS 数据目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/` |
| 容器内路径 | `/app/data`（库/密钥）与 `/app/trajectory_history`（画像与轨迹）**是两处**，别混（§5-3） |
| 本机挂载 | Z: = `\\10.0.0.1\sda1` → 日志 `Z:\_NAS\_config\xianyu-auto-reply-simple-data\logs\` |
| 容器 | xianyu-auto-reply-simple · host 网络 8090(面板) / 8092(VNC) |
| 面板 | http://10.0.0.1:8090 · admin / asd12345610xy |
| 远端唯一入口 | `& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd '<单行命令>' -TimeoutSec N`（远端命令只用单引号；PS 侧用双引号包，内层单引号） |

只有两条命令需要记：

```powershell
# 推送（逐文件 + md5）。★ -Files 是 [string[]]，必须写成数组
& '.\tools\push.ps1' -Files @('XianyuAutoAsync.py','tests/test_xxx.py')
# 门禁（跑在**部署目录**的代码上）
& '.\tools\gate.ps1'
```

铁律（沿用 + 本棒补两条）：门禁跑部署目录 ⇒ 改了「用例会读到的文件」必须先 push 再 gate；门禁与容器重启不可并行；测试数据一律 TEST- 前缀、跑完 `tools/check_residue.py` 必须 `{}`；临时探针写容器 /tmp，绝不写进 `/app/data` 或 `/app/trajectory_history`；**探针要么只读、要么显式把 XY_TRAJECTORY_DIR 指到 /tmp**（否则会把生产画像文件重写掉）。

## 2. 本棒做了什么（4 笔代码 + 1 笔文档，已推送 + 已重启生效）

| commit | 内容 |
|---|---|
| `1c7be50` | **P0 滑块画像自相矛盾收口**：画像池改按**对外呈现的平台**过滤（新增 `utils/browser_identity.pool_platform_tag()`），`_apply_runtime_browser_profile` 不再按宿主 OS 分支、无条件按真源落 platform，并加运行时矛盾日志（`detect_identity_conflict()`）；守卫 = 画像池下标 0..5 全覆盖的行为级用例 + AST 精确断言 + 阳性/阴性对照 |
| `8d8ea5a` | **尝试次数按成功率自适应**（用户指板）：成功率过低时每轮自动尝试 3 → 1 次（`XY_SLIDER_LOW_SUCCESS_MAX_RETRIES`，默认 1）；判定收口到 `_low_success_verdict()`（原先内联在 `__init__`、结果只写不读），`solve_slider` 的唯一收口点改走 `effective_max_retries()`；只降次数、不停链路 |
| `ed2b8ad` | **A4 收口**：x5 挑战标记清理下沉到**写库层**——`services/captcha_cookies.drop_challenge_when_fresh_pass()` 成为差量规则唯一实现，`db_manager.save_cookie` / `update_cookie_account_info` 落库前调用 `_clean_challenge_before_write()`；覆盖 reply_server 9 处直写 + utils/* 若干处 |
| `7f446c3` | **P2 守卫扩面**：身份扫描 `.py` → `.py/.js/.yml/.yaml/.json`，豁免改为逐条理由白名单（每条须被真实命中），真源模块不再整文件豁免（只豁免 AST 认定的文档行），钉钉 ua 豁免收紧为须含 `DingTalk`；**P3**：CDP 慢成功宽限（`XY_CDP_TIMEOUT_GRACE_SECONDS`，默认 2s）、删除零调用点的 `_build_headless_extra_headers`、三处人工成功点写 `manual_takeover` 对照记录（自动口径一律排除） |

生产实证（每条都能复现）：

* **P0**：修前快照 `logs/slider_debug/言情诗心_hard_block_page_20261002_142902_451396.json` 与 15:21 的 `run_failed` 快照都是 `userAgent=…Windows NT 10.0…Chrome/147` + `platform=MacIntel` + 窗口 2560x1440（mac 画像的窗口）。修后容器内只读探针：`pool_platform_tag=Win32`、`profile_id=win_chrome_147_1920x1200`、`platform=Win32`、`device_scale_factor=1.0`、`conflict_detector=''`，持久画像自动重建为 `profile_index=2`（mod 4 = 2，与预期一致）。
* **尝试次数**：只读探针读生产历史 → `low_success_verdict=(True, 10, 0, 0.25)`、`retry_cap=1`、`effective_max_retries(3)=1`、`(4)=1`。
* **A4**：新增 10 条守卫（差量规则 4 + 临时库真实往返 4 + AST 结构 2），都在 `tests/test_services_captcha_cookies.py`；题量演进 815 → 821(P0) → 826(尝试次数) → 836(A4)。

## 3. 未修清单（按优先级）

### P2 · 守卫覆盖与豁免过宽　【本棒已完成】
已做：扫描范围 `.py` → `.py/.js/.yml/.yaml/.json`（仓库根 + 8 个源码目录）；
豁免改为 `IDENTITY_EXEMPTION_REASONS` 逐条理由白名单，并由 `test_whitelist_entries_are_all_exercised`
钉住「每条都被真实命中」（防死规则）；两处过宽豁免收紧（`utils/browser_identity.py` 由**整文件**
改为**仅文档行**、钉钉 ua 由 `'"ua"' in line` 收紧为须同时含 `DingTalk`）；补 `.js/.yml/.json` 阳性对照。
**有意未做**：`static/`（含 vendored 第三方库）与 `docs/` 不纳入扫描 —— 本棒实测 `static/` 当前 0 命中，
不纳入是选择而非遗漏（见 `iter_scan_files` 注释）。

### ★ 新增待办：baxia（阿里）阶段要不要自动处理　【证据已开抓，结论待定】
排查结论（2026-10-02 17:00，读 103 份快照 + 全天日志，commit `3de289f` 记录）：

* 自动链路的快照 **103/103 全在 goofish 域**：其中 **85 份**是「`#nocaptcha` 在、`.nc-container` 在、
  `#nc_1_n1t`（轨道）消失、文案『验证失败，点击框体重试(error:XXXX)』」⇒ **拖动被 nc 服务端判负**
  （不是没找到滑块、也不是拖歪：落点 200/200 = 258.0px）。
* 人工窗口里**真正拿到 x5sec** 的是 `#baxia-dialog-content`（阿里风控弹窗）出现之后那一下：
  16:58:04 检测到 baxia → 16:58:08「已拿到 x5sec 风控Cookie」；而 16:57:53 那次"闲鱼段成功"
  随后被系统自己判为**疑似处罚页假成功**（没拿到新通行凭据）。
* 代码侧：`#baxia-dialog-content` 只出现在 `_page_has_slider()` 的"有没有滑块"选择器列表里，
  **没有任何 baxia 专用处理**；`hasAWSC`/`hasAwscEt` 只是快照诊断字段、**全仓零消费**。
* **已开抓证据**：新增 `_probe_baxia_stage()`（commit `3de289f`，17:10 重启后生效）——命中 baxia 时留档
  `*_baxia_inventory_*.json`（选择器/iframe/文本/frame URL）+ 复用 `_save_debug_snapshot` 的截图与页面 HTML。
  节流 60s/实例；只取证、不改任何判定。**下一棒第一件事：看 slider_debug 下有没有这份清单**，
  据此决定"实装 baxia 自动处理"还是"承认该段只能人工"。

### P3 · 其它记账
1. ~~CDP「慢成功被误判挂死」~~　**【本棒已修】** 到点先给 `XY_CDP_TIMEOUT_GRACE_SECONDS`（默认 2s）宽限窗口，
   期间 send 返回即按慢成功处理（只告警、不回收浏览器/槽位）；`grace=0` 恢复旧行为（有对照用例）。
2. ~~`_build_headless_extra_headers` 死代码~~　**【本棒已删】** 全仓零调用点（AST 实测）；
   留墓碑注释 + AST 守卫防它复活成"第二处 Client Hints 下发路径"。
   **没有**改造成"CDP 失败兜底"：那是行为变更且收益未证实（要做得走 `_build_playwright_context_options` 并补对照实验）。
3. ~~人工成功不写轨迹历史~~　**【本棒已修，用户拍板方案 B】** 三处人工成功点（`solve_slider` 人工分支 /
   VNC 人工等待 / 自动失败转人工）统一写 `trigger_scene='manual_takeover'` 的对照记录（不带任何轨迹参数）；
   自动口径（自动成功率 / 学习池 / 学习压力）一律排除它，风险冷却门控**有意**保留"任何成功都算"
   （有守卫钉住这个选择）。★ 连带效应：不排除的话，人工过一次会把自动成功率顶回去、把每轮尝试次数从 1 次放回 3 次。
4. **上游三项未实装**：`362938fa` 时间轴 deadline 驱动 / `b490495c` 重试收敛 / `b82a6a0c` 人工与自动争槽位。
5. ★ **`_use_headless_stable_profile()` 的取值会因画像池变更而变（本棒订正过一次说法）**：
   判据 = `self.headless` 且 `profile_id` 以 `win_chrome_147_1600x900` 开头；影响 4 处：
   无头冷启动策略参数（`kernel/slider_stealth.py` 7641）、学习样本是否放宽（2877）、
   学习画像分组（1741）、docker 保守分支（2193 → 7514/7534/7596）。
   * **订正**：上一棒交接写它"永远为假 ⇒ 两分支生产不可达"，属**过宽** —— 旧 6 条画像池里 idx 3
     （win_chrome_118_standard, 1600x900）本来就在，**索引 3 的账号在无头下本来就可能为真**；
     本账号（旧 idx 4 = mac 2560x1440）才是一直为假，不能推广到所有账号。
   * P0 修复后池变 4 条：旧索引 4/5 的账号按 mod 4 重算 ⇒ 取值**可能发生变化**。
   * 但 `_should_prefer_docker_conservative_profile` 在本容器**仍不可达**：它还要求
     `local_browser_info.source == 'project_playwright_cache'` 或 `.version` 或 `executable_path`，
     而容器里三者皆空（无本机浏览器、未设 `XY_SLIDER_BROWSER_PATH`；`DOCKER_ENV=true` 确实成立）。
   * 生产当前是有头（`headless = not show_browser`；本账号 show_browser=True）⇒ 不受影响，
     但**改无头账号前**要先确认 7641 那条无头冷启动策略是否是想要的。

## 4. 判据仍未闭合（别粉饰）

* **指纹自洽：已闭合（生产实证，2026-10-02 16:38）**。P0 生效（16:26:40 重启）后首次自动尝试留下快照
  `logs/slider_debug/言情诗心_run_failed_20261002_163817_283178.json`：
  `profile_id=win_chrome_147_1920x1200`、`userAgent=…Windows NT 10.0…Chrome/147.0.7727.15…`、`platform=Win32`
  —— 三者自洽（对照：修前 14:29 / 15:21 两份是 UA=Windows + platform=MacIntel + 窗口 2560x1440）。
  身份文件也已在生产重建：`trajectory_history/言情诗心_browser_profile.json` → `profile_index=2`（16:37:53）。
* **自动通过率：仍未证实**。上条那次自动尝试（16:38）**仍失败**：`fail_code=dFA4b2`。最后一次自动成功仍是
  2026-08-29 02:49:40；200 条失败 `final_left_px` 200/200=258.0、失败码 151 种（含 HQ2p2）。
* ★ **「账号仍在处罚期」的说法已订正（16:59 实证）**：16:58:08 面板密码登录成功（64 个 Cookie 字段）→
  16:58:59 滑块成功 → **16:59:06 Token 刷新成功** → 16:59:26 / 16:59:41 收到 WS 消息。
  ⇒ **账号本身能被平台接受**，卡住的是**自动链路**（自动过一次失败一次、人工做完就通）。
  不要把"无 token"归因为"账号被处罚、需要养号"；`docs/恢复指引.md` 里的养号建议只在**人工也过不去**时才适用。
* **人工链路已在真成功场景复测通过**：16:58 那次拿到新凭据并成功取到 token（判据 = 最短驻留 + 新通行凭据）。
* **尝试次数收敛：已在生产生效**。16:37:53 日志原文：「近期自动滑块成功率过低（成功 0/10，阈值 25%）……
  每轮尝试次数收敛到 1 次」。
* **账号凭据**：明文会话 Cookie 仍在 git 历史（工作树那份已在 `7c87366` 删除；仓库无 remote ⇒ 泄露面目前仅本机磁盘）。**用户 2026-10-02 拍板：暂不处理，仅记录风险**。
* **「自动优先」的代价**：尝试次数已按成功率收敛（3 → 1），但**处罚页命中频次**未复测（账号当前拿不到 token，样本会失真）。

## 5. 本棒新踩的坑（都实测）

1. **结构守卫别断言「恰好一处」**：P0 我写「画像池过滤恰好一处」的守卫时，自己的实现有两处（主过滤 + Win32 兜底）⇒ 门禁当场红。改为「至少一处来自真源 + 任何一处都不得依赖 os.name」，且用 **AST 精确取**（不按文本窗口）。数量断言必须与实现对照过再写。
2. **对既有语义的期望值要先读实现**：`effective_max_retries(0)` 我按「只试 1 次」写用例，实际沿用旧语义 `int(max_retries or 3)` = 3 ⇒ 用例红（代码对、断言错）。两处红都是**我的断言**错，不是生产代码错——这正是守卫该有的样子。
3. **容器内轨迹目录是 `/app/trajectory_history`**，不是 `/app/data/trajectory_history`：探针写错路径 → 读到 `(0,0)` 的假结果。**先确认测得对不对，再下结论**（工作区 AGENTS §2）。
4. **`ssh_put.py` 必须用 `python ssh_put.py ...` 调用**：写成 `& '...\ssh_put.py'` 会报 `Cannot run a document in the middle of a pipeline`，而**容器里仍是上一次的探针文件** ⇒ 你会看到上一次的结果（很隐蔽，本棒中招一次）。上传后先确认文件大小/mtime 再跑。
5. **commit message 别用 `Out-File -Encoding utf8`**：PS 5.1 会写 BOM，subject 首字节变 `EF BB BF`。用 `[IO.File]::WriteAllText($path, $msg, (New-Object System.Text.UTF8Encoding($false)))`。
6. **`run_code` 里 ask_user_question 有 120s 默认期限**：问题还没答完程序就被判超时（我第一轮就踩了）。问复杂问题时**显式传 `timeoutMs`**（最大 600000）。
7. **门禁跑完生产 trajectory 的 mtime 不应变化**（本棒复验：未变，隔离生效）。另外「部署源一致」在 docs-only 提交上显示 SKIP —— **跳过 ≠ 通过**。
8. **改 `_cdp_send_bounded` 这类方法前先看用例怎么调它**：既有 3 条用例用**鸭子类型 stub** 当 `self`
   （不继承本类），我加 `self._cdp_timeout_grace_seconds()` 当场把 5 条用例打成 AttributeError。
   做法：取不到就退回默认值（`getattr(self, ..., None)`），别让新依赖把老契约打断。
9. **给扫描器加 `ast.parse` 会放出既有告警**：`conn/locks.py`、`conn/session.py` 的文档里写着
   `\``（转义无效），直接 parse 会把 DeprecationWarning 刷进门禁输出。做法：就地
   `warnings.catch_warnings()` 静音（与判定无关），别去改那两个文件的内容。
10. **同一段日志文案会出现多次，锚点必须带上下文**：`人工滑块验证成功` 在文件里有两处（两个不同缩进的
    人工成功点），只拿这一行做 edit 锚点会命中错误位置。

## 6. 专家 / 工具可用性

* 专家团 `team-technical`（native 模式）：上一棒实测有效；入口 `get_expert_team('team-technical')` → `summon_expert_team(...)` → **必须 wait_agent**（native 返回的只是启动确认）。派工时把"基线 commit"写进去。
* 委托式取证（subagent）适合"全量取证"类任务。
* 本棒未用专家团（改动都有 firsthand 证据），**不构成对它有效性的否证**。

## 7. 需要用户拍板的事（开工前先问）

1. **账号凭据**：已按"暂不处理、仅记录风险"记录；若改主意要重登/改密，需用户本人在手机侧操作。
2. ~~**`_use_headless_stable_profile` 变可达**后是否要显式钉住~~　**【本棒已钉住】** 可达条件写进了
   `_should_prefer_docker_conservative_profile` 的 docstring（5 条，逐条注明容器现状），
   并由 `tests/test_slider_mode_priority.py::TestHeadlessStableProfileReachability` 5 条用例钉住
   （含"容器形态下仍不可达"与"配了浏览器路径就生效"两侧对照）。
   **仍需你拍板的只剩行为取向**：将来给账号设 `show_browser=False`（无头）时，
   是否要让 `slider_stealth` 7641 那条 `headless_stable` 冷启动策略真生效。
3. **上游三项**（`362938fa` 时间轴 deadline 驱动 / `b490495c` 重试收敛 / `b82a6a0c` 人工与自动争槽位）是否实装。
4. **`static/` 是否纳入身份扫描**（当前有意排除，含 vendored 第三方库）。

## 8. 会话自检

* 本棒会话日志约 **1.6 MB**（DSH 阈值 2 MB）；生产日志已 >4.7MB（`xianyu_2026-10-02.log`），**不要整份读**，用 `Select-String` + `-Tail`。
* 本棒共跑 7 轮门禁（815 → 821 红 → 821 绿 → 826 → 836 → 845 → 850 用例），每轮约 2 分钟；改动前先想清楚要跑哪几轮。
* 最后一轮门禁（`3de289f`，859 用例 / 7 项全绿、部署源一致 PASS）之后只改过 `docs/`，运行时文件未再变动。


## 9. 本次任务（用户直接指派）：修复自动逻辑对「风控跳转滑块」的处理

### 9.1 任务一句话
自动链路目前**只会打第一段滑块**（闲鱼处罚页上的 nc 滑块），而真正让账号通过的是**第二段**
（跳转后的阿里 baxia 风控弹窗）。把自动逻辑对"跳转"这件事的处理补上。

### 9.2 已确证的事实（别重查，直接用；出处都在本仓/日志里）
1. **自动链路只碰第一段**：`logs/slider_debug` 下 103 份快照 **103/103 全在 goofish 域**
   （`h5api.m.goofish.com` / `www.goofish.com`），没有一份阿里域。
2. **第一段是墙**：其中 **85 份**是「`#nocaptcha` 在、`.nc-container` 在、`#nc_1_n1t`（轨道）消失、
   文案『验证失败，点击框体重试(error:XXXX)』」；落点 `final_left_px` **200/200 = 258.0px**（机械到位）。
   ⇒ 拖动被 **nc 服务端判负**，不是找不到滑块、不是拖歪。失败码 151 种。
3. **真正通过的是第二段**：人工窗口日志 16:58:04 检测到 `#baxia-dialog-content`（阿里风控弹窗）
   → **16:58:08**「已拿到 x5sec 风控Cookie」→ 16:58:08 密码登录成功（65 个 Cookie）→
   16:59:06 Token 刷新成功 → 收到 WS 消息。而 16:57:53 那次"闲鱼段成功"**随后被判疑似假成功**
   （没拿到新通行凭据）。
4. **用户口述（2026-10-02，本机实测之外的一手信息）**：人工介入时**多次都是闲鱼本身的滑块过不去、
   跳到阿里的滑块才通过** —— 与 2/3 一致，是重要旁证。
5. **代码现状**：`#baxia-dialog-content` 只出现在 `_page_has_slider()` 的"有没有滑块"选择器列表里，
   **无任何 baxia 专用处理**；拖动逻辑找的是 `#nc_1_n1z` / `.btn_slide` / `.sm-btn` / `.nc_scale`；
   `hasAWSC` / `hasAwscEt` 只作快照诊断字段，**全仓零消费**。

### 9.3 证据闸门（开工顺序，别跳）
1. 先看 `Z:\_NAS\_config\xianyu-auto-reply-simple-data\logs\slider_debug\` 下有没有
   `*_baxia_inventory_*.json`（探针 `_probe_baxia_stage` 自 2026-10-02 17:10 起生效，
   命中 baxia 时留档；同批还有同名 `.png`/`.html`/`.json` 现场件）。
2. **有** ⇒ 逐项读出来：`selectors`（`#baxia-dialog-content` / `#nc_1_n1z` / `#nc_1_n1t` /
   `.nc-container` / `iframe` 各自在否）、`iframes[].src`（弹窗里是否嵌了新的验证 iframe）、
   `texts`（可见文案）、`frame_url`（在哪一层 frame）。**据此决定实现路径**。
3. **没有** ⇒ 说明这段时间没出现该弹窗。可以：请用户在 VNC 前走一次人工（触发 baxia），
   或等每日提醒的窗口；**不要**在没有现场证据的情况下按"baxia 里大概也是个 nc 滑块"去实装（那就是猜，违反 §0）。

### 9.4 实现方向（按拿到证据后的形态再定，先给三个候选，别预先锁死）
* **候选 A（跳转感知）**：第一段拖动被 nc 判负后，**不重试第一段**，而是识别"跳转"信号
  （`#baxia-dialog-content` 出现 / URL 变化 / 处罚页结构变化），切到第二段继续处理；
* **候选 B（第二段直解）**：对 baxia 弹窗内的实际可拖动元素（现场件里确认）复用现有轨迹引擎；
* **候选 C（承认只能人工）**：若证据显示第二段对自动化不可解（例如必须真人交互），
  就把"第一段失败即转人工"做成正式策略并写进 `docs/恢复指引.md`，同时把自动重试降到最低。
* 无论走哪条：**先写用例（含阳性/阴性对照）再改行为**；改动必须能解释"为什么它能过而现在的代码不能"。

### 9.5 验收判据（缺一不可）
1. 有**新的** `slider_debug` 快照证明自动链路**确实走到了第二段**（例如快照/日志出现 baxia 相关
   选择器或第二段 frame 的证据），而不是仍停在第一段重试；
2. 至少一次**自动**（`trigger_scene != manual_takeover`）成功记录进入
   `trajectory_history/<账号>_success.json`，且该记录带真实轨迹参数；
3. `tools/gate.ps1` 全绿（用例数只会增不会减；新增用例必须覆盖新分支的阳性与阴性）；
4. 生产验证：`docs/DESIGN-REQUIREMENTS.md` §1 —— 重启/发布前先经用户确认。

### 9.6 已知风险与红线
* 第一段每多打一次就多一次风控暴露 ⇒ 现有"每轮 1 次"的收敛（`XY_SLIDER_LOW_SUCCESS_MAX_RETRIES`）**不要放开**；
* 别把"人工成功"算成自动成功（`trigger_scene=manual_takeover` 已被自动口径排除，别改回去）；
* 探针只取证不改判定：`_probe_baxia_stage` 失败只记 debug，**不得**影响 `_page_has_slider` 的返回值。

## 10. 定时提醒（迁移用，替换掉挂在上一个会话的那条）

用 `schedule_create`（`daily`，`time=10:00:00`，`time_zone=Asia/Shanghai`）重建，
标题：`校验自动链路是否走到第二段滑块 · 每日`，内容如下（原文照抄，id 记得改成新建返回的那个）：

```
【每日复查】① 先看 logs/slider_debug 下有没有新的 *_baxia_inventory_*.json：
   有 ⇒ 逐项读 selectors / iframes[].src / texts / frame_url，判断第二段到底是什么、能否自动化；
   无 ⇒ 如实记"未捕获该阶段"，并请用户走一次人工触发（不要推断）。
② 自动链路有没有走到第二段：新快照的 page_url/frame_url 是否已离开 goofish 域，
   或日志里是否出现 baxia 相关命中。
③ 自动通过率：trajectory_history/言情诗心_success.json 是否出现 trigger_scene != manual_takeover
   的新样本（带 distance/轨迹参数）；failure.json 新增条数与 fail_code 分布（修前 200/200 落点 258.0px）。
④ 尝试次数收敛：近 24h 自动成功率 ≥25% 时「近期自动滑块成功率过低」应消失、N 回到 3。
闭合条件（任一即删本提醒）：出现 ≥1 次自动成功；或第二段被证明不可自动化并已写进恢复指引；
或连续 3 天自动全败而人工每次都能过（结论：平台侧过不去，转策略）。
口径：门禁跑部署目录（先 tools/push.ps1 再 tools/gate.ps1）；测试数据 TEST- 前缀、tools/check_residue.py 必须 {}。
```

