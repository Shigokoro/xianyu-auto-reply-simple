# 一键门禁：AST 契约 → 运行时路由表 → 容器全量用例 → 残留扫描（+ 部署源一致性）
#
# 为什么有这个脚本：交接文档 §1 给的命令要穿过 PowerShell → ssh → 容器 shell 三层，
# 引号、路径、超时都很容易出错（踩坑清单 §7-2 / §7-4）。P7 上线时不该把时间花在拼命令上。
#
# 用法（在仓库根目录或任意位置）：
#     pwsh -File tools\gate.ps1                 # 全量（跑 tests/ 下全部模块，约 2 分钟）
#     pwsh -File tools\gate.ps1 -SkipSuite      # 快速模式（只跑契约 + 残留，约 20 秒）
#
# ★ 用例直接在**生产容器**里跑（不再维护独立测试容器）：库先拷到容器内 /tmp 副本，
#   再用 DB_PATH 指过去 —— 用例永远不碰生产库，第 4 道残留扫描负责证明这一点。
#     pwsh -File tools\gate.ps1 -DeployRoot ''  # 跳过部署源一致性检查（Z: 掉盘时）
#
# 退出码：0 = 门禁通过；1 = 有门禁不过（脚本会明确打印是哪一道）。
# ★ 被判据跳过的项（SKIP）不是通过：它们会在汇总里单独列出并改变最后那句话 ——
#   2026-09-17 之前 SKIP 只打一行黄字、不计入结果，末尾照样打印「四道门禁全绿 ✓」，
#   实际只跑了 6 项 —— 这正是本仓 §0 反复强调的「假绿」。
[CmdletBinding()]
param(
    [string]$RepoRoot   = (Split-Path -Parent $PSScriptRoot),
    [string]$RshPath    = 'C:\Users\Shigokoro\dsh-work\rsh.ps1',
    # ★ 2026-09-16 归置：容器/镜像统一为 xianyu-auto-reply-simple（正式名称）
    [string]$Container  = 'xianyu-auto-reply-simple',
    # ★ 用例直接在**生产容器**里跑（用户 2026-09-16 指示：不再单独维护测试容器）。
    #   隔离手段不变：先把生产库拷到 /tmp 副本，再用 DB_PATH 指过去 —— 用例永远不碰生产库，
    #   跑完第 4 道「残留扫描」会验证生产库仍然为空。
    #   留空即等于 $Container；万一将来又要独立容器，传 -SuiteContainer 覆盖即可。
    [string]$SuiteContainer = '',
    [string]$DeployRoot = 'Z:\_NAS\_config\xianyu-auto-reply-simple',
    [switch]$SkipSuite,
    [int]$TimeoutSec    = 1800
)

$ErrorActionPreference = 'Continue'
$script:results = [ordered]@{}
$script:failures = @()
$script:skipped  = @()

function Write-Head($text) {
    Write-Host ''
    Write-Host ('=' * 78) -ForegroundColor DarkGray
    Write-Host "  $text" -ForegroundColor Cyan
    Write-Host ('=' * 78) -ForegroundColor DarkGray
}

function Add-Result($name, $ok, $detail) {
    $script:results[$name] = [pscustomobject]@{ Ok = [bool]$ok; Detail = $detail }
    if (-not $ok) { $script:failures += $name }
    $tag = if ($ok) { 'PASS' } else { 'FAIL' }
    $color = if ($ok) { 'Green' } else { 'Red' }
    Write-Host ("  [{0}] {1}  {2}" -f $tag, $name, $detail) -ForegroundColor $color
}

function Invoke-Rsh([string]$Cmd, [int]$Timeout = 300) {
    return (& $RshPath -Cmd $Cmd -TimeoutSec $Timeout 2>&1 | Out-String)
}

# ---------------------------------------------------------------- 0. 环境与版本
Write-Head '0. 环境与版本'
if (-not (Test-Path $RshPath)) {
    Write-Host "  [FAIL] 找不到远端助手: $RshPath（用 -RshPath 指定）" -ForegroundColor Red
    exit 1
}
Push-Location $RepoRoot
$head = (git log --oneline -1 | Out-String).Trim()
$dirty = (git status --short | Out-String).Trim()
Write-Host "  仓库 HEAD: $head"
Write-Host ('  工作树   : ' + $(if ($dirty) { "有未提交改动`n$dirty" } else { '干净' }))

$status = (Invoke-Rsh "docker ps --filter name=$Container --format '{{.Status}}'" 120).Trim()
Write-Host "  容器状态 : $status"
Add-Result '容器可用' ($status -match 'Up') $status

# ★ 测试容器必须单独查一次。为什么：它曾被「在生产项目上跑 compose up -d」连带销毁
#   （事件序列 kill -> stop -> die -> destroy），而门禁只查生产容器，于是第 3 道拿到空输出、
#   报成「未见 Ran 行」+ 一个 $ran 空引用异常 —— 看起来像测试失败，实际是容器没了。
#   宁可在这里明确红，也不要让人去猜。
if (-not $SuiteContainer) { $SuiteContainer = $Container }
if ($SuiteContainer -ne $Container) {
    $suiteStatus = (Invoke-Rsh "docker ps --filter name=$SuiteContainer --format '{{.Status}}'" 120).Trim()
    Write-Host "  测试容器 : $suiteStatus"
    Add-Result '测试容器可用' ($suiteStatus -match 'Up') $(if ($suiteStatus) { $suiteStatus } else { "找不到 $SuiteContainer" })
} else {
    Write-Host "  用例容器 : $SuiteContainer（生产容器，库走 /tmp 副本）"
}

# ★ VNC 回归守卫（2026-09-16 修的真实 bug）：Dockerfile-cn 曾漏装 x11vnc，
#   entrypoint 只在启动日志里打一句「VNC 服务器启动失败」就继续 —— 运行时唯一症状是
#   「VNC 连不上」，Xvfb 却照常在跑，排查成本极高。这道检查把它变成一条明确的门禁。
if ($SuiteContainer -eq $Container) {
    $vnc = (Invoke-Rsh "docker exec $Container sh -c 'ls /usr/bin/x11vnc >/dev/null 2>&1 && ps aux | grep -c [x]11vnc || echo 0'" 120).Trim()
    $vncOk = ($vnc -match '^[1-9]')
    Write-Host "  VNC      : x11vnc 进程数=$vnc"
    Add-Result 'VNC 可用' $vncOk $(if ($vncOk) { "x11vnc 在跑（端口 8092）" } else {
        "x11vnc 未运行或未安装 —— 检查 Dockerfile-cn 的 apt 包，以及容器内 /tmp/x11vnc.log" })
}

# 部署源一致性（只查最近一次提交改过的**运行时会读到的**文件；Z: 掉盘时跳过而不是误判失败）
#   排除两类不参与容器运行的文件：
#     · docs/          文档，P7 的整树 rsync 会带上，但不影响运行
#       ★ 例外：docs/contract/ 是**测试夹具**（容器用例读那四份 JSON），必须同步
#     · *.ps1          Windows 侧操作工具（容器里不会执行）
#       ★ 例外：tools/gate.ps1 —— 2026-10-04 起它被**容器用例读**
#         （tests/test_log_paths.py::TestGateIsolatesProductionLogs 断言第 2 道带 XY_LOG_DIR
#          隔离），所以它必须同步；否则用例读的是过期副本，守卫形同虚设。
if ($DeployRoot -and (Test-Path $DeployRoot)) {
    # ★ core.quotepath=false：git 默认会把非 ASCII 路径**八进制转义**成
    #   "\345\220\257..." 这样的串，Test-Path 会直接报 "Illegal characters in path"。
    #   同一坑在 tools/deploy_reconcile.py 里也踩过（那边用 -z 解决）；这里用配置项关掉转义。
    #   再兜一层：路径里若仍出现引号/转义残留，跳过而不是让整道门禁崩掉。
    $changed = (git -c core.quotepath=false show --name-only --pretty=format: HEAD |
                Where-Object { $_ -and ($_ -notmatch '^"') -and ($_ -notmatch '\\[0-7]{3}') -and
                               (Test-Path -LiteralPath $_) -and
                               ($_ -notmatch '^docs/(?!contract/)') -and
                               (($_ -notmatch '\.ps1$') -or ($_ -eq 'tools/gate.ps1')) })
    $mismatch = @()
    foreach ($f in $changed) {
        $deployFile = Join-Path $DeployRoot $f
        if (-not (Test-Path $deployFile)) { $mismatch += "$f (部署源缺失)"; continue }
        if ((Get-FileHash $f -Algorithm MD5).Hash -ne (Get-FileHash $deployFile -Algorithm MD5).Hash) { $mismatch += $f }
    }
    if ($changed.Count -eq 0) {
        Write-Host '  [SKIP] 部署源一致性（最近一次提交没有改动运行时文件）' -ForegroundColor Yellow
        $script:skipped += '部署源一致（最近一次提交未改动运行时文件）'
    } else {
        Add-Result '部署源一致' ($mismatch.Count -eq 0) $(if ($mismatch.Count) { ($mismatch -join ', ') } else { "最近提交的 $($changed.Count) 个运行时文件在部署源中一致" })
    }
} else {
    Write-Host "  [SKIP] 部署源一致性（找不到 $DeployRoot）" -ForegroundColor Yellow
    $script:skipped += "部署源一致（找不到 $DeployRoot）"
}

# ---------------------------------------------------------------- 1. AST 契约门禁
Write-Head '1. AST 契约门禁（本机）'
$contract = (python tools\api_contract.py check 2>&1 | Out-String)
$contractLine = ($contract -split "`n" | Where-Object { $_ -match '契约' } | Select-Object -Last 1)
Write-Host "  $($contractLine.Trim())"
# ★ 这里只写"人类可读的说明"；真正的数字以上面那行 api_contract 的输出为准。
#   第 12 轮订正：原写「现存 196 + 10」，实测是「现存 191 + 15」（191+15=206）。
#   通过判据是 $contract -match '契约一致'，与本说明无关 —— 但过期说明会误导读者。
Add-Result 'AST 契约' ($contract -match '契约一致') '基线 206 / 现存 191 + 15 工厂运行时注册'

# ---------------------------------------------------------------- 2. 运行时路由表门禁
Write-Head '2. 运行时路由表门禁（容器）'
#   ★ 2026-10-04 修（对照复现，非推测）：这一道原来**没带 XY_LOG_DIR**，而 runtime-check 会
#     `import reply_server`（tools/api_contract.py:244）⇒ 模块级 setup_file_logging()
#     （reply_server.py:1187）把 loguru sink 挂到 file_log_collector._LOG_DIR 的**默认值**
#     = /app/logs = **生产日志目录**，于是每跑一次门禁，当天那本生产日志就多出 4 行
#     （文件日志收集器已启动 / Web服务器启动 / register_crud ×3）。
#     实测对照：跑这条命令前生产日志命中数 2，跑完 3（新增 00:23:06.096 一行）；
#     而 00:15:53–00:18:16 那次门禁的 00:15:58 那 4 行就是本道写的。
#     第 3 道（用例）2026-09-17 就隔离了，本道漏了 —— DESIGN-REQUIREMENTS §5「日志也要隔离」。
$runtime = (Invoke-Rsh "docker exec -w /app -e XY_LOG_DIR=/tmp/l4-test-logs $Container python3 tools/api_contract.py runtime-check 2>&1" 300)
$runtimeLine = ($runtime -split "`n" | Where-Object { $_ -match '运行时基线' } | Select-Object -Last 1)
#   ★ 2026-10-12：这一道原来只看「条数对不对」的**文本**（"运行时基线 206 条 / 当前 206 条"）。
#     而 runtime-check 自 2026-10-12 起已把「处理函数绑定」（基线里的 `{"name": ...}`）纳入判据：
#     只赌文本 ⇒ 绑定被换掉（GET /cookies 曾绑到 helper，真处理器成死代码、线上 422）也会绿。
#     现在同时要求：① 条数行正确 ② 退出码 0 ③ 输出里没有「处理器绑定变化」。
$runtimeExit0 = ($runtime -match '---EXIT:0---')
$runtimeRebind = ($runtime -match '处理器绑定变化')
$runtimeDetail = $(if ($runtimeLine) { $runtimeLine.Trim() } else { '未见基线行' })
if (-not $runtimeExit0) { $runtimeDetail += ' · 退出码非 0（见上）' }
if ($runtimeRebind) { $runtimeDetail += ' · 处理器绑定变化（见上）' }
Write-Host "  $runtimeDetail"
Add-Result '运行时路由表' (($runtime -match '运行时基线 206 条 / 当前 206 条') -and $runtimeExit0 -and (-not $runtimeRebind)) $runtimeDetail

# ---------------------------------------------------------------- 3. 容器全量用例
if ($SkipSuite) {
    Write-Host ''
    Write-Host '  [SKIP] 容器全量用例（-SkipSuite）' -ForegroundColor Yellow
    $script:skipped += '容器全量用例（-SkipSuite）'
} else {
    Write-Head '3. 容器全量用例（独立库副本）'
    $mods = (Get-ChildItem (Join-Path $RepoRoot 'tests') -Filter 'test_*.py' |
             ForEach-Object { 'tests.' + $_.BaseName }) -join ' '
    $moduleCount = ($mods -split ' ').Count
    Write-Host "  模块数: $moduleCount（约 90 秒）"
    #   与容器用例同源的问题：测试的 ERROR 原本会写进**当天那本生产日志**（实测约 7,500 行/天）。
    #   DB 走 /tmp 副本之外，日志也一并隔离：-e XY_LOG_DIR=/tmp/l4-test-logs（2026-09-17 加）。
    $suiteCmd = "docker exec $SuiteContainer sh -c 'cp -f /app/data/xianyu_data.db /tmp/l4-test.db'; docker exec -w /app -e DB_PATH=/tmp/l4-test.db -e XY_LOG_DIR=/tmp/l4-test-logs -e XY_TRAJECTORY_DIR=/tmp/l4-test-trajectory $SuiteContainer python3 -m unittest $mods 2>&1 | tail -6"
    $suite = (Invoke-Rsh $suiteCmd $TimeoutSec)
    $ran = ($suite -split "`n" | Where-Object { $_ -match '^Ran \d+ tests' } | Select-Object -Last 1)
    Write-Host "  $(if ($ran) { $ran.Trim() } else { '（没拿到 Ran 行 —— 优先看上一行的「测试容器可用」）' })"
    $ok = ($suite -match '(?m)^OK\s*$') -and ($suite -notmatch 'FAILED')
    Add-Result '容器全量用例' $ok $(if ($ran) { $ran.Trim() } else { '未见 Ran 行' })
}

# ---------------------------------------------------------------- 4. 残留扫描
Write-Head '4. 测试残留扫描（应用库必须为空）'
$residue = (Invoke-Rsh "docker exec -e SQL_LOG_ENABLED=false -w /app $Container python3 tools/check_residue.py 2>/dev/null" 300)
$residueLine = ($residue -split "`n" | Where-Object { $_ -match '残留扫描' } | Select-Object -Last 1)
Write-Host "  $($residueLine.Trim())"
Add-Result '残留为空' ($residue -match '残留扫描:\s*\{\}\s*\(干净\)') $(if ($residueLine) { $residueLine.Trim() } else { '未见残留行' })

# ---------------------------------------------------------------- 收尾：清掉本轮测试日志
#   第 2 / 3 道都把日志写进容器 /tmp/l4-test-logs；跑完删掉，别在 /tmp 里留残留。
#   这是清理、不是判据 —— 失败只提示，不影响门禁结果。
#   注意：Invoke-Rsh 会给输出追加 "---EXIT:n---"，所以要先剔掉它再判断"有没有真输出"，
#   否则这条提示恒真（假阳性）。
$cleanup = ((Invoke-Rsh "docker exec $Container rm -rf /tmp/l4-test-logs" 120 | Out-String) -replace '---EXIT:\d+---', '').Trim()
if ($cleanup) { Write-Host "  （清理 /tmp/l4-test-logs 有输出: $cleanup）" -ForegroundColor Yellow }

# ---------------------------------------------------------------- 汇总
Write-Head '门禁汇总'
foreach ($k in $script:results.Keys) {
    $r = $script:results[$k]
    $color = if ($r.Ok) { 'Green' } else { 'Red' }
    Write-Host ("  {0,-10} {1}" -f $(if ($r.Ok) { 'PASS' } else { 'FAIL' }), $k) -ForegroundColor $color
}
Pop-Location
if ($script:skipped.Count) {
    Write-Host ''
    Write-Host ('  ⚠ 被跳过的项（跳过 ≠ 通过）: ' + ($script:skipped -join ' · ')) -ForegroundColor Yellow
}
if ($script:failures.Count -eq 0) {
    Write-Host ''
    if ($script:skipped.Count) {
        Write-Host ("  门禁通过，但有 $($script:skipped.Count) 项被跳过、未经验证") -ForegroundColor Yellow
    } else {
        Write-Host '  全部门禁通过 ✓' -ForegroundColor Green
    }
    exit 0
} else {
    Write-Host ''
    Write-Host ("  有门禁不过: " + ($script:failures -join ', ')) -ForegroundColor Red
    exit 1
}
