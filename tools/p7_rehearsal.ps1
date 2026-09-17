# P7 演练：在**生产数据的副本**上跑一遍「L4 代码 + db_version 1.7 → 1.8 迁移 + 应用启动」
#
# 目的：普通用例跑在测试库副本上（空库/夹具），回答不了"上线当天迁移在真实数据上会不会出问题"。
#       本脚本用生产树的**副本**回答它 —— 全程不修改生产 bind-mount，也不启动生产容器。
#
# ★ 安全设计（为什么默认要清 cookie）：
#   生产 data/xianyu_data.db 里有**真实账号 cookie**。如果直接用它启动容器，
#   应用会拿真身份去连闲鱼 —— 那是在演练里制造风控事件。所以默认把 cookies.value 置空
#   （行还在、表形状不变，但登不上去）。要保真可用 -KeepCookies（自担风控风险）。
#
# ★ 隔离设计：
#   独立目录 /mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-rehearsal
#   独立 compose 项目名/容器名 xianyu-l4-rehearsal
#   独立端口 8096(Web) / 8098(VNC)（线上 8090/8092、测试 8095/8097）
#   业务开关全部 false（AUTO_REPLY / AUTO_DELIVERY / AI_REPLY）
#
# 用法：
#     & .\tools\p7_rehearsal.ps1                    # 干跑：只打印将要做什么（默认）
#     & .\tools\p7_rehearsal.ps1 -Execute           # 真跑（建目录 → 拷副本 → 起容器 → 验迁移）
#     & .\tools\p7_rehearsal.ps1 -Execute -Cleanup  # 验完清理（down + 删演练目录）
[CmdletBinding()]
param(
    [string]$RshPath   = 'C:\Users\Shigokoro\dsh-work\rsh.ps1',
    [string]$ProdDir   = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data',
    [string]$L4Dir     = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple',
    [string]$RehDir    = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-rehearsal',
    [int]$WebPort      = 8090,
    [int]$VncPort      = 8092,
    [switch]$Execute,
    [switch]$PreflightOnly,
    [switch]$Cleanup,
    [switch]$KeepCookies,
    [switch]$Force
)

function Invoke-Rsh([string]$Cmd, [int]$Timeout = 600) {
    return (& $RshPath -Cmd $Cmd -TimeoutSec $Timeout 2>&1 | Out-String)
}
function Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }
function Warn($text) { Write-Host "  [!] $text" -ForegroundColor Yellow }
function Ok($text)   { Write-Host "  [OK] $text" -ForegroundColor Green }

# ---------------------------------------------------------------- 安全断言
if ($RehDir -eq $ProdDir) { throw '演练目录不能等于生产目录（安全断言失败）' }
if ($RehDir -notmatch 'rehearsal') { throw "演练目录必须带 'rehearsal' 标记（安全断言失败）: $RehDir" }

Write-Host "生产目录（只读引用）: $ProdDir"
Write-Host "L4 源目录           : $L4Dir"
Write-Host "演练目录            : $RehDir"
Write-Host "端口                : $WebPort (Web) / $VncPort (VNC)"
Write-Host "cookie 处置          : $(if ($KeepCookies) { '保留（★ 会用真身份连闲鱼，风控风险自担）' } else { '置空（默认，安全）' })"
Write-Host "模式                : $(if ($Execute) { '执行' } else { '干跑（加 -Execute 才真跑）' })"

if (-not $Execute) {
    Write-Host ''
    Warn '干跑结束：以上是全部动作。真跑请加 -Execute；演练完用 -Execute -Cleanup 清理。'
    exit 0
}

# ---------------------------------------------------------------- 0. 预检
Step '0. 预检'
if (-not (Test-Path $RshPath)) { throw "找不到 rsh 助手: $RshPath" }
$pre = Invoke-Rsh "df -h /mnt/sda1 | tail -1; echo '--- containers ---'; docker ps -a --filter name=xianyu-l4-rehearsal --format '{{.Names}} {{.Status}}'; echo '--- dirs ---'; ls -d $ProdDir $L4Dir"
Write-Host $pre
if ($pre -match 'xianyu-l4-rehearsal') { Warn '已存在同名容器' ; if ((-not $Force) -and (-not $Cleanup)) { exit 2 } }

# 端口检查（host 网络下，真正的冲突来源是**生产容器**与"宿主机上非 docker 的监听者"）
#   ★ 教训：上一版只看 `docker ps` 的映射判据 —— 它看不见非 docker 监听者：
#     上次演练时 8096 其实被别的东西占着（健康检查居然返回 200），而判据报"空闲"。
#   现在：① 硬断言生产容器不在跑（它是唯一用 8090/8092 的）；② 如实说明非 docker 监听者检测不到。
$prodStatus = Invoke-Rsh "docker ps --filter name=xianyu-auto-reply-simple-data --format '{{.Status}}'" 120
if ($prodStatus -match 'Up') {
    Warn "生产容器正在运行（$($prodStatus.Trim())）—— host 网络下会与演练抢 $WebPort/$VncPort"
    if (-not $Force) { exit 2 }
} else {
    Ok "生产容器已停（$($prodStatus.Trim())）⇒ $WebPort/$VncPort 可用（host 网络）"
}
Warn "host 网络下宿主机**非 docker** 的监听者检测不到（NAS 无 ss/netstat/python3）；若 up 报端口占用，改 -WebPort/-VncPort"

if ($PreflightOnly) {
    Write-Host ''
    Ok '预检结束（-PreflightOnly：未创建任何目录、未启动任何容器）'
    exit 0
}

# ---------------------------------------------------------------- 1. 建演练目录并拷生产副本
Step '1. 拷生产树副本（排除 logs/ —— 1.2G，与迁移无关）'
if ($Cleanup) {
    Invoke-Rsh "cd $RehDir 2>/dev/null && docker compose -p xianyu-l4-rehearsal down 2>&1 | tail -2; rm -rf $RehDir; echo cleaned" | Write-Host
    Ok '演练目录已清理'
    exit 0
}
# ★ NAS 是 BusyBox 环境：没有 rsync，tar 也只支持 -X（不支持 --exclude）
$copy = @"
rm -rf $RehDir && mkdir -p $RehDir
cat > /tmp/_reh_copy_ex.txt <<'EOF'
./logs
EOF
cd $ProdDir && tar -cf - -X /tmp/_reh_copy_ex.txt . | tar -C $RehDir -xf -
du -sh $RehDir
ls -l $RehDir/data/xianyu_data.db $RehDir/global_config.yml
"@
Invoke-Rsh $copy | Write-Host
Ok '生产副本就绪（含 data/ 与 global_config.yml，不含 1.2G 的 logs/）'

# ---------------------------------------------------------------- 2. 覆盖 L4 运行时文件（**只写不删**）
Step '2. 同步 L4 运行时文件（tar 加量覆盖；受保护路径只写不删）'
$excl = @'
./data
./logs
./backups
./browser_data
./global_config.yml
./.git
./__pycache__
./static/uploads
./docs
./*.log
./_cl.py
./_cl2.py
./_ins2.py
./_ins3.py
./_probelive.py
./_res.py
./_res2.py
'@
$sync = @"
cat > /tmp/_reh_sync_ex.txt <<'EOF'
$($excl.Trim())
EOF
cd $L4Dir && tar -cf - -X /tmp/_reh_sync_ex.txt . | tar -C $RehDir -xf - && echo SYNC_OK
ls $RehDir/conn $RehDir/services $RehDir/api | head -12
"@
Invoke-Rsh $sync | Write-Host
Ok 'L4 代码已覆盖（保留 data/ 与 global_config.yml；browser_data 用副本自带的）'

# ---------------------------------------------------------------- 3. 降险：cookie 置空
Step '3. cookie 处置（默认置空，避免演练里用真身份连闲鱼）'
if ($KeepCookies) {
    Warn '按 -KeepCookies 保留原始 cookie —— 应用可能发起真实登录'
} else {
    # ★ NAS 主机上没有 python3 → 用镜像自身跑一次性容器改库（stdin 喂脚本，避开引号地狱）
    $neutralize = @"
import sqlite3
c = sqlite3.connect('/data/xianyu_data.db')
n = c.execute('SELECT COUNT(*) FROM cookies').fetchone()[0]
c.execute('UPDATE cookies SET value = ?', ('',))
c.commit()
print('cookies rows=%d, cleared lengths=%s' % (n, [r[0] for r in c.execute('SELECT LENGTH(value) FROM cookies')]))
"@
    Invoke-Rsh ("docker run --rm -i -v $RehDir/data:/data --entrypoint python3 xianyu-l4-base:prod - <<'PY_EOF'`n$neutralize`nPY_EOF") | Write-Host
    Ok 'cookie 已置空（行保留、表形状不变）'
}

# ---------------------------------------------------------------- 4. 生成演练 compose
Step "4. 生成演练 compose（工程/容器 xianyu-l4-rehearsal，端口 $WebPort/$VncPort）"
$compose = @"
services:
  xianyu-l4-rehearsal:
    image: xianyu-l4-base:prod
    container_name: xianyu-l4-rehearsal
    restart: 'no'
    init: true
    user: '0:0'
    entrypoint:
      - /bin/bash
      - '-c'
      - dos2unix /app/entrypoint.sh 2>/dev/null || true; bash /app/entrypoint.sh
    # ★ 与生产一致：host 网络 + 原端口（生产容器已停用，8090/8092 归演练用）
    #   注意：不再用 ports 映射 —— 那样会与"宿主机上别的进程占用"互相干扰，
    #   而且我上一版正因 '$WebPort:8090' 被当成作用域限定变量而写成空串，up 直接失败。
    network_mode: host
    volumes:
      - ./data:/app/data:rw
      - ./logs:/app/logs:rw
      - ./global_config.yml:/app/global_config.yml:ro
      - .:/app:rw
    environment:
      - USE_XVFB=true
      - ENABLE_HEADFUL=true
      - ENABLE_VNC=true
      - VNC_PORT=8092
      - DISPLAY=:99
      - API_PORT=8090
      - API_HOST=0.0.0.0
      - PYTHONUNBUFFERED=1
      - TZ=Asia/Shanghai
      - DB_PATH=/app/data/xianyu_data.db
      - LOG_LEVEL=INFO
      - RELOAD=false
      - ADMIN_USERNAME=admin
      - ADMIN_PASSWORD=admin123
      - JWT_SECRET_KEY=l4-rehearsal-only-secret
      - MULTIUSER_ENABLED=false
      - USER_REGISTRATION_ENABLED=false
      - EMAIL_VERIFICATION_ENABLED=false
      - CAPTCHA_ENABLED=false
      - AUTO_REPLY_ENABLED=false
      - AUTO_DELIVERY_ENABLED=false
      - AI_REPLY_ENABLED=false
    healthcheck:
      test:
        - CMD
        - curl
        - '-f'
        - http://localhost:8090/health
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
"@
Invoke-Rsh ("cat > $RehDir/docker-compose-rehearsal.yml <<'YAML_EOF'`n$compose`nYAML_EOF`nhead -3 $RehDir/docker-compose-rehearsal.yml; grep container_name $RehDir/docker-compose-rehearsal.yml") | Write-Host
Ok 'compose 已写入演练目录'

# ---------------------------------------------------------------- 5. 启动并验证迁移
Step '5. 启动演练容器并验证 1.8 迁移'
Invoke-Rsh "cd $RehDir && docker compose -f docker-compose-rehearsal.yml -p xianyu-l4-rehearsal up -d 2>&1 | tail -2; sleep 35; docker ps --filter name=xianyu-l4-rehearsal --format '{{.Status}}'" 900 | Write-Host
Step '5.1 日志：迁移是否按预期执行'
Invoke-Rsh "docker logs xianyu-l4-rehearsal 2>&1 | grep -E 'db_version|1\.8|notification_channels|CHECK' | tail -10" | Write-Host
Step '5.2 迁移后库状态（在演练容器内只读复核）'
$check = @'
import sqlite3
c = sqlite3.connect('file:/app/data/xianyu_data.db?mode=ro', uri=True)
ddl = (c.execute('SELECT sql FROM sqlite_master WHERE name=?', ('notification_channels',)).fetchone() or [''])[0]
print('db_version:', c.execute('SELECT value FROM system_settings WHERE key=?', ('db_version',)).fetchone())
print('CHECK has serverchan3:', 'serverchan3' in ddl)
print('channels:', c.execute('SELECT id, name, type FROM notification_channels').fetchall())
print('bindings:', c.execute('SELECT count(*) FROM message_notifications').fetchone())
print('orders:', c.execute('SELECT count(*) FROM orders').fetchone())
'@
Invoke-Rsh ("docker exec -i xianyu-l4-rehearsal python3 - <<'PY_EOF'`n$check`nPY_EOF") | Write-Host
Step '5.3 健康检查'
Invoke-Rsh "curl -s -m 5 -o /dev/null -w 'http_%{http_code}\n' http://127.0.0.1:$WebPort/health; curl -s -m 5 -o /dev/null -w 'login_page_%{http_code}\n' http://127.0.0.1:$WebPort/ ; docker ps --filter name=xianyu-l4-rehearsal --format '{{.Status}}'" | Write-Host

Write-Host ''
Ok '演练完成。请人工确认上面 5.1/5.2/5.3 三段输出，然后运行：'
Write-Host "  & '$PSCommandPath' -Execute -Cleanup   # 彻底清理演练容器与目录" -ForegroundColor Yellow
