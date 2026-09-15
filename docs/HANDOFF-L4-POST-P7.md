# 交接（L4 上线后 · 2026-09-16）—— 下一个会话从这里接手

## 0. 一句话现状
生产已经跑在 **L4 版本**上（新容器 `xianyu-auto-reply-l4`，host 8090/8092，数据挂生产目录零迁移），
四道门禁全绿；剩下的都是"功能/重构类"推进，按用户指定顺序做。

## 1. 生产拓扑（别搞错）
| 项 | 值 |
|---|---|
| 容器 | `xianyu-auto-reply-l4`（host 网络 8090/8092；`Init=true`；`restart: unless-stopped`；`stop_grace_period: 20s`） |
| 编排 | `/mnt/sda1/_NAS/_config/xianyu-l4/docker-compose-l4-prod.yml`（仓库同名文件为真源） |
| 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-l4`（bind 到容器 `/app`） |
| 镜像 | `xianyu-auto-reply-l4:latest = 7dfadd4abe77`（含清理后代码；镜像内 `yifan=0`/`ipify=0`） |
| 数据 | 挂**旧生产目录** `xianyu-auto-reply-fix/{data,logs,browser_data,trajectory_history,static/uploads,backups}` + `global_config.yml`(ro) |
| 旧容器 | `xianyu-auto-reply-fix` 已停保留（`Exited 137`）→ **回滚 = `docker stop xianyu-auto-reply-l4 && docker start xianyu-auto-reply-fix`** |
| 隔离用例容器 | `xianyu-l4-test`（挂 L4 目录自有 data/config，DB 走 `/tmp` 副本）—— 跑用例用它，别用生产容器 |

## 2. 推送与门禁（只有这两条命令需要记）
- 推送（逐文件 + md5 校验）：`& '.\tools\l4_push.ps1' -Files 'reply_server.py','tools/api_contract.py',...`
- 四道门禁：`& '.\tools\l4_gate.ps1'`（`-Container` 默认生产跑运行时路由表/残留；`-SuiteContainer` 默认 `xianyu-l4-test` 跑 382 例）

## 3. 已完成（本会话 + 前序）
见 goal 文本与这些文档：`docs/CUTOVER-L4-PROD.md`（切换与容器化改进）、`docs/REMOTE-CLEANUP.md`（去第三方介入全清单）、
`docs/P5-CLOSING.md`（P5 现状）、`docs/C3-SLICE5-SURVEY.md`（C3 第五刀范围/基准/分段图）。
commit 线：`0ccfced` 切换 → `43f5e1b` 去第三方 → `7161571` 容器化改进并入 → `33749d2` 优雅退出修复 → P5 文档若干 → `be42fd5`/`f731999` C3 勘察与基准。

## 4. 待办（用户指定顺序）
1. **P5 路由删除**：**未收敛**。已确证：盘点清单不可信（抽查 7 条全过期）；活基线 = `docs/api-contract-baseline.json`（216 条，
   键 `"METHOD /path"`）；初筛 10 条误报高发（参数路径要按前缀判定）。**没有任何路由被删除**。
   下一步＝按 `docs/P5-LOG-EVIDENCE.md` 的"正确做法五步"做一次干净取证（运行日志 0 命中 且 前端 0 命中 才可删），
   删除时同 commit 更新基线 JSON（216→N）+ 四道门禁 + 推送 + 重启复核。
2. **C3 第五刀**（`reply_server.py:13389 manual_deliver_order`，**588 行**，`try:` 独占 580 行 = 53 段）：
   第 1 步（行为基准，25 例 OK）**已完成**；分段图与"第一刀标准动作"见 `docs/C3-SLICE5-SURVEY.md`。
   下一步＝选 `#27`(13482–13500) 或 `#32`(13551–13561) 做**一段纯函数**，原处只改这一处调用，双跑对拍 → 全量 382 例 → 四道门禁 → 单独 commit。
3. **C-13/C-15 TaskRegistry 接线**：`conn/session.py:129` 已实现、`:44` 已导出，**全仓其它文件 0 引用**。
   下一步＝列出接线点（心跳/看门狗/调度循环）→ 逐个改为 `TaskRegistry.set/restart/cancel` → 带回归。
4. **三页逐功能识图**（商品发布 / 消息过滤 / 在线客服）：**需要用户给面板口令**（或用户截图）。
5. **账号"言情诗心"恢复启用 + SC3 真机推送**：**需要用户给真实 `sctp` SendKey + uid + 外网**；
   账号当前 `cookie_status=0`（停用态），启用前先确认风控冷却已过。

## 5. 铁律（每次都适用）
- kernel 改动必须带回归；每批留四类证据（契约 / 用例 / 真实链路 / 识图）
- 生产变更须用户确认；测试数据一律 `TEST-` 前缀，跑完 `check_residue.py` 必须为空
- **任何"计数/匹配"类判据**：远端输出先收敛成单个字符串并断言类型；必须带阳性对照；对照值不合理**当场中止不写盘**
  （本会话在 P5 上因此连栽三次，见 `docs/P5-LOG-EVIDENCE.md` 的教训）
- 别信盘点类文档的结论，**先验机制/先看活数据**

## 6. 回滚资产（都在 NAS）
`/mnt/sda1/_NAS/_backups/`：`xianyu-prod-preL4-20260916.tar`(524MB，P7 前整树) · `prod-local-changes.patch` ·
`global_config.yml.pre-remote-cleanup` · `prod-git-head.txt` / `prod-git-status.txt`；
另有 §1 的旧容器可秒级接管。
