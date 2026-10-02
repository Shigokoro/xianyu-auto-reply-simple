# 交接提示词 — xianyu-auto-reply-simple（2026-10-02 第三棒 · 复审收口之后）

> 写于 2026-10-02 16:0x，上一棒会话刚做完"三方独立复审 + 收口"（7 笔提交，已推送、已重启生效）。
> **本文件只交接"未修的部分"与"新会话必须知道的坐标/坑"。** 所有数字都是当时实测，不是保证 —— 以现场复跑为准。

## 0. 第一件事（顺序不要换）

1. 读 `docs/DESIGN-REQUIREMENTS.md` —— 唯一真源。第 0 条：所有结论必须能指出出处（文件:行号 / 日志原文 / SQL / 权威链接），禁止猜测；第 1 条：改生产先经用户确认（只读取证不用）。
2. 读 `docs/恢复指引.md` —— **自动/人工判定的正确流程**（本会话刚订正，见 §3 P0）。
3. 跑门禁订基线：

        & '.\tools\gate.ps1'

   期望：**815 用例全过 · 7 项全绿**（含"部署源一致"）。不是这个数就先修基线再动手。
4. 若报 `Z:` 盘不存在：

        net use Z: \\10.0.0.1\sda1 /user:root asd12345610 /y

## 1. 环境坐标（照抄，别猜）

| 项 | 值 |
|---|---|
| 本地仓库 | `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple`（纯本地 git，master，无 remote） |
| 当前 HEAD | `c773457`（工作树干净） |
| NAS 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（bind 到容器 `/app`） |
| NAS 数据目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/`（data/logs/browser_data/trajectory_history/uploads/backups/global_config.yml） |
| 本机挂载 | `Z:` = `\\10.0.0.1\sda1` → 日志在 `Z:\_NAS\_config\xianyu-auto-reply-simple-data\logs\` |
| 容器 | `xianyu-auto-reply-simple` · host 网络 **8090**(面板) / **8092**(VNC) |
| 面板 | http://10.0.0.1:8090 · admin / `asd12345610xy` |
| 远端唯一入口 | `& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd '<单行命令>' -TimeoutSec N` |

**只有两条命令需要记**：

        # 推送：逐文件 + md5 校验。★★ -Files 是 [string[]]，必须写成数组：
        & '.\tools\push.ps1' -Files @('XianyuAutoAsync.py','tests/test_xxx.py')
        #（传逗号串会得到"本地缺失"的假报错 —— 本会话踩过）

        # 门禁（跑在**部署目录**的代码上）
        & '.\tools\gate.ps1'

**铁律摘要**（完整版在 DESIGN-REQUIREMENTS）：门禁跑部署目录 ⇒ 改了"用例会读到的文件"必须先 push 再 gate；门禁与容器重启**不可并行**；测试数据一律 `TEST-` 前缀、跑完 `tools/check_residue.py` 必须 `{}`；临时探针脚本写容器 `/tmp`，**绝不能写进 `/app/data`**；改代码前先证明改的是"生效的那一份"（同名函数两份定义）。

## 2. 上一棒做了什么（7 笔，已推送 + 已重启生效）

| commit | 内容 |
|---|---|
| `7c87366` | 浏览器身份同源补齐 6 处（新增 `utils/browser_identity.apply_browser_identity`；`XianyuAutoAsync` 三处 `DEFAULT_HEADERS.copy()` 消费点 + 滑块软 Token 预检 + `XianyuApis` + 订单详情 + `build_cookies`/`qr_login_lite`）；删除 `kernel/slider_fallback.py` 里的**明文会话 Cookie**；更新日志第 8 条拆行；版本 v1.2.0 → **v1.2.1** |
| `3bc5f46` | **自动优先流程订正**（新增 `XianyuSliderStealth.manual_takeover_intended()`）；人工链路三处假信号修复；**测试污染生产数据**修复（`trajectory_dir()` + `XY_TRAJECTORY_DIR`）；SEC-2/SEC-4/U-2b/B9/B8/B6/F-4 |
| `a12b6f0` | 告警文案订正（低成功率不再宣称"转人工"） |
| `469c7e3` | 自查修复三处低级错误（B8 的 60s TTL、入口快照退化、轮次标志语义） |
| `0670aaa` | **跨线程 CDP 回归修复**（`_cdp_send_bounded` 改回同线程 + `threading.Timer` 看门狗）；SEC-2 fail-safe；SEC-4 三出口；WS 头 UA 取真源；`gen_tfstk.js` 的 UA 由 `XY_TFSTK_UA` 注入 |
| `2b800ed` | `fresh_pass_cookie` 改**差量派生**；轮次标志加时效 + 无条件清零；CDP 超时统一抛 `TimeoutError`；人工等待补基线重试 |
| `c773457` | 订正一条**过松的结构守卫**（它按"第一个匹配"取窗口，被自己的改动弄红） |

**生产实证（重启后）**：15:21:45 自动滑块真的先跑了（修复前会停在"等 VNC"）；"人工介入需先连接 VNC"在 11:56 之后 **0 次**；启动日志可见新文案"成功率过低（0/9）——仅作告警：自动链路继续尝试"。

## 3. 未修清单（按优先级）

### P0 · 滑块浏览器**画像/指纹自相矛盾**（最可能提升自动通过率，本会话只定位未修）

- **事实**：容器是 Linux，而画像池只在 `os.name=='nt'` 时过滤成 Win32（`kernel/slider_stealth.py:6645-6646`）⇒ 本账号固定 `profile_index=4 = mac_chrome_120_pro`（2560×1440 / dsf 2.0 / MacIntel）；`_apply_runtime_browser_profile` 也只在 Windows 强制 `platform='Win32'`（`:2378-2380`）。
- **实测证据**：`logs/slider_debug/言情诗心_hard_block_page_20261002_142902_451396.json` → `profile_id=win_chrome_147_2560x1440`、`userAgent=Chrome/147.0.7727.15 (Windows NT 10.0; Win64; x64)`、**`platform=MacIntel`**。即同一个浏览器里 **UA 说 Windows、platform 说 Mac**。
- **旁证**：`_use_headless_stable_profile`（`:2157`）要求 `profile_id` 以 `win_chrome_147_1600x900` 开头 → 永远为假 ⇒ docker 保守 / 无头稳定两个分支**生产不可达**。
- **为什么值得先做**：200 条自动失败记录 **200/200 落点都是 `final_left_px=258.0`**、`|落点−目标| ≤ 0.5px`（机械上滑到位，判失败在 nc 侧，150 个不同 `error:XXXXXX`）。**"把滑块拖得更准"这条路已经到顶**，剩下的变量是环境指纹。
- **验收判据**：改后取一次 `slider_debug/*.json`，断言 `profile_id` / `userAgent` / `platform` **三者自洽**（Windows UA ⇒ Win32 platform ⇒ win_* 画像），并加一条结构守卫（Linux 下不得选出 mac 画像）。

### P1 · A4：x5 挑战标记清理只挂在内存入口，9 处 DB 直写路径绕过

安全复审给的清单：`utils/rate_service.py:110-115`、`reply_server.py:5485-5493`、`:4034/4065/4112/5212/6600/6718/6722`。这些路径直写 DB，不经 `_set_runtime_cookie_state`，带 `x5secdata/x5sectag` 的串会长期留库。**需要设计**（收口到写库层 or 暴露 `sanitize_cookie_string` 逐处调用）。
注：F-2 文档里"6 条路径全覆盖"的说法**不准确**，顺手订正。

### P2 · 守卫覆盖与豁免过宽（低级但会掩盖回归）

- 身份/凭据扫描只扫 `.py`（`tests/test_cookie_chain_fixes.py` 的 `iter_scan_files`）⇒ `utils/gen_tfstk.js`、`global_config.yml` 只能靠**单独用例**钉（本会话已各补一条）。
- 豁免规则过宽：`if rel == 'XianyuAutoAsync.py' and '"ua"' in line: return True` —— **任意一行**含 `"ua"` 就整行豁免；`utils/browser_identity.py` 是整文件豁免。
- 未做：扫描范围扩到 `.js/.yml/.json`（docs/ 与 tests/ 继续豁免）+ 逐条写明理由的白名单 + 阳性对照。

### P3 · 其它记账项

- CDP"慢成功被误判挂死"竞态（窗口极小）：`session.send` 恰在超时边界返回、timer 已触发 ⇒ 仍会 kill+release+抛 TimeoutError。
- `_build_headless_extra_headers`（`slider_stealth` 约 `:6824`）**无调用点**（死代码）—— 可作为 CDP 下发失败时的兜底，或删掉。
- `low_success_manual_required` 现在**只写不读**（纯告警），要么接入记账要么别留"看起来有用"的死状态。
- 上游三项**未实装**：`362938fa`（拖动时间轴被机器性能拉长 → deadline 驱动 + 丢点追赶）、`b490495c`（重试不收敛）、`b82a6a0c`（人工与自动争槽位）。评估见 `docs/handoff/UPSTREAM-DELTA-2026-10-01.md`。
- 人工成功**不写轨迹历史**（`success.json` 只记自动成功）⇒ 学习器拿不到"人怎么拖的"信号；建议给人工分支加埋点（这是唯一能拿对照的路）。

## 4. 判据仍未闭合（别粉饰）

- **自动滑块**：最后一次自动成功 = **2026-08-29 02:49**（`trajectory_history/言情诗心_success.json` mtime）；失败 200 条全部落在 258.0px；平台侧硬拒绝（`RGV587_ERROR` + hard reject 码，如 `hq2p2`）。**修复后是否变化，需要观察**。
- **"自动优先"的代价**：低成功率不再停自动链路 ⇒ **每轮都会先试自动**，会多打处罚页。如果发现处罚频次明显上升，需要一个新的闸门（例如"每小时最多 N 次自动尝试"）——**这是设计取舍，先跟用户确认**。
- **账号现状**：`reconnecting`、无 token（平台风控），每 60 秒重试鉴权；**VNC 人工是当前唯一能过滑块的路径**（12:43 实测人工成功）。
- **人工链路已修但未在"真成功"场景复测**：修后判据 = 最短驻留（`XY_MANUAL_MIN_DWELL_SECONDS`，默认 60s）+ **新通行凭据**（`tfstk`/`x5sec`/`_m_h5_tk` 值变化）。下次 VNC 人工过滑块时要盯：窗口是否**保持到你操作完**、日志是否打出"检测到验证/登录已完成（新凭据 …）"。

## 5. 本会话新踩的坑（都实测过）

1. **`push.ps1 -Files` 是 `[string[]]`**：必须 `@('a','b')`；传逗号串 = 全部报"本地缺失"。
2. **别把内容放进 TS 模板串时带反引号**（本会话踩 3 次，报错是莫名其妙的 `Expected ',', got 'if'`）；同理 **f-string 里别用 ASCII 双引号**（`f"…"新凭据"…"` 直接 SyntaxError，用「」）。
3. **`edit` 锚点必须唯一**：**缩进是子串**（12 空格的行包含 8 空格的锚点），要用"两行锚点"或加前后文；`replace_all` 只在多处替换完全相同时用。
4. **`edit` 前必须先 `read` 该文件**（按文件粒度，读片段即可）；`.trim()` 会吃掉插入块的**首行缩进** → IndentationError。
5. **`read` 工具对 >50KB 文件只返回前缀**却报告完整行数 ⇒ 大文件用 PowerShell `Get-Content -Tail` / `Select-String`，或显式给 `offset`。
6. **结构守卫别按"第一个匹配"取窗口** —— 同名标识符在文件里会出现多次（置位/消费/清零），窗口法会随代码演进**悄悄取错**（本会话因此把门禁弄红一次）。
7. **门禁会写生产 `trajectory_history`**（已修：`trajectory_dir()` + gate.ps1 的 `-e XY_TRAJECTORY_DIR=/tmp/…`）。验证方法：跑完门禁后生产 stats 文件 mtime **不应变化**。
8. **容器没装 `xdotool`/`vncviewer`** ⇒ 无法程序化"代拖"滑块；`is_vnc_client_connected()` 的判据 = `/proc/net/tcp[6]` 里 **8092 ESTABLISHED**（`kernel/slider_stealth.py:970-996`）。
9. **面板滑块统计的参数是 `range_key`**（不是 `range`），否则永远返回 all；`recent_success/recent_failure` 是 **UTC 原文**（北京时间要 +8）。
10. **凭据泄露不是代码能修的**：`kernel/slider_fallback.py` 的明文会话 Cookie 已从工作树删除，但 **git 历史里仍在** ⇒ 该账号凭据应按"已泄露"处置（重新登录/改密），**需要用户拍板**。

## 6. 专家 / 工具可用性

- 专家团 `team-technical`（架构/安全/验收，native 模式）**实测可用且有效**：本会话用它做独立复审，抓到"跨线程 CDP"这种我自己看不见的回归。入口：`get_expert_team('team-technical')` → `summon_expert_team(...)`；派工后必须 `wait_agent`（native 模式下返回的只是启动确认）。
  **注意**：成员结论是**材料不是判决** —— 本会话逐条复核后，有一半成立、有一条（他们的"信息不足"假设）被生产日志推翻。派工时把"基线 commit"写进去，否则他们会按移动中的 HEAD 出结论。
- 委托式取证很好用：本会话派一个 subagent 做"滑块失败全量取证"（200 条 failure.json 统计 + 日志事件级复核 + 上游 GitHub 只读查询），产出直接支撑了"机械到位、平台侧判失败"的结论。

## 7. 需要用户拍板的事（新会话开工前先问）

1. **P0 滑块画像/指纹**改不改（会换掉滑块浏览器画像；这是目前最可能提升通过率的方向）。
2. **账号凭据按"已泄露"重新登录/改密**（git 历史里有明文会话 Cookie）。
3. **"自动优先"的代价**：每轮先试自动会多打处罚页 —— 要不要加"每小时最多 N 次自动尝试"的闸门。
4. 人工窗口 `XY_MANUAL_LOGIN_TIMEOUT`（默认 1800s）是否过长。

## 8. 会话自检

上一棒会话日志已很大（多轮审查 + 6 次门禁）。新会话**不要整份读大日志**（`xianyu_2026-10-02.log` 已 4.6MB），按 §0 先跑门禁，再按需 `Select-String` 检索 + `-Tail`。
