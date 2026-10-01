# 交接（L4 上线后 · 2026-09-16）—— 下一个会话从这里接手

## 0. 一句话现状
项目正式名称 **`xianyu-auto-reply-simple`**；生产容器同名（host 8090/8092，数据挂生产目录零迁移），
门禁全绿；P5 已收敛（删 2 条死路由）、商品发布整块下线、C-13/C-15 接线全部落地、
B-2/B-3/B-4 三个 UI 改进完成、C3 已走 16 段、三页逐功能识图已完成。
**只剩 ⑤（账号启用 + SC3 真机推送），需要用户提供凭据/确认。**

> **📦 归档状态（2026-10-01 08:50，用户指示"暂时归档"）**
>
> 本次接手做完的四件事（**全部已提交、已推送部署目录、门禁 757 用例 7/7 全绿、容器已重启生效**）：
> ① **NAS 旧镜像清理** —— `docker image prune -f`，回收 **21.13 GB**（镜像 25→10、dangling 15→0，8 个容器全程未动）；
> ② **F10「收货后自动评价失效」** —— 近期订单巡检不再丢弃已存在订单的平台状态（并补窗口 10→30）；
> ③ **浏览器身份同源** —— 新增唯一真源 `utils/browser_identity.py`，token 请求/浏览器 UA/sec-ch-ua 三面逐字一致，
>    且 CDP Client Hints 改为**有头也下发**；
> ④ **按上游评估实装 2.1/2.2/2.3** —— x5 挑战标记清理、验证失败判据假阳性、反检测脚本伪造核心对象
>    （附 328 行被覆盖死代码的删除）。
>
> 账号当前：`connected / has_current_token=true / ws_ready=true`。
> 细节见本文件 **§7（F10）/ §8（身份同源）/ §9（2.1-2.3 与实测证据链）**，以及
> `docs/handoff/UPSTREAM-DELTA-2026-10-01.md`（上游增量评估）。
>
> **★ 下次接手第一件事**：看账号近期是否**再出现"滑块过了却拿不到 Token"的循环** ——
> 那是这几项修复的真正判据（今天 08:11 旧代码下也曾自行恢复，所以单次恢复不能算证据）。
> **未决**：2.1 目前只在"滑块成功"时清理；若要覆盖"Cookie 里长期残留 x5secdata"的场景，
> 需把清理扩到读取/刷新路径（会改生产库 Cookie，**须重新拍板**）。

## 1. 生产拓扑（别搞错）
| 项 | 值 |
|---|---|
| 容器 | `xianyu-auto-reply-simple`（host 网络 8090/8092；`Init=true`；`restart: unless-stopped`；`stop_grace_period: 20s`） |
| 镜像 | `xianyu-auto-reply-simple:latest` |
| **代码目录** | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（bind 到容器 `/app`） |
| **数据目录** | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/` —— 与代码目录**平级同名**，内含 `data` / `logs` / `browser_data` / `trajectory_history` / `uploads` / `backups` / `global_config.yml` |
| 编排 / 构建 | 各自两份都在**代码目录**里、各只有一份：`docker-compose.yml` / `Dockerfile`（中科大源 + 完整 xvfb/x11vnc/fluxbox + Playwright chrome 软链） |
| 挂载映射 | `…-data/data → /app/data` · `…-data/logs → /app/logs` · `…-data/browser_data → /app/browser_data` · `…-data/trajectory_history → /app/trajectory_history` · `…-data/uploads → /app/static/uploads` · `…-data/backups → /app/backups` · `…-data/global_config.yml → /app/global_config.yml`(ro) |
| 用例怎么跑 | **直接在生产的 `xianyu-auto-reply-simple` 容器里跑**（用户 2026-09-16 指示取消独立测试容器）：库先拷到容器内 `/tmp` 副本、用 `DB_PATH` 指过去，用例永远不碰生产库 |
| 迁移依据 | 迁移前实测：**数据里没有任何写死的绝对路径**（全库文本列 + 15,852 个文件扫描，0 命中）——所以搬目录是安全的。见 `tools/path_recon.py` |
| 历史名称 | 更早的文档/提交里出现 `xianyu-l4`、`xianyu-auto-reply-l4`、`xianyu-l4-test`、`xianyu-auto-reply-fix`、`Dockerfile-cn`、`docker-compose-l4-prod.yml`、`tools/l4_*.ps1` —— 都是**归置前**的旧名，已全部废弃 |

## 2. 推送与门禁（只有这两条命令需要记）
- 推送（逐文件 + md5 校验）：`& '.\tools\push.ps1' -Files 'reply_server.py','tools/api_contract.py',...`
  ★ 门禁的「部署源一致」会检查**最近一次提交改过的全部非 docs/非 .ps1 文件**是否已在部署目录里，
  所以**新增的 tests/ 与 tools/ 文件也必须推**，否则下一次门禁必红。
- 门禁：`& '.\tools\gate.ps1'`（`-Container` 默认生产跑运行时路由表/残留；`-SuiteContainer` 默认 `''` —— 回落到 `-Container`，即在生产容器 `xianyu-auto-reply-simple` 里跑全量用例；独立测试容器已按用户指示取消）
- **部署源全量对账**：`python tools\deploy_reconcile.py`
  ★ 门禁里的「部署源一致」只查**最近一次提交**改过的文件 —— 「很久以前推漏一个文件」
  它永远看不见。这个工具补上盲区：把 git 跟踪的运行时文件逐个 md5 比（对账口径与条数以 `tools/deploy_reconcile.py` 的实跑输出为准，别写死）。
  豁免清单（`EXEMPT_DIFF` 现为**空字典**；`EXEMPT_MISSING` 只剩 7 个开发期 `tools/*`）写在脚本里、逐条带理由；
  ★ 它还会反过来报「豁免清单里但实际已一致」的**过期豁免**（第 9 轮就靠这条抓出：
  3 个中文名文件被 git 的 core.quotepath 八进制转义成假「缺失」，实际一直在部署目录里）。
- 当前基线：AST 契约一致（**基线 206 / 现存 191 + 15 工厂运行时注册**）· 运行时 **206/206** · 用例全过（条数以 `tools/gate.ps1` 实跑输出为准）· 残留 **{}**

## 3. 已完成（都有 commit 与实测证据）
| commit | 内容 |
|---|---|
| `0ccfced` | L4 生产切换（新容器接管 8090/8092，数据零迁移） |
| `43f5e1b` | 去第三方介入（远端发卡/QQ 通知/出网探测/chart.js 本地化 + 守卫用例） |
| `7161571` | 容器化改进并入（门禁分工 / 生产运行配置去作者痕迹 / 镜像随代码重建） |
| `33749d2` | 优雅退出修复（init: true + stop_grace_period: 20s） |
| `be42fd5`/`f731999` | C3 前置勘察（行为基准 25 例 + try 块 53 段分段图） |
| `17955a0` | C-13/C-15 接线勘察（创建点清单） |
| `8272692`/`ac9502f` | 交接文档 + WebUI 检查工具 |
| `1f38bb6` | **① P5 收敛**：取证（8 天全量访问日志 + 前端模板匹配 + 阳性/阴性对照）→ 只筛出 2 条真死路由并删除，基线 216 → **214** |
| `66b1e72` | **② C3 第五刀第 1 段**：强制重发前置重置的判定与文案 → `services/delivery_resend.py`（+11 例回归） |
| `e6f7dea` | **③ C-13/C-15 第 1 处接线**：reply_server 三个启动常驻循环改由 `TaskRegistry` 管理（+7 例回归） |
| `3e8cc33` | **④ 三页逐功能识图**工具 `tools/vis_check4.py`（侧栏真实可见项盘点 + data-menu-id 精确进入） |
| `734b4c7` | 交接文档更新到 P5/C3/C-13-C15/识图 全部落地 |
| `5c2c697` | ⑤ 验收工具 `tools/sc3_push_check.py`（SC3 真机推送：HTTP 层与业务层分开判定） |
| `f0bbc6c` | **商品发布（item-publish）全功能下线**（前后端+表单+素材库，共删 3,939 行；基线 214→206；+11 例守卫） |
| `6c33adc` | **C2 第 3 个家族**：`/cards` 5 条路由改由 `api/crud.py` 工厂注册（真实链路逐字面验收） |
| `4000b0f` | **B-2 接线**：扫码登录的两个后台任务（修掉一个真孤儿：监控任务引用都没存） |
| `75ede2f` | **B-3 接线**：reply_server 的 6 个后台作业（含 `delayed_restart` 常量名单例） |
| `54d5a72` | **B-4 接线**：cookie_manager 账号级常驻任务（3 处派发垫片刻意豁免） |
| `be1984b` | **B-5 接线**：XianyuLive 6 个常驻任务 + **修掉 C-13 点名的异常吞噬**（`_create_tracked_task` 只 discard 不取异常） |
| `ba27197` | **B 收口**：Start.py 并入 registry + `order_detail_fetcher` 异常提级 + **全仓对账守卫** `tests/test_no_untracked_tasks.py` |
| `cb6c943` | **C3 第五刀第 2 段**：`/api/sales` + `/api/sales/summary` 的过滤与聚合 → `services/sales_stats.py`（+8 例双跑对拍） |
| `091229d` | 真实链路验收工具 `tools/c3_sales_link_check.py` + vis_check5 抗抖动 |

上线动作已做完并复核：镜像重建 `d912db7f94f6` → 容器重建 → `Up (healthy)`、`/health` 200、
运行时路由表 **206**、启动日志「常驻任务异常 = 0」、**ERROR+Traceback = 0**、
**全站 16 页逐页实测 0 个坏请求 / 0 个 console error**。

★★ **第 15 轮最重要的留档：门禁跑的是「部署目录里的代码」，不是你的工作树。**
   推送之前跑门禁 = 在验证**旧版本**，会出现**假绿**。这次实测到了：
   把契约 JSON 挪进 `docs/contract/` 后，本地测试也跟着改了路径，但**没推送**，
   门禁显示 669 全绿 —— 因为它跑的是部署目录里那份**还指向旧路径**的测试 + 旧位置的 JSON。
   一推送测试，立刻 4 个 ERROR（`/app/docs/contract/api-contract-baseline.json` 不存在）。
   **推论**：改动任何「容器用例会读到的文件」（代码 / 测试 / 夹具）都必须**先推送再跑门禁**；
   门禁绿了之后又改了这些文件，就得重跑。
   ★ 直接结论：`docs/contract/` 那四份 JSON 是**测试夹具**，不是普通文档 —— 必须同步到
   部署目录（`tools/deploy_reconcile.py` 与 `tools/gate.ps1` 的「排除 docs/」已开例外）。

★ **第 13 轮补一条运维留档**：门禁与容器重启**不要并行**跑 —— 门禁第 2 道要在生产容器里
   `docker exec` 读路由表，重启窗口内会拿到空输出，表现成「运行时路由表 FAIL」外加
   `$runtimeLine.Trim()` 的空引用报错，很容易被误判成真实回归。串行重跑即恢复。

★ **第 11 轮的两条方法论留档（都值得继承）**：
1. **别信「有几处重复」这种自述**。第 4 段说 /login 里有两处成功块，实际有三处
   （第三处「邮箱+验证码」在手搓 SESSION_TOKENS 与字面量「登录成功」）。第 14 段补齐后，
   顺势把 services/ 里**所有**「N 处…」断言对着改动前的 git 版本重数了一遍 ——
   四条里三条写错（notification_send 四处→3、order_refresh 七处→8、
   delivery_reason 九处→8）、一条不精确（delivery_unit 十一处/两台 → 十处/三类）。
   ★ **订正数字没用，换成可执行的守卫才有用**：见 `tests/test_c3_claim_counts.py` ——
   「改动前有 N 处」永远无法自动验证，「今天这几处必须全部走服务」可以。
2. **真实链路核查的断言也要当场校准**。第 14 段的链路核查抓出我写错的预期：
   /login 成功响应实为 **7 个键**（多一个 `captcha_required`，来自 LoginResponse 模型
   自带的默认字段）—— 不是调用点传的 6 个。别照抄调用点的参数个数当响应键集。

## 3b. 本轮追加（第 4–13 轮，全部已上线并复核）

| commit | 内容 |
|---|---|
| `764be73` | **B-2** 换掉上游原作者品牌图标（盘点：全仓只有 1 个品牌资源、被 4 处引用；新图纯绘制生成，不复制闲鱼商标） |
| `0e6de8b` | **B-3** 深浅色按钮图标改为反映**当前状态**（原来深色下画太阳）+ 修掉 auto 模式首屏闪浅色 |
| `609e15b` | **B-4** 自动发货规则关键字列显示商品名（纯前端映射，后端契约零改动） |
| `cb6c943` | C3 第 2 段：销售额过滤与聚合 -> services/sales_stats.py |
| `cc57d72` | C3 第 3 段：测试通知的取值与渲染 -> services/notification_preview.py |
| `b4dc287` | C3 第 4 段：登录成功路径的会话载荷与文案 -> services/auth_session.py |
| `cc761db` | C3 第 5 段：历史补评价批处理 -> services/rate_batch.py |
| `8f66019` | C3 第 6 段：对外发消息 API 的前置校验 -> services/send_message_preflight.py |
| `60b85a0` | C3 第 7 段：刷新订单状态的判定与信封 -> services/order_refresh.py |
| `bbeb755` | C3 第 8 段：扫码登录的记录映射与风控日志信封 -> services/qr_login_flow.py（顺手干掉两处逐字节重复的映射） |
| `515976a` | C3 第 9 段：风控日志记账的公共形状 -> services/risk_log.py（qr 族 6 处 + 场景常量集中） |
| `ff47ad2` | C3 第 10 段：账密登录族三路由的信封、会话终态与过期判据 -> services/password_login_flow.py |
| `6d65487` | 交接更新：C3 第 10 段落地；基线 566 用例；重扫剩余 6 条大路由 + 发货主路由见底说明 |
| `462972c` | C3 第 11 段：数据库备份上传的三条校验规则 -> services/backup_upload.py |
| `6edd673` | 新增 tools/deploy_reconcile.py（部署源全量对账，补住门禁只查最近一次提交的盲区） |
| `8ce7bb3` | C3 第 12 段：对外发消息 API 的结果文案 -> services/send_message_result.py |
| `5d1e654` | C3 第 13 段：测试通知的请求构造与失败文案 -> services/notification_send.py（含飞书签名已知答案向量） |
| `8fd3f17` | 交接更新（第 10 轮）：C3 第 12/13 段落地；Bark quote safe 字符集问题上报 |
| `7154a6e` | C3 第 14 段：**补齐**登录成功路径的第三处（第 4 段说两处、实际三处）+ 结构守卫 |
| `dffd3e3` | **C3 前提复核**：订正四条写错的「N 处」断言 + 换成可执行的计数守卫 |
| `c8fefa0` | C3 第 15 段：历史补评价的账号级记账收口（10 处同款动作 → 五个纯函数） |
| `9396f8f` | 门禁脚本订正：AST 契约那条过期说明（现存 196+10 -> 实测 191+15） |
| `bc52743` | C3 第 16 段：登录/验证码入口的前置规则 -> services/login_flow.py（IP 取值链 3 处 + 验证码默认值 3 处） |

★ **四次踩坑留档（都当场修掉了）**：
1. `services/notification_test.py` 被 .gitignore 第 97 行的 `*_test.py` 规则**静默忽略** ——
   git add 不报错、commit 里没有它，而 reply_server 照常 import，仓库会带着**缺失的模块**提交上去。
   改名 notification_preview.py 解决；已对当时新增的全部 25 个文件做过一次 check-ignore 排查。
   **新增 services/ 模块时务必确认名字不以 _test.py 结尾。**
2. 全仓 escapeHtml 被定义了**三次**（最后一次没有空值保护，传 undefined 会渲染成字符串 undefined）。
   新代码已自行做空值归一绕过；**是否合并这三处待用户决定**。
3. **双跑对拍真的抓到过分歧**（第 9 段）：`qr_login_event_meta` 一开始只对两个可选键
   过滤 None，而原 `_build_risk_event_meta` 是**所有**键都过滤 —— `is_new_account=None`
   时原实现删键、新实现多出一个 `None` 键。**别把「线上不会传 None」当成等价性的前提**；
   双跑用例的输入矩阵要含 None / False / 空串（False 是有效值，不能被当成 None 丢掉）。
4. 本机 PowerShell **不支持 heredoc**（`git commit -F - <<'EOF'` 直接语法错）。
   多行 commit message 一律先写文件再 `git commit -F <文件>`。
   ★ 另：`write` 工具对**曾经存在过**的路径会报 "file no longer exists — re-read then retry"，
   换个新文件名即可绕过（临时文件建议放仓库外，别落进 git status）。

★ **发现上报（第 11 段，未擅自修改）**：`POST /admin/backup/upload` 在「缺表」分支会
   **泄漏临时文件** —— 临时文件只在 `except sqlite3.Error` 里删，而缺表走的是
   `HTTPException(400)`，会绕过清理，在容器工作目录（= 绑定的部署目录）留下
   `temp_backup_*.db`。触发条件：上传一个能打开但缺 users/cookies 表的 .db（含空文件）。
   权限是 admin-only，危害是磁盘垃圾 + 目录污染，不是提权。修法（一行）：把删除挪到
   `finally`/兜底 `except Exception` 里再 re-raise。

★ **2026-09-17 已修（用户批准）**：清理加在 `except HTTPException` 那一支 —— **不能**放进上面
验证 try 的 `finally`，因为该文件在**成功路径**还要 `shutil.move` 去替换数据库。
守卫见 `tests/test_backup_upload_cleanup.py`（含「成功路径仍要 move」的阳性对照）。

★ **发现上报（第 13 段，未擅自修改）**：测试通知的 Bark 那一支用
   `urllib.parse.quote(template)`，而 quote 的默认 `safe='/'` —— 正文里的 **/** 不会被编码，
   路径会多出一级（`测试通知/a/b` 而不是 `测试通知/a%2Fb`），Bark 侧大概率 404 或把多余那级
   当参数。修法一行（`quote(tpl, safe='')`），但会改变线上行为，故当时只在测试里把**现状**钉住。

★ **2026-09-17 已修（用户批准）**：改为 `quote(tpl, safe='')`。那条「双跑对拍」用例已按 §8 同步：
含 `/` 的用例移出对拍（它原本把 bug 钉住了），新增 `test_bark_url_encodes_slash_in_template`
钉住修复后的行为（正文里不得再有 `/`、且须含 `%2F`）。

★ **2026-09-17 更新**：
- `account_paused` —— **已放行**（用户批准）。依据：`db_manager.py:922` 的建表 CHECK 约束里本来就有它
  （共 8 种），`XianyuAutoAsync.send_account_paused_notification()` 真实在用，`services/notification_preview.py`
  也早已备好它的测试数据 —— 只有白名单漏了它。已补为第 8 种，并同步 `tests/test_services_notification_test.py`。
- 品牌图标 —— **已决策并落地**：用自绘的小鱼（= 本仓 `1f430d7` 那张），并恢复「有意变更须同步
  `BRAND_ICON_MD5`」的守卫，见 `tools/brand_icon_meta.py`。备选方案不再需要。
- **C2 剩余 3 族是否扩工厂 —— 已定：不扩**。依据本文件第 5 节：那 3 族的错误形状都超出工厂能力
  （已逐个对表）；要迁必须先扩工厂，收益约 −150 行，不划算。
- **面板菜单可见性 —— 已查明：不是代码缺陷，是用户设置**。`消息过滤 / 指定商品回复 / 黑名单管理`
  由**服务端持久化的用户设置** `settings.menu_visibility` 控制（`PUT /user-settings/menu_visibility`，
  见 `static/js/app.js:10310` 与 `applyMenuSettings()`），面板「系统设置 → 菜单设置」里可勾选显示。
  且关于页 `static/index.html:3843` 把这三个模块写作「默认不启用」—— 当前状态与文档一致。
  要显示它们：系统设置 → 菜单设置 → 勾选 → 保存，**不需要改代码**。

## 4. 待办
1. **⑤ 账号「言情诗心」恢复启用 + SC3 真机推送**（需要用户）。
   - 账号当前 `cookie_status=0`（面板「在线客服」显示"已断开"）；启用前先确认风控冷却已过。
   - SC3 真机推送需要**用户提供真实的 sctp SendKey + uid + 能出外网的环境**；
     验收工具已就绪：`tools/sc3_push_check.py`（HTTP 层与业务层分开判定，原样回显响应）。
2. **(C) C3 大路由拆分（进行中）**：`services/` 下现有 **18 个**纯函数模块（另有 `__init__.py`）——
   原文写「已 10 段」且只列了 14 个模块，2026-09-17 按实际订正（本文件开头第 6 节写的「已走 16 段」也以此为准）：
   `delivery_preflight / delivery_result / delivery_reason / delivery_unit / delivery_resend`
   `sales_stats / notification_preview / auth_session / rate_batch / send_message_preflight`
   `order_refresh / qr_login_flow / risk_log / password_login_flow / backup_upload`
   `login_flow / notification_send / send_message_result`。
   重扫（2026-09-16，第 12 轮）现存 >100 行的路由只剩 **2 条**：
   `POST /api/orders/{order_id}/deliver`(589，纯 IO 余量) · `POST /login`(200)。
   ★ 顺带把「路由条数」也对了一次账：源码里 191 条 `@app.<method>` 路由 + 15 条工厂注册
   = 206，与契约基线**完全对上**；另有 2 个非路由装饰器（`@app.middleware` / `@app.on_event`）
   容易被粗扫描误算成路由。门禁无盲区：新增路由会改变运行时条数，而 `gate.ps1` 的
   通过判据是硬编码的「206 条」，多一条即红。
   ★ 原 13 条 >100 行路由**每一条都已切过至少一段**（deliver/sales/notification/login/
   batch-rate/send-message/refresh/qr-check/qr-refresh/password-login/backup-upload），
   剩余的都是「已被服务模块覆盖、只剩 IO 编排」的余量。
   ★ **抽取的硬约束（第 11 段发现）**：门禁的 `error_details` 只认路由内**内联**的
   `HTTPException(detail=<字面量>)`，**没有委派机制** —— 文案搬进 services 会被判
   「错误文案丢失」。所以正确切法是**规则搬走、文案留原地**（规则靠用例钉、文案靠门禁钉），
   并在测试里加阳性对照钉住那几条 `detail=` 不许动。
   `GET /face-verification/screenshot/{account_id}`(129) 已排除：纯逻辑早已抽好且有专门用例。
   ★ **发货主路由已实质见底**（589 行里 53 条顶层语句已由上面 5 个 delivery_* 模块覆盖，
   剩下的是 237 行发送循环 + 43 行收尾循环等纯 IO 编排）—— 再切收益低、风险高，
   优先做上面几条。
   ★ 每段都要：抽纯函数 → 双跑对拍测试 → 门禁 → 推送 → 单独 commit。
   ★ **契约记账**：若抽走的字面量里有**响应键**，基线一律**外科手术式删键**（别重新生成 ——
   那会一并洗白工厂路由与其它委派漂移），并在 `docs/contract/api-delegated-keys.json` 逐键登记
   `provided_by` / `pinned_by_test`。只用 DB 参数（非响应键）的段基线零漂移。
3. **(B-2/B-3/B-4) 三个 UI 改进**（已登记 `docs/BACKLOG.md`）：原作者图标 / 深浅色切换图标与状态不符 /
   自动发货规则显示商品名（前端映射，不改后端响应结构）。
4. **面板菜单可见性**（待用户决策）：`消息过滤 / 指定商品回复 / 黑名单管理` 在侧栏是 `display:none`
   （由系统设置里的 `settings.menu_visibility` 关掉，不是折叠、不是 DOM 副本问题）。
   ★ 商品发布已按用户指令整块下线，菜单可见性里即便有残留键也不再对应任何页面。
5. **C2 已实质见底**：剩余 3 个候选家族（`/default-replies`、`/cookies`、`/scheduled-tasks`）的响应/
   错误形状都超出工厂能力（已逐个对表），要迁必须先扩工厂，收益约 −150 行 —— 已问过用户，倾向不扩。

## 5. 铁律（每次都适用）

> ★ **完整且权威的版本在 `docs/DESIGN-REQUIREMENTS.md`（设计要求·强制）。** 本节是摘要，
> 两处若有出入以那份为准。其**第 0 条**为最高优先级：所有修改必须基于**实验事实或权威参考**，
> 禁止凭空捏造与猜测（含"凭记忆推断"）；即使是自认为有把握的知识，碰到不清楚不明确的地方
> 依然必须去查权威参考；结论必须能指出出处（文件:行号 / 日志原文 / SQL 结果 / 权威链接）。

- kernel 改动必须带回归；每批留四类证据（契约 / 用例 / 真实链路 / 识图）
- 生产变更须用户确认；测试数据一律 `TEST-` 前缀，跑完 `check_residue.py` 必须为空
- **任何"计数/匹配"类判据**：远端输出先收敛成单个字符串并断言类型；必须带阳性对照；对照值不合理**当场中止不写盘**
  （P5 前三次就栽在这里；第四次把计数整体搬进容器内 Python 才跑通，见 `docs/archive/p5/P5-EVIDENCE-REPORT.md` §0）
- 别信盘点类文档的结论，**先验机制/先看活数据**
- 新增的 tests/ 与 tools/ 文件也要推部署目录，否则「部署源一致」门禁会红

## 6. 回滚资产（都在 NAS）
`/mnt/sda1/_NAS/_backups/`：`xianyu-prod-preL4-20260916.tar`(524MB，P7 前整树) · `prod-local-changes.patch` ·
`global_config.yml.pre-remote-cleanup` · `prod-git-head.txt` / `prod-git-status.txt`；
另有 §1 的旧容器可秒级接管。逐笔代码回滚：`git revert 3e8cc33 e6f7dea 66b1e72 1f38bb6`（各自独立、互不依赖）。
## 3c. 结案验证（第 14 轮：逐项拿证据，不靠自述）

目标里的每一项都做了**端到端取证**，能对线上取的就对线上取，而不是只看源码：

| 目标项 | 证据 |
|---|---|
| (B) C-13/C-15 | `tests/test_no_untracked_tasks.py` 是全仓对账：4 条豁免（cookie_manager 3 / XianyuAutoAsync 3 / utils\order_detail_fetcher 1 / conn\session.py 1 = **8 处**）每条都带**理由 + 关键字锚点**（关键字消失即红）；另有「registry 真的接上了」断言五个文件都在用 TaskRegistry。27 处里 19 处已接线。 |
| (C) C3 | `services/` 共 **18 个模块**；13 条 >100 行路由每一条都切过至少一段；契约侧 `docs/contract/api-delegated-keys.json` **13 条委派条目**逐键登记 `provided_by` / `pinned_by_test`。 |
| (B-2) 品牌图标 | **线上实测**：`curl /static/favicon.png` → md5 `a9309bb7…` 且 200/1975 字节，与本地逐字节一致。★ **订正**：`4f48a564…` **不是**上游那张，它是本仓 commit `1f430d7`（S1-P1）自绘的「蓝底白鱼」；真正的上游作者头像是 `d456907103c7a3434a475c83cc9cbb6d`（96x96，commit `1a3c2d0` = tag pre-L4）。2026-09-17 已把小鱼的图标恢复（现文件即 `4f48a564…`），判据常量收归 `tools/brand_icon_meta.py` 一处。 |
| (B-3) 主题图标 | **线上实测**（该轮快照 = commit `609e15b`；**该数字已被后续提交推翻，现为 `829e687eeec8b59fb87fa0c34a91ce61` / 806,201 字节**）：`/static/js/app.js` 的 md5 `37322119691956d415d6c1f9c30f12a8` 与本地**逐字节一致**（806,476 字节）；三态表（light→太阳 / dark→月亮 / auto→半圆）与「深色下画太阳」旧语义消失的断言都在跑；另有真浏览器决定性实验 `tools/vis_check_theme.py`。 |
| (B-4) 规则显商品名 | **线上实测**：同一份 app.js 里 `item_title` 映射在；测试断言「**没有**为显示商品名新增任何响应键」（逐路由查 response_keys）。 |
| P5 | `1f38bb6`（删 2 条死路由，基线 216→214）+ `docs/archive/p5/P5-EVIDENCE-REPORT.md` / `p5-route-evidence.json`（216 条逐条判定）。 |
| 商品发布下线 | `f0bbc6c`（**删 3,939 行** —— 该 commit message 里写的 3,757 是错的）、`utils/item_publisher.py` 已不存在；**线上运行时路由表实测 publish 路由 = 0 条**（TOTAL 206）。 |

收口时的整体状态（第 14 轮实测）：
- 门禁全绿：AST 契约一致 · 运行时 **206/206** · 用例全过（条数以 `tools/gate.ps1` 实跑输出为准）· 残留 **{}**
- **九条链路核查全 PASS** · `healthy` · `/health` 200 · 部署源对账 PASS
- 镜像 `5c51ad2150c8`（含到 C3 第 16 段那笔），容器已 `compose up -d --no-build` 重建到该镜像

★ **当时等你拍板的三项 —— 2026-09-17 已全部修掉**（用户批准；都不在目标清单里，属「发现的问题」）：
1. `POST /admin/backup/upload` 的「缺表」分支泄漏 `temp_backup_*.db` —— **已修**（清理挪到
   `except HTTPException` 分支）+ 守卫 `tests/test_backup_upload_cleanup.py`。
2. Bark 的 `quote(template)` 默认 `safe='/'` —— **已修**（`safe=''`）+ 对拍用例同步更新。
3. `account_paused` 不在 `SUPPORTED_NOTIFICATION_TEMPLATE_TYPES` 里 —— **已放行**（补为第 8 种，
   与 `db_manager.py:922` 的建表 CHECK 约束对齐）。

★ **唯一未完成项**：⑤ 账号「言情诗心」恢复启用 + SC3 真机推送，**阻塞在用户凭据**
（需要 `sctp` SendKey + uid + 能出外网的环境）。工具已就绪：`tools/sc3_push_check.py`。

## 7. 2026-09-23：修「收货后自动评价失效」（F10）

**症状（用户报）**：商品收货之后的自动评价失效了，手动式可以。

**取证（全部只读、可复现）**：

- **本地库**：`completed` 且 `is_rated=0` 的订单 **0 条**（`completed` 22 条全部已评价、`shipped` 24 条）；
  自动补评价的取数条件就是 `order_status='completed' AND COALESCE(is_rated,0)=0`
  （`db_manager.get_pending_auto_comment_orders`）→ **没有可做的单，一轮都没跑起来**。
- **平台侧**：只读调用 `fetch_merchant_rate_list`（手动按钮的数据源）→ **平台待评价 6 单**；
  逐单与本地对比：`shipped`×5 / `refunding`×1，**没有一条是 completed**。
  原文里 `finishTime=2026-09-22 13:10:43`（平台侧交易早已完成）。
- **8 天日志**：`检测到评价提醒消息` / `快给ta一个评价吧` / `确认收货` / `交易成功` /
  `系统消息状态候选` **全部 0 次** —— WebSocket 那条实时链路这段时间一次都没被触发。

**根因（代码级，不是猜的）**：`_recover_recent_missing_orders`（每 900 秒一轮，实测 8 天 643 次、
末次 2026-09-23 04:07 `scanned=10 candidates=10`，链路本身是好的）里，
`_save_recent_order_candidate` 写在 `if not existing_order:` **里面** ——
**本地已有的单，连平台状态都不看一眼**。
于是本地状态永久停在 `shipped`：详情页解析常年 `unknown`（8 天 22 次），
而兜底 `_platform_status_fallback` 只在 `fetch_order_detail_info` 内部被调用，
没有任何自动链路会对 `shipped` 的单调它（`_get_stale_unsettled_orders` 只覆盖
`processing` / `pending_payment`）。
**手动能动**是因为 `/api/auto-comment/batch-rate` 读的是平台「待评价列表」，压根不看本地状态。

**修复**：`XianyuAutoAsync.py` 的 `_recover_recent_missing_orders` 增加 else 分支 ——
已存在的单走 `_resolve_external_order_status` 合并（拒绝降级、拒绝未知状态），
只在确实需要纠正时才写库；写库仍复用 `_save_recent_order_candidate`，
`platform_completed_at` 一起落库（自动补评价的 10 天回溯窗口用的就是它）。
回归：`tests/test_domain_recent_watchdog_status.py`（7 例，含阴性对照：
平台 `pending_ship` 不得把本地 `shipped` 降级；补录漏单的老路径不得被改坏）。

**门禁**：AST 契约一致 · 运行时 206/206 · 容器全量 **722 用例全过** · 残留 `{}`。

**顺带修的**：`tests/test_doc_references.py` 的 `ALLOW` 补了 2 条**改名前的旧工具名**
（本文档与提示词在记录那次改名清理时有意写出来的），门禁由红转绿。

**上线与实跑验证（2026-09-23 04:35 重启容器后）**：

- 04:35:56 巡检纠正 4 单（`shipped -> completed`，日志原文可查）；
- 04:40:51 自动补评价找到 4 个待处理订单，04:40:58 批次完成
  `success: 4, failed: 0`（其中 1 单平台侧"已经评价过"，按成功记账）；
- 平台「待评价列表」只读复查：6 单 → **3 单**（剩下的是 1 单退款单 + 2 单延迟收货，见下）；
- 本地 `completed` 22 → **26 条，全部已评价**；残留扫描 `{}`。

**窗口 10 → 30**（同日追加）：实证买家**延迟几天收货**时 10 单窗口会把那单挤出去 ——
`3316403354001065352`（09-16 下单 / 09-21 完成）与 `5127403178871316542`（09-10 下单 / 09-20 完成）
就是这样一直停在 `shipped`。30 单在同一浏览器会话里只多翻 1 页（页大小 20），合并规则不变。

**仍未解决 / 已知边界**（登记在 `docs/BACKLOG.md` 的 B-6）：
① WS「评价提醒 / 确认收货」实时链路 8 天 0 次命中，**根因未证实**；
② 巡检窗口已 10 → 30 单；更早的订单仍不会被纠正（可用面板「历史订单同步」兜底）；
③ 订单详情页解析持续 `unknown` 的根因未查；
④ 合并规则**故意**不把 `refunding` 降级成 `completed`（`5127276639043007328` 即此类：
平台已交易成功但本地在退款流程里）—— 这是安全性设计，不是缺陷。

## 8. 2026-10-01：浏览器身份同源（UA / Client Hints）—— 修"指纹分裂"

**症状**：账号卡在风控 —— `mtop.taobao.idlemessage.pc.login.token` 持续返回
`FAIL_SYS_USER_VALIDATE`；人工过完滑块仍拿不到 token；连续两轮后进 30 分钟人工验证冷却。

**已查明（本机实测，非推测）**：本仓有**三套互不相同**的浏览器身份 ——
① Python token 请求写死 `Chrome/139`（容器内 `_detect_local_browser_info()` 返回 `{}`）；
② 有头（VNC）滑块浏览器画像 `Chrome/120`；③ 引擎真实身份 `Chromium/147.0.7727.15`。
且 `_apply_headless_network_fingerprint` **只在无头时**下发 Client Hints。
上游 issue `23Star/xianyu-super-butler#62` 把这种"指纹分裂"判为
「验证通过后仍被 FAIL_SYS_USER_VALIDATE 拒」的成因。

- 新增唯一真源 `utils/browser_identity.py`：版本解析 = 本机真浏览器 > Playwright 引擎
  （`chrome --version`，实测输出形如 `Google Chrome for Testing 147.0.7727.15`）> 兜底常量。
- 三处全部改取真源：`_apply_runtime_browser_profile` / `_build_client_hint_profile` /
  `XianyuAutoAsync._get_local_token_browser_identity`。
- CDP `Network.setUserAgentOverride(userAgentMetadata)` 改为**有头 + 无头都下发**
  （协议原文：userAgentMetadata "To be sent in Sec-CH-UA-* headers and returned in navigator.userAgentData"）。
- **实测（容器内）**：token 请求与浏览器画像的 UA / sec-ch-ua **逐字相同**：
  `Chrome/147.0.7727.15` + `"Not.A/Brand";v="8", "Chromium";v="147", "Google Chrome";v="147"`；
  对照实验另证：CDP 覆盖后 **JS `navigator.userAgentData` 与 HTTP `sec-ch-ua` 同时变化**，
  无头下的 `HeadlessChrome` 品牌也随之消失。
- 回归：`tests/test_browser_identity.py`（13 例，含核心不变量"token 身份 == 浏览器身份"与两条结构守卫）。
- 门禁：**736 用例全过** · 7 项全绿。

**★ 未完成**：**容器尚未重启** —— 代码是 bind 挂载，运行中的进程仍是旧代码，此项**未生效**。

**上游增量评估**：`docs/handoff/UPSTREAM-DELTA-2026-10-01.md` —— 其中两条**未跟进且高度可疑**
（x5 挑战标记残留、验证失败判据假阳性），证据与适用性判断都已写明，**待拍板是否实装**。

## 9. 2026-10-01（同日追加）：按上游评估实装 2.1 / 2.2 / 2.3

用户拍板"跟进这三条"，逐条实装并各自带回归：

### 2.1 x5 挑战标记残留 —— `services/captcha_cookies.py`（新）

- 依据：上游 `23Star f45b58fa` —— `x5sec` 是通行证，`x5secdata/x5sectag/x5step` 是
  "这道验证还没做完"的挑战标记，两者并存时平台继续判 `FAIL_SYS_USER_VALIDATE`。
- 本仓实测：`protected_merge_cookie_dicts` 会保留旧 `x5secdata`（日志原文
  「保留旧Cookie字段 (8个): …, x5secdata」）；线上 Cookie 三者并存。
- 改动：滑块成功路径在"确实拿到新的 `x5sec`"之后清掉残留挑战标记（**x5sec 永不删**）。
- 回归：`tests/test_services_captcha_cookies.py`（7 例，含"没拿到 x5sec 就不许清"的阳性对照）。

### 2.2 验证失败判据假阳性 —— `kernel/slider_stealth.check_verification_failure`

- 本仓实测：当日 13 次"验证失败"判定里 **10 次**来自 `.captcha-tips`（滑块自己的提示容器）；
  另 3 次关键词命中读的是**整页 HTML**（可能命中 SDK 的 JS 字符串表）。
- 改动：① 关键词只比对**渲染后可见文本**（`inner_text`）；② 删掉 `.captcha-tips` 与
  `[class*='retry'/'fail'/'error']` 这类过宽/正常态选择器；③ 关键词只留完整短语（去掉"请重试"）。
- 回归：`tests/test_slider_failure_attribution.py`（7 例：JS 字符串不算失败 / 可见失败短语仍要判失败 /
  `.captcha-tips` 不算失败 / 明确失败态仍判失败 + AST 结构守卫）。

### 2.3 反检测脚本有效性 —— `kernel/slider_stealth._get_stealth_script`

实测到的是**与上游不同类**的故障：脚本把核心对象换成了缺方法的普通对象。

- 证据链：pageerror 完整栈 → 定位到阿里 tracker 源码原文
  （`var a = navigator.connection || …; a.addEventListener("change", s)`，列 7630）
  → 我们伪造的 `navigator.connection` 是普通对象 → 页面 init 中断（full 3/3 复现，对照与 lite 均无）。
- 同批处置：
  ① 删 `navigator.connection` 伪造（真 NetworkInformation 取值正常）；
  ② 删 `document.fonts` 伪造（FontFaceSet 是 EventTarget）；
  ③ 删 `permissions.query(notifications)` 伪造 —— 实测它返回的 `state="default"`
     **不是合法 PermissionState**（合法只有 granted/denied/prompt，真值 `prompt`），且同样丢了
     EventTarget 契约；连它为打掩护的 `Function.prototype.toString` 补丁一并删除；
  ④ lite 脚本补上 `webdriver → undefined`（实测此前为 true）；
  ⑤ **删除 328 行死代码**：`_get_stealth_script` 此前有**两份定义**（后者覆盖前者），
     我据此改错了地方（改到被覆盖的那份，改动静默失效）→ 已删并从用例上钉死"同名定义只能一份"。
- 回归：`tests/test_stealth_script_hardening.py`（6 例：同名定义唯一 / 不得伪造核心对象 /
  lite 必须隐藏 webdriver / 两份脚本都要过 `node --check`）。
- 复测：注入 full 脚本后与"不注入"的对照行为**完全一致**（3/3），且覆写仍生效
  （`navigator.webdriver=false`、`hardwareConcurrency=8`、`languages=zh-CN,zh,en`）。

### ★ 重启后实测（2026-10-01 08:42，证据链完整）

重启（08:41 前后）后账号再次走了一遍完整链路，日志逐步如下：

```
13286  找到2个x5相关cookies: ['x5sectag', 'x5sec']
13290  滑块验证成功后Cookie合并：保留旧Cookie字段 (1个): x5secdata      ← 上游点名的"挑战标记"残留
13304  已清除残留的验证挑战标记（x5sec 已取得）: x5sectag, x5secdata    ← 2.1 真正执行
13309  滑块验证成功后，数据库cookies已自动更新
13345  Token刷新成功
```

- **2.1 已验证生效**：清理发生在写库之前，且只清挑战标记、保留 `x5sec`。
- **2.2 已验证生效**：判定改为"已知Frame**可见文案**包含失败短语"，不再出现 `.captcha-tips`
  那条假阳性；同轮还出现了"未找到验证失败提示，可能验证成功了"（旧代码在此必判失败）。
- 运行态：`connected / has_current_token=true / ws_ready=true / session_ready=true / token_refresh_status=success`。
- **⚠️ 因果边界（不夸大）**：本日 08:11 在**旧代码**下账号也曾自行恢复过一次（平台风控自行解除），
  所以"2.1 治好了它"**不能**由此断言；能断言的是：**修复按设计执行了，且清理后紧接的 Token 刷新成功**。
  真正的判别要等下一次风控事件（是否会再出现"滑块过了却拿不到 Token"的循环）。

**★ 未完成**：以上三项与第 8 节的身份修复一样，**已重启生效**（08:41）；后续只需观察下次风控事件。
