# 交接（L4 上线后 · 2026-09-16）—— 下一个会话从这里接手

## 0. 一句话现状
生产跑在 **L4 版本**上（容器 `xianyu-auto-reply-l4`，host 8090/8092，数据挂生产目录零迁移），
四道门禁全绿；P5 已收敛（删 2 条死路由 → 基线 214）、C3 第五刀第 1 段与 C-13/C-15 第 1 处接线已落地并上线，
三页逐功能识图已完成。**只剩 ⑤（账号启用 + SC3 真机推送），需要用户提供凭据/确认。**

## 1. 生产拓扑（别搞错）
| 项 | 值 |
|---|---|
| 容器 | `xianyu-auto-reply-l4`（host 网络 8090/8092；`Init=true`；`restart: unless-stopped`；`stop_grace_period: 20s`） |
| 编排 | `/mnt/sda1/_NAS/_config/xianyu-l4/docker-compose-l4-prod.yml`（仓库同名文件为真源） |
| 代码目录 | `/mnt/sda1/_NAS/_config/xianyu-l4`（bind 到容器 `/app`） |
| 镜像 | `xianyu-auto-reply-l4:latest = cf6d0f6e91f8`（2026-09-16 06:0x 随 P5+C3+C-13/C-15 三笔改动重建；容器已重建到该镜像） |
| 数据 | 挂**旧生产目录** `xianyu-auto-reply-fix/{data,logs,browser_data,trajectory_history,static/uploads,backups}` + `global_config.yml`(ro) |
| 旧容器 | `xianyu-auto-reply-fix` 已停保留 → **回滚 = `docker stop xianyu-auto-reply-l4 && docker start xianyu-auto-reply-fix`** |
| 隔离用例容器 | `xianyu-l4-test`（挂 L4 目录自有 data/config，DB 走 `/tmp` 副本）—— 跑用例用它，别用生产容器 |

## 2. 推送与门禁（只有这两条命令需要记）
- 推送（逐文件 + md5 校验）：`& '.\tools\l4_push.ps1' -Files 'reply_server.py','tools/api_contract.py',...`
  ★ 门禁的「部署源一致」会检查**最近一次提交改过的全部非 docs/非 .ps1 文件**是否已在部署目录里，
  所以**新增的 tests/ 与 tools/ 文件也必须推**，否则下一次门禁必红。
- 四道门禁：`& '.\tools\l4_gate.ps1'`（`-Container` 默认生产跑运行时路由表/残留；`-SuiteContainer` 默认 `xianyu-l4-test` 跑全量用例）
- 当前基线：AST 契约一致（**基线 214 / 现存 204 + 10 工厂运行时注册**）· 运行时 **214/214** · 用例 **400 全过** · 残留 **{}**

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

上线动作已做完并复核：镜像重建 `cf6d0f6e91f8` → 容器重建 → `Up (healthy)`、`/health` 200、
运行时路由表 214 且已删路由不在表内、三个常驻任务各启动 1 次、无 `Task exception was never retrieved`。

## 4. 待办
1. **⑤ 账号「言情诗心」恢复启用 + SC3 真机推送**（唯一剩余项，都需要用户）。
   - 账号当前 `cookie_status=0`（面板「在线客服」显示"已断开"）；启用前先确认风控冷却已过。
   - SC3 真机推送需要**用户提供真实的 sctp SendKey + uid + 能出外网的环境**；
     验收时必须记录**原始响应**，不得把 HTTP 200 当业务成功。
2. **P5 已到尽头**：214 条里 212 条有活证据，"删死路由"这条路走完了。
   若还要压缩 API 面，只能**按功能下线**（例如整块拿掉 `/product-publish` + `/publish-logs` 与前端页面）——
   那是产品决策，需先确认。
3. **面板菜单可见性**（新发现，待用户决策）：`商品发布 / 消息过滤 / 指定商品回复 / 黑名单管理`
   四个菜单在侧栏里是 `display:none` —— 由**系统设置里的菜单可见性**（`settings.menu_visibility`，
   持久化在应用库）关掉，不是折叠、不是 DOM 副本问题。功能本身正常（已用 `showSection()` 入口截图验证）。
4. 其余 C-13/C-15 接线点（`cookie_manager` 6 处 / `qr_login` 2 处 / `reply_server` 其余 6 处 /
   `Start.py` 1 处 / `order_detail_fetcher` 1 处），以及 `XianyuAutoAsync` 的 9 处**最后接**
   （先确认 `_reset_background_tasks` 语义不被覆盖）。
5. C3 第五刀后续段落（第 1 段已落地；下一段建议 `#32` 或 finalize 失败分支的分类逻辑）。

## 5. 铁律（每次都适用）
- kernel 改动必须带回归；每批留四类证据（契约 / 用例 / 真实链路 / 识图）
- 生产变更须用户确认；测试数据一律 `TEST-` 前缀，跑完 `check_residue.py` 必须为空
- **任何"计数/匹配"类判据**：远端输出先收敛成单个字符串并断言类型；必须带阳性对照；对照值不合理**当场中止不写盘**
  （P5 前三次就栽在这里；第四次把计数整体搬进容器内 Python 才跑通，见 `docs/P5-EVIDENCE-REPORT.md` §0）
- 别信盘点类文档的结论，**先验机制/先看活数据**
- 新增的 tests/ 与 tools/ 文件也要推部署目录，否则「部署源一致」门禁会红

## 6. 回滚资产（都在 NAS）
`/mnt/sda1/_NAS/_backups/`：`xianyu-prod-preL4-20260916.tar`(524MB，P7 前整树) · `prod-local-changes.patch` ·
`global_config.yml.pre-remote-cleanup` · `prod-git-head.txt` / `prod-git-status.txt`；
另有 §1 的旧容器可秒级接管。逐笔代码回滚：`git revert 3e8cc33 e6f7dea 66b1e72 1f38bb6`（各自独立、互不依赖）。
