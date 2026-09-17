# 交接提示词（复制粘贴给新会话）

> 这是一份**给新会话的开场提示**。新会话没有任何上下文 —— 下面这些必须写全，不要假设它知道。
> 用法：把「--- 提示词开始 ---」到「--- 提示词结束 ---」之间的内容整段粘进新会话。

--- 提示词开始 ---

你接手维护一个项目：**xianyu-auto-reply-simple**（闲鱼自动发货助手，自维护分支）。
它已完成「独立化」：代码、数据、容器、构建配置都归到自己的名字下，可独立维护。

## 第一步：先读文档（不要跳过，也不要凭猜测动手）

1. `docs/README.md` —— 文档索引
2. `docs/handoff/HANDOFF-L4-POST-P7.md` —— **唯一入口**：生产拓扑、两条命令、铁律、已完成清单、结案验证
3. `docs/PROJECT-STRUCTURE.md` —— 目录约定、命名约定、以及**刻意不动**的文件清单（含原因）

## 第二步：环境坐标（照抄，别猜）

| 项 | 值 |
|---|---|
| 本地仓库 | `G:\AI\dsh_projectWorkArea\xianyu-auto-reply-simple`（**纯本地、无 git remote**，master 分支） |
| NAS 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple`（bind 到容器 `/app`） |
| NAS 数据目录 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data/`（`data`/`logs`/`browser_data`/`trajectory_history`/`uploads`/`backups`/`global_config.yml`） |
| Windows 映射 | `Z:\_NAS\_config\xianyu-auto-reply-simple`（给门禁做部署源对账用） |
| 容器 | `xianyu-auto-reply-simple` · host 网络 **8090**(面板) / **8092**(VNC) · `init:true` · `stop_grace_period:20s` · `restart:unless-stopped` |
| 镜像 | `xianyu-auto-reply-simple:latest` |
| 编排 / 构建 | `docker-compose.yml` / `Dockerfile` —— **各只有一份**，就是这个项目自己的 |
| 面板 | http://10.0.0.1:8090 · admin / `asd12345610xy` |

远端操作唯一入口：`& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "<单行命令>" -TimeoutSec N`

## 第三步：只有两条命令需要记

```powershell
# 推送（逐文件 ssh 写入 + md5 校验）—— 新增的 tests/ 与 tools/ 也必须推
& '.\tools\push.ps1' -Files 'reply_server.py','tests/test_xxx.py'

# 门禁：容器可用 / VNC 可用 / 部署源一致 / AST 契约 / 运行时路由表 / 容器全量用例 / 残留 {}
& '.\tools\gate.ps1'
```

补充：门禁的「部署源一致」只查**最近一次提交**改过的文件；全量对账另有 `python tools\deploy_reconcile.py`（补住"很久以前推漏一个文件"的盲区）。

## 第四步：铁律（每条都是踩过的坑，不是理论）

> ★ **完整且权威的版本在 `docs/DESIGN-REQUIREMENTS.md`（设计要求·强制），动手前必读。**
> 下面是摘要；两处若有出入，以那份为准。
>
> **第 0 条（最高优先级）**：所有修改必须基于**实验事实或权威参考** —— 禁止凭空捏造、禁止靠猜测、
> 禁止凭记忆推断；即使是自认为有把握的知识，碰到不清楚不明确的地方**依然必须去查权威参考**
> （记忆不完全靠谱）。结论必须能指出出处（文件:行号 / 日志原文 / SQL 结果 / 权威链接）；
> 协议与平台行为以官方文档或可复现实验为准，查不到就明说"未知"，不要填一个看起来合理的答案。

1. **门禁跑的是「部署目录里的代码」，不是你的工作树。** 改了任何「容器用例会读到的文件」（代码 / 测试 / 夹具）都必须**先推送再跑门禁**；门禁绿了之后又改，就得重跑。否则会出现**假绿** —— 实测踩过：本地测试改了路径但没推，门禁 669 全绿，一推就 4 个 ERROR。
2. **门禁与容器重启不要并行跑。** 门禁第 2 道要在生产容器里 `docker exec` 读路由表，重启窗口内会拿到空输出，表现成「运行时路由表 FAIL」+ 空引用异常 —— 看着像真实回归。
3. **契约记账**：抽走响应键 / 错误文案时，基线一律**外科手术式删键**（别用 `api_contract.py snapshot` 重新生成 —— 那会一并洗白工厂路由与其它委派漂移），并在 `docs/contract/api-delegated-keys.json` 逐键登记 `provided_by` / `pinned_by_test`。★ 门禁的 `error_details` **只认路由里内联的 `detail=<字面量>`，没有委派机制** —— 所以正确切法是**规则搬走、错误文案留原地**。
4. **测试数据一律 `TEST-` 前缀**，跑完 `check_residue.py` 必须为空 `{}`。
5. **任何计数 / 匹配类判据必须带阳性对照**，对照值不合理就**当场中止、不写盘**。
6. **生产变更须用户确认**：容器重建/重启、数据迁移、删除数据或镜像。
7. 新增 `services/` 模块**名字不能以 `_test.py` 结尾** —— .gitignore 里的 `*_test.py` 规则会静默吃掉它（`git add` 不报错，但 commit 里没有该文件）。
8. 本仓守卫用例大量按**结构**断言（源码分段计数、字面量存在性、调用点个数）。改代码不改测试必然红 —— 那不是测试坏了，是它在提醒你契约变了。

## 第五步：当前状态（2026-09-16 分割版本收口时）

- **门禁全绿**（项目与 `tools/gate.ps1` 的输出一一对应）：容器可用 · VNC 可用 · 部署源一致 · AST 契约 · 运行时路由表 · 容器全量用例 · 残留为空 `{}` —— 用例条数以门禁实跑输出为准，不写死
- 契约：AST 基线 **206** 条 / 运行时 **206/206**（191 条 AST 可见 + 15 条工厂注册）
- 账号「言情诗心」已启用且运行正常（WS 已连、心跳正常、消息队列 收到3/处理3/丢弃0/错误0）
- 面板与 **VNC(8092)** 均可用；Server酱³ 通知渠道发送成功
- `services/` **18 个**纯函数模块（另有 `__init__.py`；C3 拆分产物，每个都有双跑对拍测试）
- 日志工具：`tools/log_scan.py`（体检：按模板聚合 + 时间窗/账号过滤 + 测试噪声剔除）、`tools/logs_prune.py`（清理旧日志与滑块调试快照，**默认干跑**，加 `--apply` 才删）
- `tools/` 另有：`gate.ps1` `push.ps1` `api_contract.py` `deploy_reconcile.py` `path_recon.py` `account_status_check.py` `check_residue.py` `sc3_push_check.py` 与各组 `c3_*_link_check.py`（真实链路核查）

## 第六步：待办与未决（按建议优先级）

1. **滑块跨平台守卫缺测试**（最近发现，建议先做）：`kernel/slider_stealth.py` 的 `_is_plain_business_page` / `_PLAIN_BUSINESS_HOSTS`（覆盖 `taobao.com` / `tmall.com` / `alibaba.com` / `goofish.com` / `1688.com`）是**唯一一处**真正的跨平台防误判适配，目前**零测试覆盖**。它与短 token（`verify` / `scan` / `qrcode`）耦合，改动会复发 2026-09-13 那次「正常购物页被误判成二维码/人脸验证页」的事故。建议补一组纯函数回归，含 `evil-taobao.com` 这类**阴性对照**。
2. **`slider_debug` 快照会重新长回来**：`slider_stealth.py` 每次滑块尝试写 4 个文件，实测堆到 **9,285 文件 / 1.3 GB**（已手工清一次）。**已有 `tools/logs_prune.py` 覆盖**（其 docstring 规则 4 即清 `slider_debug/**`），但**默认干跑、需手动加 `--apply` 才真删** —— 不手动执行就会重新长回来。建议加保留策略。
3. **容器 stdout 日志无轮转**：`json-file` 驱动且无 `max-size`/`max-file`，宿主也没有 `/etc/docker/daemon.json`。日志落在**系统卷**上（约 30 MB/天）。建议给 compose 加 logging 配置。
4. **心跳等例行事件用 WARNING 打**：全天 925 条，既埋真警告也让日文件涨到 5.2 MB/天。建议降 DEBUG。
5. **测试日志污染生产日志**：用例跑在生产容器里，测试的 ERROR 会写进当天日志（约 7,500 行/天）。建议测试期用独立的 `LOG_DIR`。
6. ~~三项已上报、待用户拍板~~ → **2026-09-17 已全部修掉**（用户批准）：
   - `POST /admin/backup/upload` 的「缺表」分支泄漏 `temp_backup_*.db` —— 已修（清理挪到
     `except HTTPException` 分支；守卫 `tests/test_backup_upload_cleanup.py`）
   - Bark 的 `quote(template)` 默认 `safe='/'` —— 已修（`safe=''`；对拍用例按 §8 同步更新）
   - `account_paused` 不在白名单 —— 已放行（补为第 8 种，与建表 CHECK 约束对齐）
   - 同时修掉的运行期问题：日志写进**代码目录**（`file_log_collector.py` 用相对路径
     `realtime.log`，一天轮转出 ~60 MB → 已改绝对路径落 `logs/`）、容器 stdout 无轮转
     （compose 加 `logging` max-size 10m×5）、两处 `_vis` 临时产物（其一 HTTP 可达）。
7. **SC3 真机推送验收**：需用户提供 `sctp` SendKey + uid + 能出外网的环境。工具 `tools/sc3_push_check.py` 已就绪（HTTP 层与业务层**分开判定**，不把 HTTP 200 当业务成功）。

## 第七步：已知陷阱（写代码时会撞上的）

- `rsh.ps1 -Cmd` 的字符串里**不能出现双引号**（PowerShell 会提前截断）、不能有 `$`（会被本地求值）、不能有 `<`。用反斜杠转义双引号一定失败。复杂命令请**落成脚本文件**推过去跑。
- `git show --name-only` 对非 ASCII 路径输出**八进制转义** → 必须 `git -c core.quotepath=false`，或用 `-z` 按字节切。中文文件名会让 `Test-Path` 报 "Illegal characters in path"。
- 日志里出现过**非 ASCII 连字符**的测试账号名 —— 用字符串标记过滤会漏，别只信 ASCII 标记。
- 写内容进 Python/JS 文件时，别让**反引号、美元花括号、ASCII 双引号**破坏外层模板 —— 用数组 join 或占位符拼接。
- 本机 PowerShell **不支持 heredoc**：多行 commit message 先写文件再 `git commit -F <文件>`。
- 容器内跑用例：`docker exec -w /app -e DB_PATH=/tmp/l4-test.db -e XY_LOG_DIR=/tmp/l4-test-logs xianyu-auto-reply-simple python3 -m unittest <模块>`（库先拷 `/tmp` 副本，用例永不碰生产库；`XY_LOG_DIR` 让测试日志也别写进生产日志 —— 2026-09-17 加）

--- 提示词结束 ---

## 附：本次分割版本的收口记录

- 仓库与生产路径统一为 `xianyu-auto-reply-simple`（原 `xianyu-l4` / `xianyu-auto-reply-fix` 已废弃并清理）
- 迁移前用 `tools/path_recon.py` 确认**数据里没有写死的绝对路径**（全库 + 15,852 文件，0 命中）才敢动
- 旧目录 75.6 MB、旧容器 1 个、旧镜像 3 个（约 11 GB）已清理；旧目录自带的上游 git 历史已打 bundle 存进 `…-data/backups/upstream-xianyu-auto-reply-fix-7b9eabb.bundle`（3.8 MB）
- 构建配置合并为唯一一份 `Dockerfile` + `docker-compose.yml`；修掉了「VNC 连不上」（根因：旧 Dockerfile 漏装 `x11vnc`）
