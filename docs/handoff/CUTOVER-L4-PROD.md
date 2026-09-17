# L4 生产切换记录（2026-09-16 04:2x–04:34 CST）

> 🕓 **历史快照（写于 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> 用户指令（原话）：「我现在的意思就是拉起 l4 替换掉当前的生产环境，原有的生产环境停用就好」，
> 新容器/项目名：**`xianyu-auto-reply-l4`**；数据策略：**挂生产数据目录（零迁移）**。

## 1. 切换后的拓扑

| 项 | 值 |
|---|---|
| 容器名 / 项目名 | `xianyu-auto-reply-l4` |
| 编排文件 | `/mnt/sda1/_NAS/_config/xianyu-l4/docker-compose-l4-prod.yml`（仓库同名文件为本文件真源） |
| 代码目录（bind `/app`） | `/mnt/sda1/_NAS/_config/xianyu-l4` |
| 镜像 | `xianyu-auto-reply-l4:latest`（切换瞬间先临时指向旧镜像 `f5133389180e`，真 L4 构建完成后热替换） |
| 网络 / 端口 | `network_mode: host` → 直接占用原生产端口 **8090**（Web）/ **8092**（VNC） |
| 数据（挂生产目录，rw） | `xianyu-auto-reply-fix/data`、`logs`、`browser_data`、`trajectory_history`、`static/uploads`、`backups`、`global_config.yml`(ro) |
| 旧容器 | `xianyu-auto-reply-fix` → **已 stop 保留**（`Exited (137)`，见 §4 注） |
| 测试容器 | `xianyu-l4-test` → 已停保留（`Exited (143)`） |

**为什么"镜像是旧的、代码却是 L4"**：compose 里 `.:/app:rw` 是 bind-mount，容器执行的是**目录里的代码**，
镜像只提供 python/node/chromium 运行时。切换时点实测容器内 6 个关键文件 md5 与 L4 仓库工作树逐字节一致：

```
0bbce8a9… reply_server.py   fcd90f4b… db_manager.py   d1094d61… XianyuAutoAsync.py
9efbdc31… kernel/slider_stealth.py   16c236b2… static/js/app.js   23465584… static/index.html
```

HTTP 实测：`GET /static/js/app.js` → md5 `16c236b2ca7a3549c9d3f2f763de0bb2`（= L4 文件字节）。

## 2. 切换前后数据库一致性（tools/l4_cutover_check.py，只读）

| 指标 | 切换前（旧容器） | 切换后（新容器） |
|---|---|---|
| db_bytes | 2,830,336 | 2,830,336 |
| tables | 39 | 39 |
| db_version | 1.8 | 1.8 |
| orders | 189 | 189 |
| cookies / cookie_status | 1 / 1 | 1 / 1 |
| cards / keywords / delivery_rules | 4 / 3 / 4 | 4 / 3 / 4 |
| notification_channels | 1（id=4「Sever酱」webhook） | 1（同） |
| notification_templates / delivery_logs | 8 / 61 | 8 / 61 |
| delivery_finalization_states / chat_messages | 24 / 141 | 24 / 141 |
| item_info / risk_control_logs | 8 / 58 | 8 / 58 |
| `cookie_status.言情诗心` | 0（停用） | 0（停用） |
| `pragma integrity_check` | — | **ok** |

新容器日志扫描（176 行）：`ERROR=0`、`Traceback=0`、`RGV=0`、`database is locked=0`、
`跳过禁用…=1`；`/health` 200、`/` 200。

## 3. 切换步骤（可复现）

```bash
# 0) 构建真 L4 镜像（在 L4 目录，tag 独立）
cd /mnt/sda1/_NAS/_config/xianyu-l4 && docker build -f Dockerfile-cn -t xianyu-auto-reply-l4:latest .

# 1) 停旧容器（保留，可秒级回滚）
docker stop xianyu-auto-reply-fix

# 2) 起新容器（首次若新镜像尚未构建完，可先 --no-build 用现有 tag）
docker compose -f docker-compose-l4-prod.yml -p xianyu-auto-reply-l4 up -d

# 3) 验证
docker ps -a --filter name=xianyu
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8090/health
docker exec xianyu-auto-reply-l4 python3 /app/tools/l4_cutover_check.py
```

## 4. 回滚

| 级别 | 操作 | 影响 |
|---|---|---|
| L4 → 旧容器（秒级） | `docker stop xianyu-auto-reply-l4 && docker start xianyu-auto-reply-fix` | 同一份数据；旧容器内代码此时也已是 L4（P7 就地覆盖产物） |
| 回到 L4 之前（代码） | 按 `docs/P7-ROLLOUT-CHECKLIST.md` §5.1 用 `/mnt/sda1/_NAS/_backups/xianyu-prod-preL4-20260916.tar` 整树恢复 | 库停在 1.8 不回退，旧门禁 ≤1.7 不降级重建，安全 |

> 注：`docker stop` 旧容器时它没在 10s 内自行退出，被 SIGKILL（`Exited (137)`）。事后校验
> `pragma integrity_check = ok`、`page_count = 691`、行数零变化。**待办**：容器优雅退出耗时 > 10s，
> 需要查是哪条关闭链拖住（C-03 的 `wait_for_slider_workers(timeout=10)` 恰好顶到 docker 默认 10s 上限）。

## 5. 已知遗留

1. 镜像重建完成后需 `docker compose … up -d` 让容器换到新镜像（新镜像内也含 L4 代码），换完再复核本节 §2。
2. `xianyu-auto-reply-fix` 目录的代码已被 P7 就地覆盖为 L4（数据未动）；如需"原封不动的旧生产目录"，
   用 §4 第二级的 tar 整树恢复。
3. `xianyu-l4-test`（8095/8097，基线镜像 + L4 目录代码）已停保留，供后续门禁/回归复用。

## 6. 容器化改进并入（2026-09-16 第二波）

1. **门禁默认容器改生产**：`tools/gate.ps1 -Container` 默认 `xianyu-auto-reply-l4`（运行时路由表 + 残留扫描在生产容器上跑）。
2. **套件（用例）容器必须隔离**：生产容器的 `/app/data`、`/app/global_config.yml` 挂的是**活的生产状态**，
   在其中跑用例会读到生产数据/配置（实测：`test_forbidden_markers_absent` 因运行配置里的旧
   `YIFAN_API`/第三方 `api_url` 而失败）。因此用例在 `-SuiteContainer`（默认 `xianyu-l4-test`，
   挂 L4 目录自有 data/config）里跑，DB 用 `/tmp/l4-test.db` 副本。
3. **运行配置也要清**：`/mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/global_config.yml` 里的
   `YIFAN_API`（116.196.116.76）与 `ITEM_DETAIL.auto_fetch.api_url`（selfapi.zhinianboke.com）
   已删除；改动前备份 `_backups/global_config.yml.pre-remote-cleanup`。
4. **镜像必须随代码重建**：本部署 `.:/app` 是 bind-mount，运行代码＝宿主目录；但镜像内也烤了一份代码，
   不重建就会出现"运行的是新代码、镜像里是旧代码"。清理后已重建，
   镜像 `xianyu-auto-reply-l4:latest = 7dfadd4abe77`（镜像内 `yifan=0`、`ipify=0`），容器已重建到该镜像。
5. **DB 约束日志文案**：`cards表约束检查通过…` 改为明确说明"历史约束仍允许 yifan_api，仅为老库兼容；远端发卡代码已删除"。