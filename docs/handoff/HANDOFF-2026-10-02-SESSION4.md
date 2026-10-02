# 交接提示词 — xianyu-auto-reply-simple（2026-10-02 第五棒 · 修「风控跳转滑块」处理）

本文件只交接**未修的部分**与新会话必须知道的坐标/坑。数字都是当时实测，以现场复跑为准。

> ★ 本棒最重要的一条：**上一棒的 §9 前提（"自动链路只打第一段，真正通过的是跳转后的阿里 baxia 那一段"）经取证不成立**，
> 已逐条订正，见 §3。本棒的改动是"判定缺陷"修复，**没有**新增拖动/点击。

## 0. 第一件事（顺序不要换）

1. 读 `docs/DESIGN-REQUIREMENTS.md` —— 唯一真源。第 0 条：结论必须指出出处，禁止猜测；第 1 条：改生产先经用户确认（只读取证不用）。
2. 读 `docs/handoff/HANDOFF-2026-10-02-SESSION4.md`（本文件）—— 先读 **§3（前提订正）** 与 **§4（判据闭合情况）**。
3. 跑门禁订基线：`& '.\tools\gate.ps1'` → 期望 **875 用例全过 · 7 项全绿**（本棒收口时的实测值）。
   ★ 若最近一笔提交只改了 `docs/`，「部署源一致」会显示 **SKIP** —— 跳过 ≠ 通过（本仓已实测过这个形态）。
4. 若报 Z: 不存在：`net use Z: \\10.0.0.1\sda1 /user:root asd12345610 /y`

## 1. 环境坐标（照抄）

| 项 | 值 |
|---|---|
| 本地仓库 | `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple`（纯本地 git，master，无 remote） |
| 本棒提交 | `4b83469`（唯一一笔代码提交：frame 判定 + 换段态 + 死选择器） |
| 上一棒提交 | `4b2b6ed`(docs) `3de289f`(baxia 探针) `7f446c3`(P2+P3) `ed2b8ad`(A4) `8d8ea5a`(尝试次数) `1c7be50`(P0) |
| ★ 运行时 | 容器仍跑**旧代码**（4b2b6ed 一代）；本棒改动已 push 到部署目录并提交，**但未重启 ⇒ 生产未生效**（重启须先经用户确认，见 §5-1） |
| 容器 | xianyu-auto-reply-simple · 2026-10-02 17:10:14 +08 重启 · healthy · host 网络 8090(面板) 8092(VNC) |
| NAS 代码 / 数据 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（→ /app）· `…-data/`（data、logs、trajectory_history） |
| 容器内路径 | `/app/data`（库/密钥）与 `/app/trajectory_history`（画像/轨迹）**是两处** |
| 本机挂载 | Z: = `\\10.0.0.1\sda1`；日志 `Z:\_NAS\_config\xianyu-auto-reply-simple-data\logs\` |
| 面板 | http://10.0.0.1:8090 · admin / asd12345610xy |
| 远端入口 | `& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd '<单行命令>' -TimeoutSec N` |

只有两条命令要记：

    & '.\tools\push.ps1' -Files @('kernel/slider_stealth.py','tests/test_xxx.py')   # ★ [string[]]，必须数组
    & '.\tools\gate.ps1'                                                            # 跑在部署目录的代码上

铁律：改了「用例会读到的文件」必须先 push 再 gate；门禁与容器重启不可并行；测试数据一律 `TEST-` 前缀、跑完 `tools/check_residue.py` 必须 `{}`；临时探针写容器 `/tmp`。

## 2. 本棒做了什么（1 笔代码提交 + 1 笔文档）

| commit | 内容 |
|---|---|
| `4b83469` | ① `check_page_changed(target_frame=None)` 由「恒看顶层页面」改为**按滑块所在的框**判定，新增 `_read_judge_identity`（Playwright 的 Frame 没有 `title()`，退回 `evaluate("document.title")`）；② 新增 `_classify_slider_stage_state` / `_attach_stage_state`（**只观测**：不点、不拖、不改判定），把「nc 判负后的重试态」与「baxia 弹窗在场」挂进 `last_verification_feedback`，随 `_analyze_failure` → `failure.json` 落盘；③ `kernel/slider_fallback.py` 重试选择器订正（真实 DOM 的 id 带反引号，精确 id 选择器是死选择器）；④ 新增 `tests/test_slider_stage_transition.py` 16 条（阳性/阴性对照 + AST 结构守卫） |

生产实证（可复现）：

* 假成功现场：`logs/xianyu_2026-10-02.log` 16:57:53.709 原文「当前页面标题: 聊天_闲鱼 / 当前页面URL: https://www.goofish.com/im / 页面已脱离验证链路，判定验证成功」——而惩罚页仍在该 frame 里。
* baxia 形态：`logs/slider_debug/言情诗心_failure__已知Frame_keyword_20261002_070043_878220.html`（291,818 B）含 `<div class=" baxia-dialog auto " style="display: block;">` 与 `<iframe id="baxia-dialog-content" src="…/punish?…&x5step=2&action=captcha&pureCaptcha=">`。
* 失败态 DOM：`言情诗心_run_failed_20261002_171049_088396.html` 原文 `<div id="`nc_1_refresh1`" class="errloading">验证失败，点击框体重试(error:WxHxZ2)</div>`（**id 带反引号**），且 `#nc_1_n1t` 计数为 0。
* 门禁：875 用例 / 7 项全绿（859 → 875，模块 83 → 84）；跑完生产 trajectory mtime 未变（隔离生效）。

红线遵守：未放开每轮 1 次的收敛（`XY_SLIDER_LOW_SUCCESS_MAX_RETRIES`）；探针仍只取证、不影响 `_page_has_slider` 返回值；未新增任何拖动或点击行为。

## 3. ★ 对上一棒 §9 前提的订正（逐条给出处）

1. 【订正】"#baxia-dialog-content 是独立的阿里第二段" —— **不成立**。它是 `www.goofish.com/im` 顶层页面上的一个 `<iframe>`，src 就是**同一条** punish 链接；里面还是同一个 nc 滑块。41 份 HTML 快照含该弹窗 DOM（`grep baxia-dialog-content` 命中 41 份，其中 24 份是 BIG≈291 KB 的 goofish 聊天页）。
2. 【订正】"自动链路只碰第一段（103/103 全在 goofish 域）" —— **域不是判据**：弹窗 iframe 的 src 也在 goofish 域。自动 token_refresh 链路**本就直达惩罚页**：当天 24/24 次 `run: 导航到URL` 都带 `x5step=2&action=captcha`（17:10:29 那次即 17:10:36 在 **Frame 0 主页面** 找到 `#nc_1_n1z`/`#nc_1_n1t` 并拖动）。
3. 【订正】"闲鱼滑块 vs 阿里滑块是两种东西" —— 惩罚页加载的就是**阿里 NoCaptcha**：`cf.aliyun.com/nocaptcha/initialize.jsonp`、`g.alicdn.com/AWSC/nc/1.97.2/nc.js`、`o.alicdn.com/seclab/f/index1.js`。用户口述的"跳到阿里滑块才过"很可能对应**两条流程的切换**（面板刷新的密码登录流程：goofish /im + baxia 弹窗 → token_refresh 流程：顶层直达惩罚页），而不是同一流程里的两个验证段。**此为推测，需现场复核**。
4. 【新增】真正卡住自动链路的是**首次拖动本身**，不是缺少第二段处理：`strategy_stats` 里 `attempt_1` 累计 **187 次 / 成功 0**；`failure.json` 200 条失败里 `final_left_px` 全为 258.0。
5. 【★ 本棒自订正，2026-10-02 17:40】`_probe_baxia_stage` **并非结构性不可达** —— 本文件初稿写"自动链路从不调用 `_page_has_slider`"，**该说法是错的**，已订正：
   `_page_has_slider` 的调用点里，6134/6155/6176/6190 属 `_probe_context_login_success`；它被 `_probe_context_login_during_slider`（`kernel/slider_stealth.py:6908`）调用，
   而后者又在自动链路的 `check_verification_success_fast`(:9708) 与 `solve_slider`(:10391/10426/10452) 里被调用 ⇒ **自动链路确实会走到 `_page_has_slider`**。
   探针至今 0 次命中的真因是**现场没有 `#baxia-dialog-content`**（自动链路顶层直达惩罚页；弹窗只出现在 goofish /im 上），不是路径不通。
   ⇒ 人工面板刷新仍是**最快**的取证方式（§5-2），但不要假定自动链路永远抓不到。
6. 【新增·2026-10-02 17:33 用户亲自 VNC 介入的实测】这是一次**跑在自动链路同一条路上**的人工成功（`_handle_captcha_verification` → `XianyuSliderStealth.run()`，VNC 在场 ⇒ 人工接管），过程原文：
   ```
17:33:04.945 在 Frame 0 快速找到完整滑块组合（#nc_1_n1z + #nc_1_n1t）→ 进入人工滑块模式
17:33:08.807 主页面可见文案包含失败短语: 验证失败，点击框体重试     ← 至少一次被判负
17:33:13.421 已知Frame可见文案包含失败短语: 验证失败，点击框体重试
17:33:18.113 未找到验证失败提示，可能验证成功了
17:33:18.727 当前页面标题: 验证码拦截 → 页面标题仍像验证页，暂不判定成功
17:33:25.487 ✓ 滑块容器已消失，验证成功 → 人工滑块验证成功
17:33:39     顶层页面已跳到 https://www.taobao.com/
17:33:42     取到 65 个 cookie，x5sec 为**新值**、x5sectag=280060
17:33:54     Token刷新成功 → 17:33:56 WebSocket 重连成功 → 收到消息
   ```
   ⇒ 两条硬结论：
   **(a)** 在本账上「挑战被判负 → widget 落进『点击框体重试』态 → 重新出题 → 再拖才通过」是**真实存在的获胜序列**；
   而 `solve_slider` 里干这件事的 `click_to_reset_slider()`（:9936）**只在 `attempt > 1` 时被调用**（:10207），
   生产 `effective_max_retries()` = 1 ⇒ 自动链路**永远没有第二次出题的机会**。人工分支却可以一直重试（本次即如此）。
   **(b)** 但首次拖动也**并非必败**：16:58:31–16:58:38 那次人工是**一次过**（期间没有任何失败短语）。所以不能把"首拖必败"当定论。
   ⇒ 自动成功率的天花板由此**收敛成一个具体问题**：自动链路需要几成"失败后可重试"的空间，以及首拖为何 187/0。见 §5-3。

## 4. 验收判据逐条闭合情况（别粉饰）

| # | 上一棒定的判据 | 现状 |
|---|---|---|
| ① | 新快照证明自动链路**确实走到了第二段** | **判据本身已作废**（§3-1/3-2：不存在独立第二段）。替代判据（可机检、本棒已实装）：`failure.json` 新记录的 `verification_feedback.stage_state.kind` ∈ {`nc_rejected_retry_state`, `baxia_dialog_present`}。**重启后才会开始落盘**。 |
| ② | ≥1 次**自动**成功进 `success.json`（带真实轨迹参数） | **未达成，且本棒的改动不可能达成它** —— 首拖 187/0（§3-4）。已实测最后一次自动成功 = **2026-08-29 02:49:40**（`success.json` 第 8 条，`trigger_scene=token_refresh`，dist=258.23，steps=78，final_left_px=0）。 |
| ③ | 门禁全绿、用例只增不减、新分支有阳性+阴性 | **已达成**：875 用例 / 7 项全绿；新增 16 条（`tests/test_slider_stage_transition.py`），含 frame 判定与换段态的阳性/阴性对照。 |
| ④ | 生产验证（重启/发布先经用户确认） | **未做**：改动已 push + 提交，容器仍跑旧代码。重启须用户拍板（§5-1）。 |

## 5. 需要用户拍板

1. **是否重启容器让本棒改动生效**（`4b83469`）。收益：不再把 frame 里的"惩罚页仍在"判成验证成功（不再白烧一轮 + 一次风控暴露），失败记录开始带换段态。风险面：改了 `check_page_changed` 与失败反馈字段；主页面场景行为逐条不变（`find_slider_elements` 在主页面找到时 `_detected_slider_frame=None`，已实测）。
2. **人工触发一次取证**（本棒已请用户做，尚未执行）：保持 VNC 连接 → 面板点一次「刷新」→ 密码登录流程会调用 `_page_has_slider`，`_probe_baxia_stage` 才会落 `*_baxia_inventory_*.json`。这是唯一能产出该清单的路径（§3-5）。
3. **首拖 187/0 要不要立项**：这才是自动成功率的天花板。属"研究首拖为何被 nc 判负"，需要真机对比（人工拖动 vs 合成拖动的网络请求/时间线），**不属**本棒任务书范围。
4. **硬拒绝后要不要自动走账密恢复**：实测自动链路在滑块失败后只做 `slider_failed` 600s 退避（`XianyuAutoAsync.py:8720`），**不会**自动走 `login_with_password_playwright`（那条路只在用户手点刷新时走）。代码注释（`XianyuAutoAsync.py:9136`）说"硬拒绝时尽早交还给外层走账密恢复"，但外层没接。这是**行为变更**（会用存下来的账号密码自动登录），收益/风险都需用户判断。
5. 上游三项（`362938fa` / `b490495c` / `b82a6a0c`）仍**未实装**；`static/` 是否纳入身份扫描仍待定；账号凭据（用户已拍板仅记录风险）。

## 6. 本棒踩的坑（都实测）

1. **同一次 open 里第二次 `fh.read()` 返回空串**：结构守卫里写 `return fh.read(), ast.parse(fh.read(), rel)`，`ast.parse("")` 得到空模块 ⇒ 三条结构断言全部"找不到"（报 0 != 1）。**做法**：读一次存变量再 parse。这类错误在本机跑不出来（本机没装 playwright ⇒ 用例只能在容器里跑），所以结构断言更要写清楚前提。
2. **守卫字符串会被自己的注释命中**：死选择器守卫断言 `'"#nc_1_refresh1"' in src` 为假，而我在同文件的注释里原样写了这个选择器 ⇒ 用例当场红。**做法**：注释里描述形态（"井号+裸 id 形式"），别把被禁的字面量抄进去。
3. **断言失败会把整个源码文件打进输出**：`assertNotIn(big_string, whole_file_source)` 失败时 unittest 打印整份源码（本例 8 KB+，把工具输出刷爆）。**做法**：对长文本用 `assertTrue(x in src, msg)` 或先算布尔再断言。
4. **`run_code` 里 `tools.job_list()` 必须传参** `{}`：不传会报 `binding arguments must be lossless JSON`。
5. **`tools.edit` 与 Node `fs.writeFileSync` 混用会 FS_STALE_VERSION**：先用 Node 改了文件（改反引号），再用 edit 工具会报 "file changed since it was read"。**做法**：重读一次再 edit（本次即如此）。
6. **TS 模板串里的 `'\\u0060'`**：想写反引号却写成了"反斜杠+u0060"字面量。要用单反斜杠的 `'\u0060'`，或干脆用 `String.fromCharCode(96)` 拼接。
7. **`-Last N` 仍可能刷屏**：按时间窗捞日志要同时收窄 **函数名**（`kernel.slider_stealth`），否则 473 行匹配里 95% 是 DB SQL 噪音。
8. 生产日志 `xianyu_2026-10-02.log` 已 5.04 MB，**不要整份读**。

## 7. 定时提醒

已重建并**按 §3 订正内容**（原第 ② 条基于错误前提）：

* id：`schedule-b6c6d0de-b766-40d6-9c6b-015784bc4b9a`
* 标题：`校验自动链路是否走到第二段滑块 · 每日`（daily 10:00:00 Asia/Shanghai）
* 口径：门禁跑部署目录（先 `tools/push.ps1` 再 `tools/gate.ps1`）；测试数据 `TEST-` 前缀、`tools/check_residue.py` 必须 `{}`。

## 8. 会话自检

* 本棒会话约 1.1 MB（DSH 阈值 2 MB）。
* 本棒共跑 3 轮门禁（基线 859/6+1SKIP → 875/6+1SKIP → 875/7 全绿），每轮约 2～2.5 分钟。
* 本棒**未重启容器**：生产仍在跑 4b2b6ed 一代代码，本棒改动只在部署目录与 git 里。
