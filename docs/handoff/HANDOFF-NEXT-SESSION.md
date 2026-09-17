# 交接提示词 · 闲鱼助手 L4 改造（新会话从这里开始）

> 🕓 **历史快照（写于 2026-09-16（第 46–47 轮））**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 生成时间：第 46 轮结束时　｜　**最近更新：第 47 轮（2026-09-16）收口**　｜　仓库 HEAD：见 §0 证据索引　｜　tag：`pre-L4`　｜　提交数：79
> 这份文件**本身就是给新会话的提示词**：读完即可开工，不需要回看旧对话。

---

## 0. 一句话现状

独立化改造（S0/S1）已完成；方案 C（API 层重写）做到 C3 第四刀，**契约门禁全绿**；
**B-1（Server酱³）已收口、S2 前端清理与验证已完成、S3 修了 2/3**；生产容器 `xianyu-auto-reply-fix`
由用户因**风控**停用（`Exited (137)`），L4 树尚未上线。
**行数目标（85,212 → 40,000~45,000）经三次实测确认不可达**，方案 C 在行数上是中性的（见 §6）。

> ### 第 47 轮（2026-09-16）收口 · 证据索引
>
> 当前基线：**AST 契约一致 · 运行时路由表 216/216 · 容器全量 366 用例全过 · scan_residue 为空 · 工作树干净**
> 一键复现：`& 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\gate.ps1'`（约 2 分钟，退出码 0 = 全绿）
>
> | 提交 | 内容 | 关键证据 |
> |---|---|---|
> | `13a455c` | **B-1（SC3）收口**：解除 `notification_channels.type` 的 CHECK 阻塞（新增 db_version **1.8** 重建表 + 幂等守卫）、测试通知委派给 dispatcher | 366 用例（+新增 3 例迁移回归）· 建/测/删真实链路 · 识图三张 |
> | `7ac6706` | **S2 前端清理**：app.js 热更新残留 −894 行；顺带铲掉 S0 漏网的作者侧权益远端查询（`116.196.116.76/version.php`） | 20 页巡检 0 JS 错误 · 版本徽章→更新日志弹窗可用 · `node --check` |
> | `1fb1e3f` | **S3-①**：手动刷新 vs 自动刷新**反方向**互斥（手动侧抢同一个"在飞"名额） | 12 例互斥用例（+3）· `POST /password-login` 真实响应 |
> | `7efb117` | **S3-②**：F-3 残留窗口收口——"未获落地回执"时作废**未确认过**的 cid（判据从时间改成证据） | 12 例（+7）· 真实库里正好存在 1 行这类旧数据 |
> | `69213ae` | **P7 降险**：生产形状迁移回归（带行+带绑定）+ `docs/P7-ROLLOUT-CHECKLIST.md` | test_04/05 · 生产只读探查（db_version=1.7、渠道 1 行、绑定 1 行、订单 189 行） |
> | `8d64c98` | **S2 加深**：消息过滤页真实 CRUD 全链路（走页面函数，不绕过 UI） | 新增/编辑/删除回读一致 · 识图 · 残留为空 |
> | `02026c1` | **`tools/gate.ps1`**：一键门禁（四道 + 部署源一致性 + 退出码） | 全量 366 例自测通过 · 自测当场抓到一处文档未同步 |
>
> **仍等用户拍板的三件事**（不要在未确认时自行推进）：
> 1. **C-03 另一半**（`kernel/slider_stealth.py` 的裸 daemon 线程）：(a) 改 kernel（协作式取消 + `join(timeout)`）／
>    (b) 只在调用方加超时（可能误杀"人工滑块等几分钟"的正常流程）／(c) 接受残留只记档。
>    —— 铁律是 kernel 零改动，且 Python 线程无法强杀，"取消语义"必须先定义。
> 2. **SC3 真机推送验收**：需要真实 `sctp` SendKey（+ uid）与**能出外网的环境**（测试容器无外网，连百度都超时）。
> 3. **P7 是否开跑**：清单见 `docs/P7-ROLLOUT-CHECKLIST.md`（备份 → rsync 干跑复核 → 同步 → 门禁 + 风控四项核对
>    → 启动观察 → 三级回滚）。**生产 bind-mount 至今未被改动**（容器仍 Exited(137)，生产库 mtime 未变）。
>
> **刻意延后**：`C3 第五刀`（抽手动发货路由的组级判定与文案）。它动的正是发货主链路，
> 交接文档自己写着"风险高于前四刀、抽了也不减行"——**P7 之前不动**，上线稳了再说。

---

## 1. 环境与路径

| 项 | 值 |
|---|---|
| 开发仓库（唯一真源） | `G:\AI\dsh_projectWorkArea\xianyu-l4`（git） |
| 审计工作区（计划/审计报告） | `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-audit`（`PLAN.md` / `PLAN-L4-execution.md` / `findings/00~07`） |
| 测试容器部署源（bind-mount） | `Z:\_NAS\_config\xianyu-l4`（掉盘用 `\\10.0.0.1\sda1\_NAS\_config\xianyu-l4`） |
| **生产目录（P7 之前绝对不要碰）** | `Z:\_NAS\_config\xianyu-auto-reply-fix` |
| 测试容器 | `xianyu-l4-test`，Web `http://10.0.0.1:8095`，VNC `8097`；登录 `admin` / `admin123` |
| 生产容器 | `xianyu-auto-reply-fix` —— **`Exited (137)`，用户因风控主动停用**（不是我动的） |
| 本机没有 docker | 一律经 `& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "<远端命令>"`（内部 ssh 到 10.0.0.1） |

### 常用命令

```powershell
# 跑全量用例（★ 必须用独立库副本，见 §7-5）
$mods = (Get-ChildItem tests -Filter 'test_*.py' | ForEach-Object { 'tests.' + $_.BaseName }) -join ' '
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker exec xianyu-l4-test sh -c 'cp -f /app/data/xianyu_data.db /tmp/l4-test.db'; docker exec -w /app -e DB_PATH=/tmp/l4-test.db xianyu-l4-test python3 -m unittest $mods 2>&1 | tail -4" -TimeoutSec 1500

# 契约门禁（AST，本机跑）+ 运行时路由表（容器内跑，需 fastapi）
python tools\api_contract.py check
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker exec -w /app xianyu-l4-test python3 tools/api_contract.py runtime-check 2>&1 | tail -3"

# 部署（改完仓库 → 拷到部署源 → 重启容器）
Copy-Item <文件> 'Z:\_NAS\_config\xianyu-l4\<同路径>' -Force
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-l4 && docker compose -f docker-compose-test.yml -p xianyu-l4-test restart 2>&1 | tail -1; sleep 25; docker ps --filter name=xianyu-l4-test --format '{{.Status}}'"

# WebUI 识图验证（CDP）
#   先起 headless Edge（必须放后台任务并保活，pwsh 一结束 Edge 就死）：
#   msedge --headless=new --remote-debugging-port=9222 --user-data-dir=G:\AI\dsh_projectWorkArea\_webtest\profile about:blank
#   while ($true) { Start-Sleep -Seconds 3600 }
cd G:\AI\dsh_projectWorkArea\_webtest
node l4cdp.js goto "http://10.0.0.1:8095/"      # 导航
node l4cdp.js evalfile G:\AI\dsh_projectWorkArea\_webtest\_login.js   # 登录（admin/admin123）
node l4cdp.js shot G:\AI\dsh_projectWorkArea\_webtest\l4\xxx.png       # 截图（再用 read_image 识图）

# 测试残留检查（应用库必须为空）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker exec -w /app xianyu-l4-test python3 -c 'import sys; sys.path.insert(0,"/app/tests"); from db_manager import db_manager as db; from l4_test_cleanup import scan_residue; print(scan_residue(db))'"
```

---

## 2. 铁律（违反即回滚）

1. **P7 之前绝不改动生产 bind-mount**（`Z:\_NAS\_config\xianyu-auto-reply-fix`）；只在仓库开发、只拷到 `xianyu-l4` 测试源。
2. **内核 `kernel/`（滑块）零改动** —— D1 决策：改一行都要有理由。
3. 每次改动后必须过：**契约门禁（AST + 运行时）→ 容器全量用例 → WebUI 识图/真实链路**，任何一道不过就停下修。
4. 所有测试数据一律 `TEST-` 前缀，跑完必须 `scan_residue` 为空。
5. 大文件改动优先写成**带自校验的脚本**（见 §7-7），不要手改 6 万行文件里的零散位置。

---

## 3. 已完成

### S0/S1（独立化与精简）

* **去作者品牌**：收款码 / 头像 / 赞助按钮 / 死样式 / 孤儿脚本；全仓 `qum22` 残留 = 0；
* **切断远端更新**：热更新 UI、自动检查、8 条更新路由；`auto_updater.py`(1,056) 等已删；
* **新增基础设施**：`conn/queue.py`（有界优先级队列+老化+溢出落盘）· `conn/session.py`（连接生命周期/存活策略/`LandingWaiter`）· `conn/router.py`（入站分类，已接主循环）· `conn/locks.py`（跨事件循环锁）；
* **WebUI**：20/20 页面渲染 + 多条交互链路（卡券/发货规则/账号/好评模板/黑名单/通知渠道/订单管理/设置）；
* **D4 多用户登录移除**（前后端同步，见提交 `2ea3257`）：4 条路由 + 注册页 + 登录页两个邮箱 tab + 设置页注册开关；`users` 表与登录验证码保留。

### 23 项缺陷修复（全部有回归测试）

P0 3/3、P1 16/17。重点：`F-16` 卡券确认标记 · `F-2` 落地回执 · `F-1` 单连接原则 · `F-3` 会话 ID 只信回执 ·
`F1` unknown 落库 · `F6` 退款撤销卡死 · `C-01` 人工验证阻塞连接 · `C-02` 看门狗判据反转 ·
`C-04/C-10/C-11` 队列丢弃/优先级/老化 · `C-05/C-06` 重连不清队列/心跳孤儿 · `C-07/C-08` 刷新跨实例并发。

### 方案 C（本次新增，C1→C3 四刀）

| 批次 | 内容 | 产物 |
|---|---|---|
| C1 | 统一错误出口 + 剥离 500 样板（−307 行） | `api/errors.py` · `tools/strip_500_boilerplate.py` |
| C2 | CRUD 家族工厂（通知渠道、发货规则） | `api/crud.py` · `api/routes_*.py` · `tools/migrate_family.py` |
| C3-1 | 手动发货前置判定 | `services/delivery_preflight.py`（11 例） |
| C3-2 | 响应信封与进度文案 | `services/delivery_result.py`（15 例） |
| C3-3 | 发货日志原因的写入/解析（往返测试） | `services/delivery_reason.py`（12 例） |
| C3-4 | 发货单元形状（rule_meta 14 键 + 4 种结果） | `services/delivery_unit.py`（11 例） |

---

## 4. 验证协议（四道门禁 + 两层测试）

| 门禁 | 命令 | 作用 | 现状 |
|---|---|---|---|
| AST 契约 | `python tools/api_contract.py check` | 216 条基线路由的路径/方法/鉴权/请求模型/响应键/错误码/404 文案 | ✅ 一致 |
| 运行时路由表 | 容器内 `tools/api_contract.py runtime-check` | 直接读 FastAPI 实际注册的路由（工厂生成的路由 AST 看不到） | ✅ 216/216 |
| 家族 spec 反查 | `tests/test_api_family_specs.py` | 从基线**推导**每个工厂家族应有的错误码/消息键/404 文案 | ✅ |
| 真实链路 | 浏览器带 token 打接口 | 端到端行为（含 TestClient 覆盖不到的真实装配） | ✅ |

* **容器全量：366 个用例**（39 个模块，独立库副本）——一键跑见 `tools/gate.ps1`；
* **纯函数用例 49 个**（preflight 11 + result 15 + reason 12 + unit 11）—— 本地毫秒级可跑，不需要容器；
* 委派键（`docs/api-delegated-keys.json`）：响应键搬进 `services/` 后逐键豁免，含 `provided_by` 与 `pinned_by_test`。

---

## 5. 待办（按建议优先级）

### B-1　Server酱³（SC3）通知渠道　【用户第 45 轮追加，计划已登记】

* 计划正本：`xianyu-auto-reply-audit\PLAN-L4-execution.md` 第九节；详细清单：`docs/BACKLOG.md`（B-1）；
* 接口事实（官方文档已核）：`https://<uid>.push.ft07.com/send/<sendkey>.send`，`title` / `desp` / `tags`（竖线分隔）/ `short`，SendKey **以 `sctp` 开头**，**只做 SC3 不兼容旧版 Turbo**；官方未给响应体 → 必须记录原始响应且不把 HTTP 200 当业务成功；
* 落点：`utils/notification_dispatcher.py`（`normalize_channel_type` 别名 + `_send_serverchan3_notification` + `send_channel_notification` 分支）、`notification_channels.config` 存 `uid/sendkey/tags/short`、前端通知渠道页卡片与弹窗；
* **前置条件：需要用户提供真实 SendKey 与 uid** 才能端到端验收。

> **2026-09-16 状态更新（第 47 轮）**：B-1 已实现并收口，两个阻塞都已修（① CHECK 约束走
> db_version 1.8 重建表迁移 + 幂等守卫；② `/notification-templates/test` 委派给 dispatcher）。
> 门禁：AST 一致 · 运行时 216/216 · 容器全量 **354 用例**全过 · WebUI 识图 + 真实链路（建/测/删）
> 通过 · 残留为空。**唯一未完成项**：真机推送验收 —— 测试容器没有外网（curl 连 baidu 都超时），
> 需要在有外网的环境配真实 `sctp` SendKey/uid。细节见 `docs/BACKLOG.md`（B-1 实施结果）。

### C3 第五刀（可选）

手动发货路由还剩约 400 行：发货组循环（`_build_delivery_send_groups` 之后的逐组发送、平台确认、
补完成收尾、失败恢复）。这段是 **async + 实例耦合的动作编排**：抽出去不减行、回归风险高于前四刀。
若做，先抽"组级判定与文案"这类纯的部分，并照旧走四道门禁。

### S2 完善功能与 UI

* `P5b-3`：清理 `static/js/app.js` 里热更新残留（`/api/update/check`(≈22234) · `/api/update/apply`(≈22308) · `hotUpdateBtn` · 两个 localStorage 键）—— **保留** `/api/update/restart`（本地重启系统）与 `/static/version.txt`、`/static/update_log.txt` 的本地展示；
* 剩余页面逐功能识图验证（商品发布 / 消息过滤 / 在线客服 等）。

> **2026-09-16 状态更新（第 47 轮）**：S2 第一项已完成（净 −894 行）——除点名的四项残留外，
> 还抓到 `getBenefitsInfo()` 里硬编码的 `http://116.196.116.76/version.php`（S0「切断远端」漏网）。
> 同时做了 20 个页面全量巡检（0 个 JS 错误）与商品发布/消息过滤/在线客服的识图复核。
> 门禁：AST 一致 · 运行时 216/216 · 容器全量 **354 用例**全过 · 残留为空。详见
> `docs/WEBUI-VERIFICATION.md` 第 11 轮（含「教材 6：死引用 / 死代码 / 休眠地雷 三类残留」）。

### S3 修复 bug

* `C-03` 另一半：`_run_sync_method_on_fresh_thread` 仍是裸 daemon 线程（无 timeout/join）→ 取消后线程与浏览器仍会存活；
  > **2026-09-16 状态更新（第 47 轮 · 用户授权改 kernel 后完成）**：**已修**。四处改动：
  > ① 每个 worker 登记进 `_SLIDER_WORKERS`（含起点时间，线程结束自动摘除）→ 可观测；
  > ② 超时**可选**且默认关闭（`XY_SLIDER_THREAD_TIMEOUT>0` 才启用，避免误杀"人工滑块本来就要等几分钟"）；
  > ③ 取消/超时时标记 `orphaned` + WARNING（含已运行秒数），并显式 `result_future.cancel()` 不再泄漏 pending future；
  > ④ 新增 `wait_for_slider_workers(timeout)`，已接进 `_cancel_background_tasks()` **开头**做有界等待。
  > 浏览器关闭仍由 worker 自身的 `run()` finally 负责（既有设计），本次只解决"下落不明"。
  > 回归：`tests/test_slider_worker_lifecycle.py` 9 例全过（5 源码契约 + 4 运行时，含"取消后能被有界等干净"）。
* `F-3` 残留窗口：升级前落库的错误 cid 仍可能被用（平台推来会话报文/买家消息后自愈）；
  > **2026-09-16 状态更新（第 47 轮 · S3-②）**：**已修**。判据从"时间"改成"证据"——
  > 新增 `_conversation_cid_trusted`（只由三类权威证据标记）+ `_invalidate_untrusted_conversation_cid()`：
  > 「发送未获落地回执」时，**未确认过**的 cid 立刻作废（内存 + 持久化行），已确认的保留
  > （避免回执丢帧时删好 cid → `create_chat` 另建会话，那是原病灶）。两个落地失败分支都接上了；
  > 纯图片卡券 `_probe_verifiable=False` 属"无法校验"，不作废。实测应用库里正好有 1 行旧数据
  > （`default/222 → 9988`，写入于 2026-09-15 18:07）。容器全量 **364 用例**全过。
* 手动刷新与自动刷新仍可能并发（自动侧现在只拒绝自己人）。

> **2026-09-16 状态更新（第 47 轮 · S3）**：上面这一条**已修**（提交见 `S3-①`）——
> 反方向补齐：手动侧进入保护期前先抢"自动刷新在飞"的同一个名额，抢不到就拒绝并给出原因
> （`reason=auto_refresh_inflight` → 前端提示「自动 Cookie 刷新正在进行，请等本轮刷新结束后再试」）；
> 保护期结束时归还名额（token 不匹配时 release 是 no-op）。容器全量 **357 用例**全过。
> 另两条（C-03 另一半 / F-3 残留窗口）**未动**：C-03 落在 `kernel/slider_stealth.py`
> （铁律：kernel 零改动，且 Python 线程无法强杀，"取消语义"要先定义），F-3 见 `SELF-REVIEW.md` 第四节的取舍。

### P7 上线评估

生产已停约 15 小时。上线前必须：① `robocopy` 备份现有生产树（含 `data/`）；② 保留生产 `data/` 与 `logs/`；
③ 全量用例 + 四道门禁 + WebUI 识图复核；④ 逐项核对风控相关修复（F-1 / C-07 / C-08 / C-03）。**必须用户确认后再动。**

---

## 6. 实测得到的反直觉结论（别重走弯路）

1. **行数目标不可达**：安全可删部分已见底（死代码池实测仅约 2,009 行；37 张表全部有代码引用）。
   方案 C 三次下调估计（−10,000 → −4,500~−6,500 → −700~−900），**实测为中性**：
   路由里省下的行数被新的 `api/` + `services/` 模块吃掉（每个 5 路由家族净收益 ≈ 0）。
   现状：`reply_server.py` 14,992 → 14,511（−481），但生产代码总量 79,264（C 开始时 78,770）。
2. **契约门禁只能证明"路由在"，证不了"处理器能跑"**：工厂第一版生成的路由全部 `NameError`，
   AST 门禁绿、运行时门禁 216/216 绿、280 个用例全过 —— **只有 WebUI 识图时那句红字抓到了**。
   所以"跑用例"不能替代"打开页面看一眼"。
3. **工厂化只对形状统一的家族有效**：实测 5 个"整组可套用"的家族一个都不适用（都用 `{success,…}` 或裸返回）；
   C2 的适用面就是 2 个家族 / 10 条路由。
4. **静态门禁会有"诚实误报"**：把响应体搬进 `services/` 后 AST 看不到那些键 → 用**逐键可审计的委派清单**
   （`docs/api-delegated-keys.json`，含 `provided_by` / `pinned_by_test`）而不是关掉检查。

---

## 7. 踩坑清单（省时间用）

1. **注释/文档字符串里提到旧代码 → 文本断言假失败**（本项目踩过 **4 次**）。
   断言"某写法已消失"必须先去注释：Python 先 `ast` 去 docstring 再去 `#`（**顺序反了会 `SyntaxError`**），
   HTML 去 `<!-- -->`；更稳的做法是用工具自己的检测器（例如"可安全剥离的样板数必须为 0"）。
2. **PowerShell 没有 heredoc**：`git commit -m` 多行中文会炸 → 写文件 + `git commit -F <file>`；
   `>` 重定向会写成 UTF-16 → 用 `cmd /c "..."`；复杂引号一律走 `evalfile` 而不是内联。
3. **本机没有 docker**：一律用 `rsh.ps1`。`Z:` 盘符会掉，掉了换 UNC `\\10.0.0.1\sda1\...`。
4. **`docker exec` 里 `python3 -c "..."` 的多层引号必炸** → 写脚本文件到部署树再 `python3 /app/xxx.py`。
5. **测试与运行中的服务共用 SQLite → `database is locked`**：用 `DB_PATH` 指向 `/tmp/l4-test.db` 副本（先 `cp`）。
6. **HTML 编辑必须断言 `<div>`/`</div>` 平衡**；从块自身的开标签开始走深度，不要从下一行开始（踩过：1426/1427）。
7. **代码变换工具必须自校验**：剥离工具第一版把函数体缩进打到第 0 列（`def` 只剩 docstring、逻辑变模块级语句），
   **而 `ast.parse` 依然通过** —— 是契约门禁报"响应键丢失"才查出来的。现在强制三条自校验：
   展开 `try` 后逐路由语句序列一致、函数体不得只剩 docstring、全文可解析。
8. **减行工具的身份 key 不能用 `name@行号`**（减行必然漂移，会误判"路由消失"）→ 用「方法 + 路径」。
9. **同一条语句可能有不同缩进**（本项目 `unit_results.append({...})` 有 20 格与 16 格两种）→
   字符串匹配会只改一半，**改行级改写**。
10. **`assertNotIn` 失败会把整个 haystack 打出来**（15k 行文件 = 灾难）→ 只对"路由清单"这类小集合做集合断言。
11. **WebUI 观察方法的五条教训**：先看 `disabled` 再交互；断言可见性而不是 DOM 存在；
    fetch 插桩只装一次（叠加会翻倍）；清理钩子挂模块级（`tearDownModule`）；**异步上下文里不要同步 join 线程**（会掐停心跳）。
12. 后台任务（headless Edge）必须放 `run_in_background` 并保活，否则 pwsh 一结束进程就死。

---

## 8. 关键文件索引

| 路径 | 内容 |
|---|---|
| `docs/HANDOFF.md` | 上一版交接（缺陷清单/行数/继续方式/上线回滚） |
| `docs/PLAN-C-PROGRESS.md` | **方案 C 执行记录**（每批的交付/实测收益/抓到的缺陷/门禁小结） |
| `docs/SELF-REVIEW.md` | 对抗性自审：每个修复"成立吗/打破了什么"，含残留风险 |
| `docs/BACKLOG.md` | 计划外改进（B-1 Server酱³ 详细落点与验收） |
| `docs/WEBUI-VERIFICATION.md` | WebUI 逐功能验证记录（含 D4 全记录与踩坑） |
| `docs/S1-STATUS.md` | S1 评估与**行数实况**（含方案 C 实测构成） |
| `tools/api_contract.py` | 契约门禁（snapshot/check/runtime-*）+ 委派键 |
| `tools/migrate_family.py` + `tools/plans/*.json` | 家族迁移器（后续家族只需写一份 plan） |
| `tools/family_scan.py` | 按前缀分组扫描"哪些家族能套工厂" |
| `tests/l4_test_cleanup.py` | 测试数据全表扫描与清理（`scan_residue` / `purge_all`） |
| `kernel/` · `conn/` · `services/` · `api/` | 内核（不动）· 连接层 · 支持服务 · API 层 |

---

## 9. 开工先做的三件事

1. `git log --oneline -5` 与 `git status` 确认工作树干净、HEAD 与本文一致；
2. 跑一次全量用例（§1 命令）+ `scan_residue` 确认为空 —— 这是"基线还健康"的证据；
3. 读 `docs/PLAN-C-PROGRESS.md` 最后一节，确认上一批做到哪里、遗留什么。
