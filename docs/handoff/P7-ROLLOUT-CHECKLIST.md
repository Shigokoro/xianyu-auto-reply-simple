# P7 上线核对清单（L4 → 生产）

> 🕓 **历史快照（写于 2026-09-16）**：
> 记录的是当时的真实状态，**不构成现状依据**。里面的容器名（xianyu-l4-test /
> xianyu-auto-reply-l4 / xianyu-auto-reply-fix）、旧路径（…\xianyu-l4、docs/ 平铺路径）、
> 已删除的编排文件与计数都已过期。现状请看 HANDOFF-L4-POST-P7.md 与 HANDOFF-PROMPT.md。

> **状态：已执行完毕**（本行原写「仅准备，未执行」，与事实不符，已订正）：P7 已于 2026-09-16 执行，生产已切到本分支 —— 切换记录见 [CUTOVER-L4-PROD.md](CUTOVER-L4-PROD.md)；此后仓库与生产路径统一改名为 `xianyu-auto-reply-simple`（见 [HANDOFF-L4-POST-P7.md](HANDOFF-L4-POST-P7.md)）。本文件保留为**当时的核对清单**：下文出现的旧路径 `G:\AI\dsh_projectWorkArea\xianyu-l4`、旧容器名与已删除的编排文件均已过期，照抄会失败。
> 本文件的价值是把"确认"之后要做的事写成**可执行、可复核、可回滚**的命令序列。
>
> 生成于第 47 轮（2026-09-16）。生产容器 `xianyu-auto-reply-fix` 自用户因风控停用起 `Exited (137)`（已 16h+）。

---

## 0. 已核实的生产侧事实（只读探查所得，不是推测）

> ### 执行前先跑自检（全只读，一条命令回答"现在能不能开跑"）
>
> ```powershell
> & 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_preflight.ps1'           # 全量（含四道门禁快速模式）
> & 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_preflight.ps1' -SkipGate # 更快
> ```
>
> 覆盖 6 组共 17 项：NAS 工具可用性 / 生产容器与关键路径 / 本地改动数是否仍为 **29** / compose 能否渲染 /
> 磁盘余量 / env 审计 / 依赖审计 / 四道门禁 / 演练脚本安全断言。
> **退出码 0 = 可进入人工确认环节；1 = 先修，别上线**。（本机首次实跑：16 PASS + 1 WARN[备份目录未建，预期]，exit 0）

| 项 | 值 |
|---|---|
| compose 工程名 | `xianyu-auto-reply-fix` |
| compose 文件 | `/mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/docker-compose-cn.yml` |
| 服务名 | `xianyu-app` |
| 挂载（关键） | `…/xianyu-auto-reply-fix:/app:rw`（**整棵树**）+ `data/`、`logs/`、`backups/` 各自再挂一遍 + `global_config.yml:/app/global_config.yml:ro` |
| 目录体积 | 整树 1.7G（`data/` 8.1M、`logs/` 1.2G） |
| 生产代码版本 | 上游树 git HEAD `7b9eabb`（v2.0.5 线）—— **不是** L4 树 |
| 测试容器对照 | 工程 `xianyu-l4-test` / compose `docker-compose-test.yml` / 服务 `xianyu-l4-test` |

**由此推出的三条硬约束**：

1. `/app` 是整树挂载 → 同步 L4 树到生产目录时，**必须排除** `data/`、`logs/`、`backups/`、`global_config.yml`（以及生产自己的 `.git/`，它是回滚路线）；
2. 生产库第一次启动会跑 **`db_version 1.7 → 1.8`** 迁移（重建 `notification_channels` 扩展 CHECK）；
   —— 该迁移已在**生产形状**（带行 + 带消息通知绑定）上验过：`test_04` / `test_05`（数据、绑定、类型、config 全保留；重建后新 id 不复用）；
3. 生产树自带上游 git 历史 → 除了整树备份，还有一条"代码级回滚"退路。

### 生产库真实形状（只读探查，`mode=ro&immutable=1`，未做任何写入）

| 项 | 值 | 对 P7 的含义 |
|---|---|---|
| `db_version` | **`1.7`**（CHECK 里没有 `serverchan3`） | P7 首次启动**必然**跑 1.8 迁移，`test_04` 就是它的预演 |
| `notification_channels` | **1 行** | 迁移要保住这行（含它的 id / type / config） |
| `message_notifications` | **1 行**（绑定） | 必须仍能 JOIN 回同一个渠道 id —— 这正是 `test_04` 钉死的不变量 |
| `orders` | **189 行** | 生产是真数据；迁移只能碰 `notification_channels` 与 `db_version` |
| 上游 `db_manager.py` 版本门禁 | 只到 `current_version < "1.7"`，无 `serverchan3` | **验证了 §5 的回滚安全性质**：库停在 1.8 时，上游代码所有门禁均为假 ⇒ 不触发任何降级/重建 |

---

## 0.5 演练：先在**副本**上验一遍（`tools/p7_rehearsal.ps1`，需你批准才跑）

**为什么需要它**：366 个用例跑在**测试库副本**上（0 渠道 / 0 绑定的空表起步），回答不了
"上线当天在**真实数据**上迁移会不会出问题"。生产库的形状是：`db_version=1.7`、渠道 1 行、
消息通知绑定 1 行、订单 189 行 —— 演练就是把这套形状拷一份，在**独立容器**里跑一遍
`1.7 → 1.8` 迁移，看它是否按预期重建、数据与绑定是否原样、应用能否正常起来。

```powershell
# 1) 干跑（默认）：只打印将要做什么，零副作用
& 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_rehearsal.ps1'

# 2) 预检：只读检查（磁盘 / 同名容器 / 端口映射判据 / 目录存在）
& 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_rehearsal.ps1' -Execute -PreflightOnly

# 3) 真跑（建演练目录 → 拷生产副本 → 覆盖 L4 代码 → 起容器 → 验迁移与健康）
& 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_rehearsal.ps1' -Execute

# 4) 验完清理（down + 删演练目录）
& 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\p7_rehearsal.ps1' -Execute -Cleanup
```

### 安全护栏（写死在脚本里）

| 护栏 | 说明 |
|---|---|
| 安全断言 | 演练目录**不得等于**生产目录，且目录名必须含 `rehearsal`（防手滑） |
| 隔离 | 独立目录 `…/xianyu-l4-rehearsal`、独立 compose 项目/容器名、独立端口 **8096/8098**（线上 8090/8092、测试 8095/8097） |
| **cookie 默认置空** | 生产库里有**真实账号 cookie**；直接启动会让应用拿真身份去连闲鱼 = 在演练里制造风控事件。默认把 `cookies.value` 置空（行保留、表形状不变）；`-KeepCookies` 可保真但风险自担 |
| 业务开关 | `AUTO_REPLY_ENABLED` / `AUTO_DELIVERY_ENABLED` / `AI_REPLY_ENABLED` 全部 false |
| 生产零改动 | 只读引用生产目录（`rsync` 从它拷出）；不启动、不重启、不写生产容器 |
| 默认干跑 | 不加 `-Execute` 只打印计划；`-Cleanup` 才删演练目录 |

### 这个脚本本身已经实测到什么程度（诚实边界）

| 项 | 状态 |
|---|---|
| PowerShell 语法解析 | ✅ 无错误 |
| 干跑路径 | ✅ 打印计划后 exit 0，无副作用 |
| 两条安全断言 | ✅ 实测会拒绝（指向生产目录 / 目录名不含 rehearsal） |
| 预检路径 | ✅ 实测通过（磁盘 780G 可用、端口判据 = docker 映射 0 条） |
| 三条远端原语 | ✅ 逐个实测：① heredoc 写文件穿过 rsh ② `docker exec -i … python3 -` 喂 stdin ③ `docker run --rm -i -v … --entrypoint python3 -` |
| **阶段 1/2（拷生产副本 → L4 加量覆盖）** | ✅ **已用合成目录做决定性实验**：10 条断言全过 —— 保护清单生效（`data/`、`browser_data/`、`static/uploads/`、`global_config.yml` 均未被覆盖）、**加量不删**（上游多余文件保留）、`docs/`+遗留调试脚本+`*.log` 未带入、同名文件正确覆盖 |
| **阶段 3/4/5（cookie 处置 → 生成 compose → 起容器验迁移）** | 🟡 已离线验证 3、4：cookie SQL 在**数据库副本**上实测（行数 1→1、value 长度 124→0）；compose 用**脚本里的真实内容**写到临时目录后 `docker compose config` **渲染成功**。起容器那步（阶段 5）仍需你批准 |

> 顺带记两个踩到的坑（都已修）：NAS 主机上**没有 `ss`/`netstat`，也没有 `python3`** ——
> 早期两版分别因为"命令不存在"而**假通过**（端口判据报 free、cookie 处置静默失败）。
> 现在端口只用 `docker ps` 映射判据，容器内一律用镜像自带的 python3。

---

## 1. 备份（先做，且先干跑）

> ★ 两个已核实的前提（免得又写出跑不通的命令）：
> ① 备份目录 `/mnt/sda1/_NAS/_backups` **目前不存在**（父目录 `/mnt/sda1/_NAS` 可写）；
> ② NAS 是 **BusyBox**：`tar --exclude=` **不存在**，只能用 `-X 排除文件`
>   （已实测 `tar -czf X.tgz -X 排除文件 -C 目录 目标名`：排除生效、解包可读、反向验证不排除时会带上）。

### 1.0 先固化生产树的本地改动（**否则回滚会丢**）

生产树相对上游 `7b9eabb` 有 **29 处未提交改动**（24 个 `M` + 5 个 `??`）：

```
M: docker-compose-cn.yml / docker-compose.yml / entrypoint.sh / Dockerfile / Dockerfile-cn /
   XianyuAutoAsync.py / db_manager.py / reply_server.py / auto_rate_task.py / auto_red_flower_task.py /
   message_filter_service.py / secure_confirm_decrypted.py / debug-xvfb.sh /
   static/{index.html,js/app.js,css/about.css,css/items.css,version.txt,update_log.txt,
          userscripts/goofish-dark-mode.user.js} / utils/{item_publisher,refresh_util,
          slider_orchestrator,xianyu_slider_stealth}.py
?: manual_taobao_login_window.py / utils/item_pagination.py / utils/product_sku.py /
   scripts/启用恢复模式.bat / scripts/退出恢复模式.bat
```

⇒ 这些**不在任何 git 提交里**。整树 tar 备份能保住它们；为了让"代码级回滚"也可用，
额外把本地差异导出成**可读 patch**。

```powershell
# 1.1 建备份目录 + 固化 git 状态与本地差异（只读生产）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "mkdir -p /mnt/sda1/_NAS/_backups && cd /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix && git rev-parse HEAD > /mnt/sda1/_NAS/_backups/prod-git-head.txt && git status --porcelain > /mnt/sda1/_NAS/_backups/prod-git-status.txt && git diff > /mnt/sda1/_NAS/_backups/prod-local-changes.patch && wc -l /mnt/sda1/_NAS/_backups/prod-local-changes.patch /mnt/sda1/_NAS/_backups/prod-git-status.txt"

# 1.2 整树备份（排除 1.2G 的 logs；data/ 与 browser_data/ 必含）—— BusyBox tar 实测形式
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "printf '%s\n' xianyu-auto-reply-fix/logs > /tmp/_bak_ex.txt && tar -czf /mnt/sda1/_NAS/_backups/xianyu-prod-preL4-20260916.tar.gz -X /tmp/_bak_ex.txt -C /mnt/sda1/_NAS/_config xianyu-auto-reply-fix && ls -lh /mnt/sda1/_NAS/_backups/ | tail -4 && echo -n 'logs entries (want 0): ' && tar -tzf /mnt/sda1/_NAS/_backups/xianyu-prod-preL4-20260916.tar.gz | grep -c 'logs/'"

# 1.3 最小回滚集：数据库 + **加密密钥文件**（两个都不能落下）+ 校验和
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cp -a /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/xianyu_data.db /mnt/sda1/_NAS/_backups/xianyu_data.db.preL4 && cp -a /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/.secret_encryption.key /mnt/sda1/_NAS/_backups/secret_encryption.key.preL4 && md5sum /mnt/sda1/_NAS/_backups/xianyu_data.db.preL4 /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/xianyu_data.db"
```

**验收**：备份目录里有 `*.tar.gz` + `prod-local-changes.patch` + `prod-git-status.txt` + DB + 密钥文件；
tar 里**顶层 `logs/` 条目数为 0**；patch 规模与上面 24 个改动相称；两处 md5 一致。

#### 本步骤已实测的数据（2026-09-16，只读干跑：tar 流 → 列目录，不落备份文件）

| 项 | 实测 |
|---|---|
| 存档条目总数 | **16,049** |
| 顶层 `logs/` 条目 | **0**（排除生效） |
| `browser_data/` 条目 | 15,707（含 348MB 指纹目录 ✓） |
| `data/` 条目 / 数据库 / `.secret_encryption.key` / `global_config.yml` | 9 / **1** / **1** / **1** ✓ |
| `.git/` 条目 | 52（**有意保留**：整树回滚后仍可用 git） |
| 备份体积预期 | 整树 1,762MB − logs 1,242MB ≈ **520MB**（`-z` 压缩后更小） |
| 剩余 9 条含 `logs/` 的匹配 | 全是 `.git/logs/…`（git 自己的 reflog），**不是**运行时日志目录 ✓ |

> ⚠️ **长操作必须显式给超时**：`rsh.ps1` 原先的 `-TimeoutSec` 是**装饰参数**（从未转发给 `ssh_run.py`，
> 后者把 `timeout=120` 写死），任何超过 120 秒的远端命令都会 `paramiko PipeTimeout` ——
> 备份（几百 MB）必然踩到。**该缺陷已修复并双向验证**（3 秒截断 / 25 秒成功），
> 备份这类长操作请显式写 `-TimeoutSec 1800`。
>
> 另：远端命令里**避免 `$(...)` 与输入重定向 `<`**（PowerShell→ssh 传输会切分/吃掉它们），
> 需要计数就用 `wc -l 文件` / `grep -c 模式 文件` 的**文件参数形式**，再由本机解析输出。

---

## 2. 部署（**加量覆盖 + 白名单删除**，不用 rsync）

> ★ **原方案已作废**。清单第一版写的是 `rsync -a --delete`。只读干跑推翻了两点：
> ① **NAS 上没有 rsync**（BusyBox 环境；只有 `tar`/`cp`/`find`/`grep`/`sha` 类工具，`comm`/`diff` 也没有）；
> ② 就算有，`--delete` 会删掉 **15,655 个**生产文件 —— 绝大部分是 `browser_data/`（**348MB 的账号级
> 持久化浏览器目录**：`kernel/slider_stealth.py:2362` 用 `<cwd>/browser_data/user_<uid>` 复用指纹与登录态），
> 删它等于**丢浏览器指纹**，正是风控最怕的事。现已改为下面这套。

### 2.1 受保护清单（**绝不覆盖、绝不删除**）

| 路径 | 为什么 |
|---|---|
| `data/` | 生产库 + `.secret_encryption.key`（加密凭据的钥匙） |
| `logs/` | 1.2G 运行日志（保留现场） |
| `backups/` | 应用自建备份 |
| **`browser_data/`** | **348MB 账号级浏览器 profile（指纹/登录态）—— 风控相关，动不得** |
| `global_config.yml` | 生产配置（容器里 `:ro` 挂载） |
| `.git/` | 上游历史，回滚退路 |
| `__pycache__/` | 运行时产物 |
| `static/uploads/` | 运行时上传 —— 含**人脸验证截图**（上游 `7b9eabb` 专修"避免展示过期历史截图"） |
| `*.log` | 运行时日志 |

> 部署源树里还有 7 个遗留调试脚本（`_cl.py` `_cl2.py` `_ins2.py` `_ins3.py` `_probelive.py` `_res.py` `_res2.py`，
> 仓库未跟踪）+ 15 张人脸验证截图 + `realtime*.log`：**都不能带进生产**，已在排除清单里。

### 2.2 部署（BusyBox `tar` + `-X` 排除文件；本机已实测 `-X` 生效）

```powershell
# ① 排除清单（受保护路径 + 运行时产物 + 遗留脚本）；BusyBox tar 不支持 --exclude，只支持 -X 文件
$excl = "./data`n./logs`n./backups`n./browser_data`n./global_config.yml`n./.git`n./__pycache__`n./static/uploads`n./docs`n./*.log`n./_cl.py`n./_cl2.py`n./_ins2.py`n./_ins3.py`n./_probelive.py`n./_res.py`n./_res2.py"
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-l4 && printf '%s\n' $excl > /tmp/_ex.txt && wc -l /tmp/_ex.txt"

# ② 复核"将被写入的文件"里没有受保护路径（应为空）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-l4 && tar -cf - -X /tmp/_ex.txt . | tar -tf - > /tmp/_will_copy.txt; wc -l < /tmp/_will_copy.txt; grep -E '^\./(data|logs|backups|browser_data)/|^\./global_config\.yml$|^\./(static/uploads|docs)/|\.log$' /tmp/_will_copy.txt | head; echo '（上面应为空）'"

# ③ 正式部署（**只写不删**）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-l4 && tar -cf - -X /tmp/_ex.txt . | tar -C /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix -xf - && echo DEPLOY_OK"

# ④ 复核：L4 新增目录到位 + 受保护文件时间戳/体积未变
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "ls /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/conn /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/services /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/api | head -20; ls -l /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/xianyu_data.db /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/.secret_encryption.key /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/global_config.yml; du -sh /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/browser_data"
```

### 2.3 删除（**白名单、逐条列明**，不做批量删除）

加量覆盖已把 L4 文件全部写到位；上游残留文件**只要没人引用就无害**。只读比对显示
"只存在于生产、且不在 `browser_data/` 下"的仅 **44 个**，其中值得删的只有：

| 文件 | 依据 |
|---|---|
| `auto_updater.py` | L4 代码已无任何引用（全仓 grep 只剩一句解释性注释）；远端更新链路 S0 已切断 |
| `release_precheck.py` / `generate_update_manifest.py` / `debug_manual_password_login.py` / `debug_manual_cookie_slider.py` | 上游开发/更新脚本，同样无引用；**可留可删**（留=无害，删=清爽） |

**不删**：`update_backup/`(19) · `trajectory_history/`(5) · `utils/` 里多出的 6 个 · `static/` 里多出的 3 个 ·
`nginx/` · 历史 `realtime*.log` —— 删了没收益，却有"删错东西"的风险。

**验收**：`conn/ services/ api/` 都在；`data/xianyu_data.db`、`.secret_encryption.key`、`global_config.yml`
的 mtime 未变；`browser_data` 体积仍 ≈348M（**没被动过**）。

---

## 2.5 部署差异核对：代码要读的 env 是否都有（工具已就绪 + 结论已出）

**风险点**：上线最常见的事故不是逻辑错，而是"代码读一个生产没提供的键"。本项已做完（只读）。

对照物用**生产容器实际生效的 env**（`docker inspect` 导出），**不是 compose 文本** ——
生产 compose 里有注释掉的键、也有 `${VAR:-default}` 形式，文本比对必误判。

```powershell
# 1) 导出生产 env（只读）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker inspect xianyu-auto-reply-fix --format '{{range .Config.Env}}{{println .}}{{end}}'" | Out-File prod_env.txt -Encoding ascii
# 2) 分层核对（退出码 0 = 无风险；1 = 存在 A 类风险）
python tools\p7_env_audit.py --prod-env prod_env.txt
```

**核对结论（2026-09-16）**：

| 层 | 结果 |
|---|---|
| A. 无默认值 + 按下标读取（缺了直接 KeyError） | **0 个**。反向验证：喂一个空 env 文件时会正确报出 `PLAYWRIGHT_BROWSERS_PATH` ⇒ 判据不是恒绿 |
| B. 无默认值（需人工确认） | 8 个，逐个确认均安全：`APPDATA`/`LOCALAPPDATA`（在 `sys.platform == 'win32'` 分支内且有 `if` 守卫）、`COOKIES_STR`（可选种子）、`DASHBOARD_ANNOUNCEMENT_FILE/URL`（本地公告可选源）、`PUBLIC_IP`/`SERVER_HOST`（item_search 可选覆盖）、`QQ_NOTIFICATION_API_URL`（三级兜底后「未配置→跳过发送」并返回 False） |
| C. 有默认值（生产未设 → 走默认） | 54 个 |
| D. 生产提供且代码也读 | 5 个：`DB_PATH` `DOCKER_ENV` `PLAYWRIGHT_BROWSERS_PATH` `SQL_LOG_ENABLED` `SQL_LOG_LEVEL` |

**★ 加密凭据的密钥延续性（本轮最重要的 P7 安全事实）**：
`SECRET_ENCRYPTION_KEY` 生产未设 → 代码回落到 `<data>/.secret_encryption.key`；
生产 `data/` 里**该文件确实存在**（44 字节，2026-07-22）⇒ 上线后 `cookies.password` 等加密字段
仍能用同一把密钥解开，**不会因为换代码而解不开旧密文**。

> 工具踩坑：第一版把 `os.environ['X'] = 'utf-8'`（**赋值**）当成读取，误报了一个 A 类风险
> （`PYTHONIOENCODING`）。现在工具显式排除索引赋值 —— 判"读还是写"必须看行尾是否接 `=`。

---

## 2.6 配置与依赖核对：结论（只读）

### global_config.yml：三处键集合完全一致

| 文件 | 键数 |
|---|---|
| 生产 `…/xianyu-auto-reply-fix/global_config.yml` | 85 |
| 测试 `…/xianyu-l4/global_config.yml` | 85 |
| L4 仓库 `global_config.yml` | 85 |

双向差异为空 —— 用两种**独立方法**各验一次（简易 YAML 解析；缩进键名 grep + 排序比对），
⇒ 上线后代码不会遇到"配置里少某个键"。

### requirements.txt：集合完全一致（各 31 条，双向差异为空）

### 第三方 import：镜像内**逐个真 import**（不是比文本）

```powershell
# ① 本机扫描（ast 解析）→ ② 同步清单 → ③ 容器内零引号命令
python tools\p7_deps_check.py --scan
Copy-Item tools\deps_candidates.json Z:\_NAS\_config\xianyu-l4\tools\ -Force
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker exec -w /app xianyu-l4-test python3 tools/p7_deps_check.py --check"
```

结果：候选 95 → 第三方 **24** → **ok=21 / fail=3**：

| FAIL | 判定 |
|---|---|
| `win32gui` / `win32con` | **Windows 专用**，且在 `if platform.system() != "Windows": return` 之后才 import（内层还有 try）⇒ Linux 上永不执行 ✓ |
| `patchright` | **有意的可选后端**：`try: from patchright…; except ImportError: = None`，默认后端是 `playwright`，使用时还要再判 `is not None` ⇒ 静默回落、不崩 ✓<br>**运维注意：不要设 `XY_SLIDER_AUTOMATION_BACKEND=patchright`**（镜像里没这个包，设了也不会生效） |

### 浏览器二进制（滑块链路依赖）

`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`，目录含 `chromium-1217` / `chromium_headless_shell-1217`；
容器内**实测 headless 启动成功**：`chromium_ok version = 147.0.7727.15` ✓

> **方法论：本会话第 3 次"判据自己骗自己"**
> 依赖扫描第一版用正则扫 `import x` 行，把**文档字符串里的示例代码**也算成依赖，报出 258 个假包名；
> 改用 `ast` 后是 95 个候选。前两次分别是：① NAS 上没有 `ss`/`python3` → 端口检查落进 `||` 分支
> **假通过**；② `os.environ['X'] = 'utf-8'`（**赋值**）被当成读取 → 误报"缺了会 KeyError"。
> 三次都是同一类错：**判据本身没被验证过**。现在的规矩是：每个新判据都要**反向验证一次**
> （喂一个"应当失败"的输入，确认它真的会失败）。

---

## 3. 上线前门禁复核（在**测试容器**上跑，生产只负责部署）
> **推荐一键跑**（把下面四道 + 部署源一致性 + 环境信息串起来，退出码 0 = 全绿，约 2 分钟）：
>
> ```powershell
> & 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\gate.ps1'            # 全量
> & 'G:\AI\dsh_projectWorkArea\xianyu-l4\tools\gate.ps1' -SkipSuite  # 快速（约 20 秒，不含全量用例）
> ```
>
> 脚本会打印：仓库 HEAD、工作树是否干净、容器状态、部署源一致性、四道门禁逐项 PASS/FAIL。
> 任一 FAIL 时退出码为 1 且明确列出是哪一道 —— 不要把"有 FAIL 但继续上线"当作可选项。

| # | 门禁 | 命令 | 期望 |
|---|---|---|---|
| 1 | AST 契约 | `python tools\api_contract.py check`（本机） | `契约一致 ✓`（条数以 `tools/gate.ps1` 的输出为准） |
| 2 | 运行时路由表 | 容器 `python3 tools/api_contract.py runtime-check` | `运行时路由表与基线一致`（条数以 `tools/gate.ps1` 的输出为准） |
| 3 | 容器全量用例 | 交接文档 §1 的全量用例命令（独立库副本） | **全过 / OK**（模块数与用例数以 `tools/gate.ps1` 的输出为准） |
| 4 | WebUI 识图 + 真实链路 | 20 页面巡检 + 关键页截图 + 建/测/删渠道 | 0 JS 错误；SC3 链路走到发送分支 |
| 5 | 残留 | `docker exec -e SQL_LOG_ENABLED=false -w /app xianyu-l4-test python3 tools/check_residue.py` | `{}  (干净)` |

### 风控类修复逐项核对（P7 必查四项）

| 缺陷 | 核对面 | 怎么验 |
|---|---|---|
| **F-1** 单连接原则 | 所有发送/读取都走主连接，无额外建连 | `grep -rn "websockets.connect" XianyuAutoAsync.py` 只应出现在建主连接处；`fetch_conversation_last_message` 走 `create_chat` |
| **C-07/C-08** 跨实例刷新并发 | `try_acquire_auto_refresh` / `release_auto_refresh` 唯一入口 | `tests.test_conn_cookie_refresh_mutex` 12 例全过（含跨实例拒绝、TTL 自愈、迟到 finally 不误清） |
| **C-03** 取消后线程失控 | ✅ **已修**（见 §6；用户授权改 kernel：worker 登记表 + 可选超时 + 取消标记 orphaned + `wait_for_slider_workers()` 有界等待，回归 9 例全过） | 已无需再确认残留 |
| **S3-①** 手动 vs 自动刷新 | 手动侧抢同一个"在飞"名额 | `tests.test_conn_cookie_refresh_mutex` 的 3 个新用例；真实链路：`POST /password-login` 返回可读提示 |
| **S3-②** F-3 残留窗口 | 未落地的"未确认 cid"立刻作废 | `tests.test_domain_cid_trust` 12 例（含运行时：作废内存 + 持久化行 / 已确认的保留） |
| **B-1** SC3 渠道 | 迁移 1.8 + 测试通知分支 | `tests.test_notification_serverchan3`(17) + `tests.test_db_notification_channel_sc3`(5) |

---

## 4. 启动与观察

### 4.0 启动前必须确认的两件事（本轮只读审计发现，**别跳过**）

| 发现 | 事实（已核实） | 处置 |
|---|---|---|
| **镜像漂移** | 生产容器实际运行的是 `sha256:aac7abfa…`（= `xianyu-l4-base:prod`，构建于 **2026-07-21**），而 compose 里写的是 `image: xianyu-auto-reply-fix:latest` = `f5133389180e`（构建于 **2026-08-23**）⇒ `docker compose up -d` **会换成后者**，不是生产原来跑的那个镜像 | 启动前先跑下面的一次性检查，确认新镜像能 import L4 依赖；不行就把 compose 的 image 改回 `xianyu-l4-base:prod` |
| **不能触发重建** | `Dockerfile-cn:5` 是 `FROM ${BASE_IMAGE}`，而 compose 的 `build:` 段**没有 `args`** ⇒ 任何触发重建的操作（`docker compose build` / `up --build`）都会失败 | **不要加 `--build`**。镜像已存在（`docker images` 可证），普通 `up -d` 不会重建 |

```powershell
# 镜像切换前的决定性检查：一次性容器（无挂载、无端口，几秒退出）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker run --rm -i --entrypoint python3 xianyu-auto-reply-fix:latest - <<'PY'
mods = 'fastapi uvicorn aiohttp loguru playwright websockets PIL cryptography pandas openpyxl qrcode psutil yaml DrissionPage aiohttp_socks python_socks'.split()
bad = []
for m in mods:
    try:
        __import__(m)
    except Exception as e:
        bad.append((m, type(e).__name__, str(e)[:60]))
print('checked', len(mods), 'fail', len(bad))
for row in bad:
    print('  FAIL', row)
PY"
```

> 另两个已核实的事实：compose 是 **`network_mode: host`** + **`restart: unless-stopped`**
> ⇒ 重建后的容器会直接占用宿主 8090/8092（与测试容器的 8095/8097 不冲突），并且会**自动重启**；
> 镜像自带 `HEALTHCHECK curl -f http://localhost:8090/health`（与 §4.3 的探针一致）。
> `docker compose config` 已实测 **exit=0**（渲染无错，`Dockerfile-cn` 的 BASE_IMAGE 只在真正 build 时才需要）。
>
> ⚠️ `.dockerignore` 排除了 `data/` `backups/` `logs/`，但**没排除 `browser_data/`** —— 万一将来真要重建镜像，
> 构建上下文会多带 348MB（慢，但不致命）。

```powershell
# 4.1 启动（用生产自己的工程名与 compose 文件）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix && docker compose -f docker-compose-cn.yml -p xianyu-auto-reply-fix up -d 2>&1 | tail -3; sleep 30; docker ps --filter name=xianyu-auto-reply-fix --format '{{.Status}}'"

# 4.2 迁移是否按预期执行（决定性日志）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker logs --tail 400 xianyu-auto-reply-fix 2>&1 | grep -E 'db_version|1.8|notification_channels|serverchan3' | tail -12"

# 4.3 业务面观察点（前 30 分钟）
#   · 无 'database is locked'（有则说明仍有并发写）
#   · 无 '被挤爆啦 / RGV587'（F-1 单连接原则是否守住）
#   · 无 'CHECK constraint failed'
#   · WebUI 登录 → 仪表盘 / 通知渠道 / 账号管理 三页识图复核
```

**回滚触发器（任一出现就回滚，不要"再看看"）**：
账号被平台风控（验证码/滑块频率异常升高）、`database is locked` 持续出现、订单/发货数据异常。

---

## 5. 回滚

> ★ 生产树有 **29 处本地未提交改动**（见 §1.0）⇒ **`git checkout` 不是首选**：它会丢弃那 24 个文件的修改。
> 首选是**整树恢复**（备份 tar 里含全部本地改动）；只有在 §1.1 的 patch 已保存时才考虑代码级回滚。

```powershell
# 5.1【首选】整树恢复：先把坏掉的树**改名留存**（便于事后归因），再从备份解包
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker compose -f /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/docker-compose-cn.yml -p xianyu-auto-reply-fix down; mv /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix.broken; tar -xzf /mnt/sda1/_NAS/_backups/xianyu-prod-preL4-20260916.tar.gz -C /mnt/sda1/_NAS/_config && cd /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix && docker compose -f docker-compose-cn.yml -p xianyu-auto-reply-fix up -d && sleep 25 && docker ps --filter name=xianyu-auto-reply-fix --format '{{.Status}}'"

# 5.2【次选】只回指定代码文件（保留 data/ logs/ browser_data/ 的当前状态）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "rm -rf /tmp/_restore && mkdir -p /tmp/_restore && tar -xzf /mnt/sda1/_NAS/_backups/xianyu-prod-preL4-20260916.tar.gz -C /tmp/_restore xianyu-auto-reply-fix/db_manager.py xianyu-auto-reply-fix/reply_server.py xianyu-auto-reply-fix/XianyuAutoAsync.py && cp -a /tmp/_restore/xianyu-auto-reply-fix/. /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/ && echo RESTORED_SELECTED && rm -rf /tmp/_restore"

# 5.3【仅当 patch 已保存】代码级回滚（会丢弃 24 处生产本地修改；回滚后须再 apply 补回）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "cd /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix && docker compose -f docker-compose-cn.yml -p xianyu-auto-reply-fix stop && git checkout -- . && git checkout 7b9eabb -- . && git apply --stat /mnt/sda1/_NAS/_backups/prod-local-changes.patch && docker compose -f docker-compose-cn.yml -p xianyu-auto-reply-fix up -d"

# 5.4 数据库回滚（**仅在库本身异常时**；库与密钥文件要配套）
& 'C:\Users\Shigokoro\dsh-work\rsh.ps1' -Cmd "docker compose -f /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/docker-compose-cn.yml -p xianyu-auto-reply-fix stop; cp -a /mnt/sda1/_NAS/_backups/xianyu_data.db.preL4 /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/data/xianyu_data.db; docker compose -f /mnt/sda1/_NAS/_config/xianyu-auto-reply-fix/docker-compose-cn.yml -p xianyu-auto-reply-fix up -d"
```

**一条重要的安全性质（已用生产自己的代码验证）**：1.8 迁移只做两件事 —— 把 `notification_channels` 的 CHECK 加长、
把 `db_version` 置为 `1.8`。上游 `db_manager.py` 的版本门禁只到 `current_version < "1.7"`（共 7 个），
遇到 `"1.8"` 一律为假 ⇒ **不会触发降级/重建**；加长的 CHECK 对上游只写已知类型的路径无影响。
因此 **5.1/5.2（回滚代码、保留已迁移的库）都是安全的**，不必为了回滚而上 5.4。

**回滚演练建议**：上线窗口内先跑一次 5.2（只回几个文件、再恢复），确认备份可解包可用；确认后再放开业务。

---

## 6. 上线前必须明确的已知项（不要带着未知上线）

| 项 | 状态 | 影响 |
|---|---|---|
| **C-03 另一半**：`_run_sync_method_on_fresh_thread` 裸 daemon 线程（无 timeout/join，取消后线程与浏览器仍存活） | ✅ **已修**（用户授权改 kernel）：worker 登记表 + 可选超时 + 取消标记 orphaned + `wait_for_slider_workers()` 有界等待（已接进 `_cancel_background_tasks`）。回归 9 例全过 | 极端情况下（滑块卡死）线程仍会存活到它自己结束 —— 但现在**可观测、可等待、有界**，且关闭流程会告警并等 10 秒 |
| SC3 真机推送 | ⏸ 未验收（测试容器无外网 + 缺真实 SendKey） | 渠道可配置、可保存、可触发；**"App 侧收到"未验证** |
| 行数目标 | 不可达（已三次实测，见 `S1-STATUS.md`） | 仅影响"精简"叙事，不影响功能 |

---

## 7. 验收清单（逐项打勾）

- [ ] 备份完成且 md5 校验通过（§1）
- [ ] 干跑 deletion 列表人工复核通过（§2.1）
- [ ] 同步后 `data/`、`logs/`、`global_config.yml` 未被动过（§2.3）
- [ ] 四道门禁 + 残留全绿（§3）
- [ ] 风控四项逐项核对（含 C-03 的处置决定）（§3）
- [ ] 启动后日志出现 `升级到版本1.8` 且无 CHECK 失败（§4.2）
- [ ] 30 分钟观察无 `database is locked` / 无 `RGV587` / 无风控异常（§4.3）
- [ ] WebUI 三页识图复核（仪表盘 / 通知渠道 / 账号管理）
- [ ] 回滚路径已实测可用（建议在维护窗口内先演练 5.1 一遍）
