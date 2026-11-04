# 交接提示词（复制粘贴给新会话）

> 这是一份**给新会话的开场提示**。新会话没有任何上下文 —— 下面这些必须写全，不要假设它知道。
> 用法：把「--- 提示词开始 ---」到「--- 提示词结束 ---」之间的内容整段粘进新会话。
> 本文件随项目演进更新；最后订正：2026-09-17。

--- 提示词开始 ---

你接手维护一个项目：**xianyu-auto-reply-simple**（闲鱼自动发货助手，自维护分支）。
它已完成「独立化」：代码、数据、容器、构建配置都归到自己的名字下，可独立维护。
当前版本 **v1.1.0**（面板右上角版本徽章 → 更新日志，与 `static/version.txt` + `static/update_log.txt` 同源）。

## 第零步：先读这份（唯一真源，动手前必读）

`docs/DESIGN-REQUIREMENTS.md` —— **设计要求·强制**。第 0 条是最高优先级：
所有修改必须基于**实验事实或权威参考**（禁止捏造 / 猜测 / 凭记忆；结论必须能指出出处：
文件:行号 / 日志原文 / SQL 结果 / 权威链接；查不到就明说「未知」，不要填一个看起来合理的答案）。
交接正本与本文都指向它；两处若有出入，**以那份为准**。

## 第一步：再读这三份

1. `docs/README.md` —— 文档索引
2. `docs/handoff/HANDOFF-L4-POST-P7.md` —— **唯一入口**：生产拓扑、命令、已完成清单、结案验证
3. `docs/PROJECT-STRUCTURE.md` —— 目录约定、命名约定、以及**刻意不动**的文件清单（含原因）

## 第二步：环境坐标（照抄，别猜）

| 项 | 值 |
|---|---|
| 本地仓库 | `G:\AI\DSH\projectArea_xianyu-auto-reply-simple\xianyu-auto-reply-simple`（**纯本地、无 git remote**，master 分支） |
| NAS 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（bind 到容器 `/app`） |
| NAS 数据目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/`（`data`/`logs`/`browser_data`/`trajectory_history`/`uploads`/`backups`/`global_config.yml`） |
| Windows 映射 | `Z:\_NAS\_config\xianyu-auto-reply-simple`（门禁做部署源对账用；`Test-Path` 为 True） |
| 容器 | `xianyu-auto-reply-simple` · host 网络 **8090**(面板) / **8092**(VNC) · `init:true` · `stop_grace_period:20s` · `restart:unless-stopped` |
| 镜像 | `xianyu-auto-reply-simple:latest` —— **不随代码变**：代码是 bind 挂载，改代码只需重启容器 |
| 编排 / 构建 | `docker-compose.yml` / `Dockerfile` —— **各只有一份**，就是这个项目自己的 |
| 面板 | http://10.0.0.1:8090 · admin / `asd12345610xy` |

远端操作唯一入口：`& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "<单行命令>" -TimeoutSec N`

★ **命令里必须带 `docker exec <容器名>` 前缀。** 漏了它命令就跑在宿主上 —— 宿主也有 `/app`
（里面只有一个空壳 `static/uploads`），会让你得出「生产目录是空的」这种**假事故**结论。我踩过。

## 第三步：只有两条命令需要记

```powershell
# 推送（逐文件 ssh 写入 + md5 校验）—— 新增的 tests/ 与 tools/ 也必须推
& '.\tools\push.ps1' -Files 'reply_server.py','tests/test_xxx.py'

# 门禁（跑在部署目录里的代码上）
& '.\tools\gate.ps1'
```

门禁的实际项目（6~7 项，取决于有没有被跳过）：容器可用 · VNC 可用 · 部署源一致 · AST 契约 ·
运行时路由表 · 容器全量用例 · 残留 `{}`。
★ **被跳过的项不是通过** —— 汇总里会单列「⚠ 被跳过的项」，末句也会改口。别把 SKIP 当绿。

补充两条对账：

- 门禁的「部署源一致」只查**最近一次提交**改过的文件；
- 全量对账用 `python tools\deploy_reconcile.py` —— 它现在是**双向**的：既查「git 有、部署没有 /
  不一样」，也查「**部署目录多出、git 里没有**」。这条是 2026-09-17 补的：改名前的
  `tools/l4_gate.ps1`、`tools/l4_push.ps1` 与 8 份停在旧路径上的文档，就是这样在部署目录里
  躺了一整轮没人发现。

## 第四步：铁律（每条都是踩过的坑，不是理论）

> ★ 完整且权威的版本在 `docs/DESIGN-REQUIREMENTS.md`。下面是摘要，冲突以那份为准。

1. **门禁跑的是「部署目录里的代码」，不是你的工作树。** 改了任何「容器用例会读到的文件」
   （代码 / 测试 / 夹具）都必须**先推送再跑门禁**；门禁绿了之后又改，就得重跑。
   否则会出现**假绿** —— 实测：本地测试改了路径但没推，门禁全绿，一推就 4 个 ERROR。
2. **门禁与容器重启不要并行跑。** 门禁第 2 道要在生产容器里 `docker exec` 读路由表，
   重启窗口内会拿到空输出，表现成「运行时路由表 FAIL」+ 空引用异常 —— 看着像真实回归。
3. **契约记账**：抽走响应键 / 错误文案时，基线一律**外科手术式删键**
   （别用 `api_contract.py snapshot` 重新生成 —— 那会一并洗白工厂路由与其它委派漂移），
   并在 `docs/contract/api-delegated-keys.json` 逐键登记 `provided_by` / `pinned_by_test`。
   ★ 门禁的 `error_details` **只认路由里内联的 `detail=<字面量>`，没有委派机制** ——
   所以正确切法是**规则搬走、错误文案留原地**。
4. **测试数据一律 `TEST-` 前缀**，跑完 `check_residue.py` 必须为空 `{}`。
   用例只跑在 `/tmp` 的库副本上（`DB_PATH=/tmp/l4-test.db`），**永不碰生产库**；
   日志也要隔离（`XY_LOG_DIR=/tmp/l4-test-logs`），否则测试的 ERROR 会写进当天生产日志
   （实测约 7,500 行/天）。
5. **任何计数 / 匹配类判据必须带阳性对照**，对照值不合理就**当场中止、不写盘**。
6. **生产变更须用户确认**：容器重建 / 重启、数据迁移、删除数据或镜像。
   ★ 只读取证（查日志、查库、调只读接口）不需要确认，可以放手做。
7. **`.gitignore` 加规则必须根锚定。** 无锚点的通配规则（`runtime_*` / `check_*.py` /
   `*_test.py` / `archive/`）在**任意深度**匹配，会静默吞掉子目录里的真实文件 ——
   `git add` 不报错、`git status` 也不显示。2026-09-17 已把这几条改成 `/` 锚定，
   并抓回被吞掉的 `tools/runtime_status_check.py`。两个方向的自检：
   `git ls-files -ci --exclude-standard`（应为空）与 `git status --ignored --porcelain -uall`
   （过滤掉数据目录后应为空）。
8. **守卫用例大量按结构断言**（源码分段计数、字面量存在性、调用点个数）。
   改代码不改测试必然红 —— 那不是测试坏了，是它在提醒你契约变了。
   ★ 实测：修 Bark 的 URL 编码时，有**两条**用例按设计钉住了旧行为并如期变红，
   把它们翻转过来才是正确做法（§8）。
9. **同一个事实只留一处定义。** 图标判据曾抄成 3 份 + 一条只断言「三处文本一致」的守卫，
   三处同时写错也全绿，结果图标被换错了都没人拦下。现在判据只有 `tools/brand_icon_meta.py`
   一处，守卫改守**值正确**。新增判据常量请照此办理。

## 第五步：当前状态（2026-09-17 审计修复收口时）

- **门禁全绿**：容器可用 · VNC 可用 · 部署源一致 · AST 契约 · 运行时路由表 ·
  容器全量用例（`Ran 715 tests`，74 个模块）· 残留为空 `{}`
- 契约：AST 基线 **206** 条 / 运行时 **206/206**（191 条 AST 可见 + 15 条工厂注册）
- 版本 **v1.1.0**：`static/version.txt` 与 `static/update_log.txt` 同源；
  面板点版本徽章即可看更新日志（2026-09-17 补了完整的 v1.1.0 块，15 条）
- 容器 `Up (healthy)`；账号「言情诗心」在跑（WS 已连、能收消息）
- `services/` **18 个**纯函数模块（另有 `__init__.py`；C3 拆分产物，每个都有双跑对拍测试）
- 日志：`logs/xianyu_YYYY-MM-DD.log`（日轮转 + zip）、`logs/realtime.log`（面板实时视图）；
  **日志一律走绝对路径，不再写进代码目录**（`XY_LOG_DIR` 可覆盖）
- `slider_debug` 有保留策略（400 文件 / 200 MB 上限，`_save_debug_snapshot` 写前先收敛）
- 容器 stdout 有轮转（`logging` json-file，max-size 10m × max-file 5）
- 备份区只剩 `…-data/backups/upstream-xianyu-auto-reply-fix-7b9eabb.bundle`（3.9 MB，
  **上游 git 历史的唯一副本，别删**）
- **2026-09-23 修 F10「收货后自动评价失效」**：`_recover_recent_missing_orders` 只补录"本地没有的单"，
  已存在的单不看平台状态 → 本地永久停在 `shipped`，而自动补评价只认 `completed`
  （只读取证：平台待评价 6 单 / 本地可做 0 单）。已修 + 7 例回归，
  详见 `docs/handoff/HANDOFF-L4-POST-P7.md` §7。
  ★ 上线实跑（04:35 重启后）：巡检纠正 4 单 → 04:40 自动补评价 `success:4 failed:0`，
  平台待评价 6 单 → 3 单（1 单退款单按规则不降级 + 2 单延迟收货）。
  ★ 窗口同日 10 → 30 单（延迟收货实证）；未解决：WS「评价提醒 / 确认收货」实时链路 8 天 0 次（根因未证实）。
- 常用工具：`tools/gate.ps1` `push.ps1` `api_contract.py` `deploy_reconcile.py` `check_residue.py`
  `log_scan.py`（日志体检）`logs_prune.py`（清旧日志与滑块快照，**默认干跑**，加 `--apply` 才删）
  `path_recon.py` `account_status_check.py` `sc3_push_check.py` 与各组 `c3_*_link_check.py`

## 第六步：待办与未决（按建议优先级）

1. **滑块跨平台守卫缺测试**（建议先做）：`kernel/slider_stealth.py` 的
   `_is_plain_business_page` / `_PLAIN_BUSINESS_HOSTS`（覆盖 `taobao.com` / `tmall.com` /
   `alibaba.com` / `goofish.com` / `1688.com`）是**唯一一处**真正的跨平台防误判适配，
   目前**零测试覆盖**。它与短 token（`verify` / `scan` / `qrcode`）耦合，改动会复发
   2026-09-13 那次「正常购物页被误判成二维码 / 人脸验证页」的事故。
   建议补一组纯函数回归，含 `evil-taobao.com` 这类**阴性对照**。
2. **SC3 真机推送验收**：需用户提供 `sctp` SendKey + uid + 能出外网的环境。
   工具 `tools/sc3_push_check.py` 已就绪（HTTP 层与业务层**分开判定**，不把 HTTP 200 当业务成功）。
3. **B-5 的「新分支真机自然触发」尚未观测到**：修复已上线且判据齐备
   （`conn/session.py` 的 `decide_keepalive_action`），但重启后走的是「先成功拿到 token」那条路，
   自然触发要等下次真掉线。详见 `docs/BACKLOG.md` 的 B-5 条目。
4. **`sign` 失配根因仍未查清**（已记在 BACKLOG，**无证据，别当结论用**）。
5. 小尾巴：`trajectory_history/*.json` 仍用相对路径（正好落在 bind 挂载点上，解析正确）；
   loguru 的 stderr sink 仍是 DEBUG 级，所以 DEBUG 会进容器 stdout（stdout 已有轮转封顶）。
   要治的话就把 stderr sink 设成 `LOG_LEVEL`。

## 第七步：已知陷阱（写代码 / 敲命令时会撞上的）

**远端命令**
- `rsh.ps1 -Cmd` 里**不能有双引号**（PowerShell 会提前截断）、不能有 `$`（会被本地求值）、
  不能有 `<`。用反斜杠转义双引号一定失败。复杂命令**落成脚本文件推过去跑**。
- **必须带 `docker exec <容器名>` 前缀**（见第二步末尾）。
- 管道可用（门禁自己就在用），但 **grep 的 pattern 里不要带 `|`** —— 会被当成管道，报 `xxx: not found`。
- 容器是 Debian（GNU coreutils），**宿主 NAS 才是 BusyBox**。看到 BusyBox 风格的输出
  （`find: unrecognized: -not`、`root root` 对齐的 ls）就说明命令跑到宿主上去了。

**本机 PowerShell / 改文件**
- **不支持 heredoc**：多行 commit message 先写文件再 `git commit -F <文件>`。
- `Set-Content -Encoding UTF8`（PS 5.1）会写 **BOM**，把 commit 主题污染成 `\ufeff§8 ...`。
  改用 `[System.IO.File]::WriteAllText($p, $s, (New-Object System.Text.UTF8Encoding($false)))` ——
  这也是改文件时**保持无 BOM** 的正解。
- 本机**没有 `pwsh` 命令**（是 Windows PowerShell 5.1）：跑脚本写 `& './tools/gate.ps1'`，别写 `pwsh -File`。
- **优先用正斜杠**。反斜杠在字符串里会被多解一层转义 —— 实测 `\t` 被吃成 TAB，
  脚本路径当场失效（报「无法将 . oolsgate.ps1 识别为 cmdlet」）。
- **数缩进别靠肉眼**。改 YAML / markdown 前先打印精确缩进：
  `$i=0; Get-Content f | % { $i++; if ($i -ge A -and $i -le B) { 'L'+$i+' i='+($_.Length-$_.TrimStart().Length)+' |'+$_ } }`
  （我因为肉眼数错缩进，同一处改了三遍。）
- 批量替换**用文件读写，别拼引号**：替换内容先落成临时文件，再 `ReadAllText` / `WriteAllText` 拼。
  PS 单引号串里放单引号要双写，极易出错。

**生成代码（本会话踩过多次）**
- **别在模板字面量里放反引号** —— 内容里的反引号会提前结束模板，报错往往是莫名其妙的
  `Expected ',' got ident`。做法：把带反引号的内容（markdown / 代码片段 / 替换对）写成
  **独立文件**，脚本只做「读文件 + 拼接」；或改用数组 join。
- 内容里带反斜杠的，一律优先写成文件，别用字符串字面量拼。

**Docker 镜像（构建残留）**
- 每次 `docker compose up -d --build` 都会留下一条**无标签镜像链**：
  `docker images -f dangling=true` 只显示**链顶**，删掉链顶会把父层"提升"成新的无标签镜像 ——
  看着就像"删不掉"（实测：删 1 个，计数仍是 15）。
- 正解是**整链清理**：`docker image prune -f`。2026-09-23 实测一次回收 **21.13 GB**
  （镜像 25 → 10、dangling 15 → 0），8 个容器全程没动。
- ★ **别用 `-a`**：那会连 `python:3.11-slim-bookworm`（Dockerfile 的 FROM 基础镜像）一起删掉。
- `docker images -a` 里的 162 条大多是**当前镜像的祖先层**，它们本来就不该删（删了必报
  "image has dependent child images"）—— 判断依据看 `--format={{.Parent}}` 的链。

**git / 文件**
- `git show --name-only` 对非 ASCII 路径输出**八进制转义** → 必须 `git -c core.quotepath=false`，
  或用 `-z` 按字节切。中文名会让 `Test-Path` 报 "Illegal characters in path"。
- **从历史恢复文件**用 `git checkout <rev> -- <path>`（二进制安全），
  别用 `cmd /c "git show ... > file"` 拼字符串（`^` 会被 cmd 吃掉，拼接也易错）。
- 日志里出现过**非 ASCII 连字符**的测试账号名 —— 用字符串标记过滤会漏，别只信 ASCII 标记。

**跑用例**

```
docker exec -w /app -e DB_PATH=/tmp/l4-test.db -e XY_LOG_DIR=/tmp/l4-test-logs \
  xianyu-auto-reply-simple python3 -m unittest <模块>
```

库先拷 `/tmp` 副本，用例永不碰生产库；`XY_LOG_DIR` 让测试日志也别写进生产日志。
★ `python -m unittest discover` 在本仓**不能用**（`tests/` 不是包，会报
"Start directory is not importable"）—— 必须按模块名逐个列。

--- 提示词结束 ---

## 附：2026-09-17 收口记录（审计 → 修复 → 重建容器）

- **审计**：3 个只读审计员 + 本地 / 远端实测，系统排查「当时对、后来错的事实被写进常量 /
  文档 / 断言，再被只校验『多处一致』的机制固化住」这一类问题 —— 与图标被换错同源。
- **图标**：恢复自绘小鱼（`4f48a564…`）；判据收归 `tools/brand_icon_meta.py` 唯一真源，
  守卫改守**值正确**；4 处引用加 `?v=1.1.0` 缓存串。
- **死守卫**：`p5_post_restart_verify.py`（断言 214，实际 206）、`p7_preflight.ps1`（断言 216/216）
  → 改为读基线 / 判「基线 == 当前」，不再写死数字。
- **门禁假绿**：SKIP 分支原先不计入结果却仍打印「四道门禁全绿」→ 现在单列并改口。
- **`.gitignore`**：4 条无锚点规则改为根锚定；抓回被吞的 `tools/runtime_status_check.py`。
- **部署目录**：`deploy_reconcile.py` 补反向扫描；清出 10 个陈旧文件（改名前的
  `l4_gate.ps1` / `l4_push.ps1` + 8 份旧路径文档）。
- **运行期**：日志改绝对路径落 `logs/`（此前一天在代码目录轮转约 60 MB）；`slider_debug`
  加保留策略；心跳两条高频日志 WARNING → DEBUG（实测 7,434 条/天，占 16.7%）；
  compose 加 stdout 轮转 10 MB × 5。
- **代码修复**：`account_paused` 放行；备份上传临时文件泄漏；Bark `safe` 空串；
  `data/manual_slider_mode` 标记文件**从「文档里的开关」变成真的**。
- **文档**：新增 `tests/test_doc_references.py`（活文档引用守卫，当场抓出写错的相对链接）；
  上游文档加免责横幅、历史快照加时间戳横幅；一批过期计数与失效路径订正。
- **容器**：`docker compose up -d --no-build` 重建（`--no-build`：代码是 bind 挂载，
  镜像只提供运行环境）；重启后逐项实测修复生效。
- **提交**：`58ff710` → `a779398` → `843fdb8` → `62d2543` → `1127a61`（5 个，296 个跟踪文件）。
