# 上游增量评估（2026-10-01）：风控 / Cookie / Token 相关修复，本仓跟进了哪些

> 方法：用只读 GitHub token 拉三个仓库的提交历史与逐提交 diff，取"新增行"与本仓
> 全部 `.py` 源码做**逐行命中比对**（命中率 + 未命中行清单），再对关键项在本仓代码里
> 定位实现点核实。凡是"本仓是否已有等价实现"的判断，都给出了文件:行号或实测输出。

## 0. 三个参照仓

| 仓库 | ★ | 最后推送 | 与本仓关系 |
|---|---|---|---|
| `zhinianboke/xianyu-auto-reply` | 7368 | 2026-09-24 | 上游根（已重构为 `common/services/…`） |
| `GuDong2003/xianyu-auto-reply-fix` | 2695 | 2026-08-22 | **本仓的直接上游**（本仓带 `7b9eabb` 的历史 bundle） |
| `23Star/xianyu-super-butler` | 1096 | 2026-09-30 | 活跃二创，滑块/风控修得最多 |

## 1. 已跟进（本仓已有等价物，或已更强）

| 上游 | 内容 | 本仓状态 |
|---|---|---|
| `GuDong2003 a1425bae` | `fix: align captcha browser fingerprint with local Edge` | **已跟进并升级**：本仓有同一函数；2026-10-01 改为单一真源 `utils/browser_identity.py`，并让**有头链路也下发 CDP Client Hints**（实测三面一致：`Chrome/147.0.7727.15` / `"Not.A/Brand";v="8", "Chromium";v="147", "Google Chrome";v="147"`） |
| `GuDong2003 b838cd1a` | `feat: gate slider verification on recent risk` | 已有等价：`kernel/slider_stealth._evaluate_slider_preflight_risk`（日志实证「人工接管模式，跳过验证前风险冷却门控」） |
| `GuDong2003 e81b8b08 / 3c9d7c77` | `fix: add manual fallback for slider verification` | 功能已有（`solve_slider` 人工等待 + VNC 接管；逐行命中 97/107）。**缺**：上游那份测试（test_manual_slider_fallback.py，本仓未带）；以及环境变量名 `XY_ENABLE_AUTO_SLIDER` / `XY_MANUAL_SLIDER_TIMEOUT`（本仓用的是 `auto_slider_enabled` 等，**开关名不兼容**，需确认是否有意为之） |

## 2. 未跟进（按可疑度排序）

> **2026-10-01 当日更新**：2.1 / 2.2 / 2.3 已按用户拍板**实装**（各自带回归，
> 见 `docs/handoff/HANDOFF-L4-POST-P7.md` §9）；下方保留当时的判断依据与证据，
> 便于回溯"为什么值得做"。仍**未跟进**的是 2.4 各项（不适用/不建议）。

### ★★ 2.1 x5「挑战标记」残留 —— 与"滑块过了仍被拒"直接对应　【已实装 2026-10-01】

- **上游证据**（`23Star f45b58fa`，含专门回归 test_captcha_challenge_cleanup.py）：
  保存 Cookie 时只新增/覆盖、从不删除，于是 `x5secdata / x5sectag / x5step` 这类
  **"这个请求还有一道验证没做完"的挑战标记**会与**通行证 `x5sec`** 并存；
  上游原话：「两者同时存在时，闲鱼会认为挑战仍未完成，继续返回 `FAIL_SYS_USER_VALIDATE`
  —— 表现为"滑块明明过了却一直用不了"」。修法：`utils/xianyu_utils.drop_stale_captcha_challenge()`
  + `CAPTCHA_CHALLENGE_COOKIES = ('x5secdata', 'x5sectag', 'x5step')`。
- **本仓现状（实测）**：
  1. 只在**扫码路径**清旧 x5（`XianyuAutoAsync.py:14905-14914`）；
  2. **滑块/刷新路径**走 `protected_merge_cookie_dicts`，实测日志明确写
     「保留旧Cookie字段 (8个): unb, …, **x5secdata**」——即**保留**挑战标记；
  3. 线上库里该账号 cookie 现在**同时存在** `x5sec` + `x5secdata` + `x5sectag`（2026-10-01 实测字段清单）。
- **判断**：与本账号"过完滑块 → token 仍 `FAIL_SYS_USER_VALIDATE` → 两轮后进 30 分钟冷却"的
  症状链高度吻合。**建议优先做**：抽纯函数 + 在"滑块取得 x5sec 后保存"这一步清挑战标记，
  并加回归（含"不得误删 x5sec"的阳性对照）。

### ★ 2.2 验证失败判据的**假阳性**　【已实装 2026-10-01】

- **上游证据**（`23Star d8e87a3d`）：`check_verification_failure` 拿**整页 HTML 源码**匹配
  「重试」「失败」这类单字词，"闲鱼自己的『哎哟喂，被挤爆啦，请稍后重试』和页面 JS 里的任意提示都会命中"；
  改法：**只在滑块组件内取可见文本**，关键词收成**完整短语**。
- **本仓现状（实测证据在自家快照里）**：`kernel/slider_stealth.py:9787-9804` 对
  `search_target.content()`（整页 HTML）做子串匹配；选择器表里含 `.captcha-tips`。
  2026-10-01 07:39 的失败快照原文：`"selector": ".captcha-tips"`，文本是
  **「亲，请拖动下方滑块完成验证…请按住滑块，拖动到最右边」**（正常操作提示）→ 却被判 `failure`；
  同一轮日志出现 **22 次**「检测到验证失败提示，验证失败」。
- **判断**：这会让"人工还没滑完/正在滑"被记成失败，进而把账号推进 30 分钟冷却。
  **建议做**（改动小、有现成阴性对照素材）。

### 2.3 反检测脚本的**有效性**（不是语法）　【已实装 2026-10-01：实测到的是"伪造核心对象"这一类，非语法错】

- **上游证据**（`23Star f45b58fa`）：注入脚本顶层重复 `const` → 解析期 SyntaxError → **一行都没执行**，
  `navigator.webdriver` 始终为 true，而 `add_init_script` 只冒 pageerror、不抛异常，日志照常打印"已注入"。
- **本仓实测（2026-10-01，容器内）**：两份脚本 `node --check` **均通过**（不是他们的语法错）。
  但对照实验（同浏览器、注入/不注入两张页）显示：
  - **有头 + lite 脚本：`navigator.webdriver` 仍为 `true`**（full 才为 false）；
  - **full 脚本运行期抛 `a.addEventListener is not a function`** → 后半段覆盖可能没生效。
- **待核实**：滑块/惩罚页实际用哪份（由 `_resolve_stealth_mode()` 决定，`init_browser:2754` 注入）。

### 2.4 其余（结构不同或不适用）

| 上游 | 内容 | 适用性判断 |
|---|---|---|
| `23Star b490495c` | 滑块递归重试不收敛 + `os.sep` 匹配导致看门狗失效 | **大概率不适用**：本仓无 `slider_patch.py`；`solve_slider` 重试已收敛到 1..4；`_force_kill_browser_process_tree` 按 pid 杀 |
| `23Star b82a6a0c` | 人工验证与自动滑块争抢 `browser_limit` 槽位 → 前端白屏 | **未核实**：本仓并发上限 3，未发现"人工进行中则暂停自动刷新"的等价开关 |
| `GuDong2003 b43156c9 + 01d5b5ac` | 地理围栏门控（默认 `api.country.is`） | **不建议照搬**：默认调用第三方出境接口，与本仓"去第三方介入"硬约束（`tests/test_no_third_party.py`）冲突；要做得换自建端点并另行拍板 |
| `zhinianboke c73ff35e / 41cc2791 / 0764f114` | 完善 token 刷新 / Token 更新后 WS 连接 / token 续期 redis 锁 | **需逐条人工比对**（上游结构已重构为 `common/services`）；redis 锁对单实例部署无意义 |

## 3. 顺手发现的非上游问题

- `kernel/slider_stealth.py` 里 **`_get_stealth_script` 定义了两份**（6708 与 7121），
  后者覆盖前者 → 前者为**死代码**（违反 `DESIGN-REQUIREMENTS` §9「同一个事实只留一处定义」）。
- 本仓"人工滑块开关"的环境变量名与上游不一致（见 1.3），跨版本迁移配置时要注意。
