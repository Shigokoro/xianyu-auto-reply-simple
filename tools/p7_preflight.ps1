# P7 上线前自检（**全只读**，不发任何写操作）：一条命令回答"现在能不能开跑"
#
# ⚠️ 历史脚本：P7 早已执行完毕（生产已切到 xianyu-auto-reply-simple），本脚本仅作参考保留。
#    2026-09-17 订正：默认仓库路径仍是改名前的 xianyu-l4、路由数判据写死 216 —— 都会直接报假故障。
#
# 覆盖：NAS 工具可用性 / 生产容器与关键路径 / 本地改动是否被动过 / compose 能否渲染 /
#       磁盘空间 / env 审计 / 依赖审计 / L4 门禁（快速） / 演练脚本安全断言
#
# 用法：
#     & .\tools\p7_preflight.ps1              # 全量自检
#     & .\tools\p7_preflight.ps1 -SkipGate    # 跳过门禁（更快）
#
# 退出码：0 = 全部 PASS/WARN（可进入人工确认）；1 = 有 FAIL（**先修，不要上线**）。
[CmdletBinding()]
param(
    [string]$RshPath   = 'C:\Users\Shigokoro\dsh-work\rsh.ps1',
    [string]$L4Repo    = 'G:\AI\DSH\projectArea_xianyu-auto-reply-simple\xianyu-auto-reply-simple',
    [string]$L4Dir     = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple',
    [string]$ProdDir   = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple-data',
    [string]$ProdEnvDump = 'C:\Users\Shigokoro\dsh-work\_prod_env.txt',
    [int]$TimeoutSec = 900,
    [switch]$SkipGate
)

$ErrorActionPreference = 'Continue'
$script:rows = @()
$script:failed = @()

function Invoke-Rsh([string]$Cmd, [int]$T = 300) {
    $out = (& $RshPath -Cmd $Cmd -TimeoutSec $T 2>&1 | Out-String)
    # ★ rsh.ps1/ssh_run.py 会在输出尾部追加 ---EXIT:N---；不清掉它，任何 -replace '\D','' 都会把 "0" 拼进来
    #   （本脚本第一版就把 29 解析成了 290）
    return ($out -replace '(?s)\s*---EXIT:\d+---\s*$', '')
}
function Num([string]$s) { ($s -replace '[^0-9]', '') }
function Head($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }
function Row($name, $ok, $detail, [switch]$Warn) {
    $tag = if ($Warn) { 'WARN' } elseif ($ok) { 'PASS' } else { 'FAIL' }
    $color = if ($Warn) { 'Yellow' } elseif ($ok) { 'Green' } else { 'Red' }
    $script:rows += [pscustomobject]@{ Tag = $tag; Name = $name; Detail = $detail }
    if (-not $ok -and -not $Warn) { $script:failed += $name }
    Write-Host ("  [{0}] {1}  {2}" -f $tag, $name, $detail) -ForegroundColor $color
}

if (-not (Test-Path $RshPath)) { Write-Host "找不到 rsh 助手: $RshPath" -ForegroundColor Red; exit 1 }
Push-Location $L4Repo

# ---------------------------------------------------------------- 1. NAS 工具可用性
Head '1. NAS 侧工具可用性'
$tools = Invoke-Rsh "for c in tar cp find grep git docker md5sum sed awk du rm touch; do if command -v `$c >/dev/null 2>&1; then echo OK `$c; else echo MISS `$c; fi; done"
$missing = ($tools -split "`n" | Where-Object { $_ -match '^MISS ' }) -join ', '
Row '关键工具齐全' (-not $missing) $(if ($missing) { "缺少: $missing" } else { 'tar/cp/find/grep/git/docker/md5sum/sed/awk/du/rm/touch 全部可用' })
$absent = Invoke-Rsh "for c in rsync python3 sqlite3 ss comm diff; do if command -v `$c >/dev/null 2>&1; then echo HAS `$c; else echo NO `$c; fi; done" | Out-String
Row '已知缺失工具（预期：都缺）' $true ($absent -replace "`r?`n", ' ').Trim()

# ---------------------------------------------------------------- 2. 生产侧状态
Head '2. 生产侧状态（只读）'
$ps = Invoke-Rsh "docker ps -a --filter name=xianyu-auto-reply-simple-data --format '{{.Status}}'" 120
$running = $ps -match 'Up'
Row '生产容器状态' $true $ps.Trim() -Warn:$running
$cnt = Num (Invoke-Rsh "git -C $ProdDir status --porcelain | wc -l" 120)
Row '生产本地改动数（基线 29，变多说明有人动过）' ($cnt -eq '29') "当前 $cnt 处" -Warn:($cnt -ne '29')
$paths = Num (Invoke-Rsh "ls -l $ProdDir/data/xianyu_data.db $ProdDir/data/.secret_encryption.key $ProdDir/global_config.yml 2>&1 | wc -l" 120)
Row '关键路径存在（库/密钥/配置）' ($paths -eq '3') "ls 命中 $paths 行（应为 3）"
$bd = Num (Invoke-Rsh "du -sm $ProdDir/browser_data 2>/dev/null | awk '{print `$1}'" 180)
Row 'browser_data 存在且规模正常（≈348MB）' ([int]$bd -gt 300) "$bd MB"

# ---------------------------------------------------------------- 3. compose 与磁盘
Head '3. compose 渲染与磁盘'
$cc = Invoke-Rsh "cd $ProdDir && docker compose -f docker-compose-cn.yml -p xianyu-auto-reply-simple-data config > /dev/null 2>/tmp/_cc.txt; echo CC_EXIT=`$?" 300
$ccExit = Num (($cc -split "`n" | Where-Object { $_ -match 'CC_EXIT=' } | Select-Object -Last 1))
Row 'compose config 可渲染' ($ccExit -eq '0') "exit=$ccExit"
$df = Num (Invoke-Rsh "df -m /mnt/sda1 | tail -1 | awk '{print `$4}'" 120)
Row '磁盘余量 ≥ 3GB（备份约 520MB）' ([int]$df -gt 3072) "$df MB 可用"
$bkdir = (Invoke-Rsh "ls -d /mnt/sda1/_NAS/_backups 2>/dev/null || echo MISSING" 120).Trim()
Row '备份目录（执行 §1 时会创建）' $true $bkdir -Warn:($bkdir -match 'MISSING')

# ---------------------------------------------------------------- 4. env / 依赖审计
Head '4. env 与依赖审计（只读）'
# 4.1 导出生产 env（只读）再分层核对
Invoke-Rsh "docker inspect xianyu-auto-reply-simple-data --format '{{range .Config.Env}}{{println .}}{{end}}'" 120 | Out-File -FilePath $ProdEnvDump -Encoding ascii
$envOut = (python tools\p7_env_audit.py --prod-env $ProdEnvDump 2>&1 | Out-String)
$envRisk = if ($envOut -match '\[RISK\]') { ($envOut -split "`n" | Where-Object { $_ -match '\[RISK\]' }) -join '; ' } else { '' }
Row 'env 审计：无 A 类风险' (-not $envRisk) $(if ($envRisk) { $envRisk } else { 'A 类=0（B 类 8 个已逐个确认）' })
# 4.2 依赖审计（候选清单已同步到部署源）
if (Test-Path (Join-Path $L4Repo 'tools\deps_candidates.json')) {
    $depOut = (Invoke-Rsh "docker exec -w /app xianyu-auto-reply-simple python3 tools/p7_deps_check.py --check" 300)
    $depOk = $depOut -match 'ok=21 fail=3' -and $depOut -match 'win32gui' -and $depOut -match 'patchright'
    Row '依赖审计：仅 3 个已知受守卫项' $depOk $(if ($depOk) { 'ok=21 / fail=3（win32gui·win32con·patchright，均已确认受守卫）' } else { '结果与基线不符，需人工看' })
} else {
    Row '依赖审计' $false '缺少 tools/deps_candidates.json（先跑 --scan 并同步）'
}

# ---------------------------------------------------------------- 5. L4 门禁（快速）
# ★ 不要用管道去"捕获"别的 .ps1 的输出：子脚本末尾的 exit 会中断管道，捕获到空串 → 误判 FAIL。
#   这里直接跑四条等价检查（自包含，也不受子脚本副作用影响）。
if (-not $SkipGate) {
    Head '5. L4 门禁（快速模式，等价于 gate.ps1 -SkipSuite）'
    $up = Invoke-Rsh "docker ps --filter name=xianyu-auto-reply-simple --format '{{.Status}}'" 120
    Row '容器可用' ($up -match 'Up') $up.Trim()
    $ast = (python tools\api_contract.py check 2>&1 | Out-String)
    Row 'AST 契约' ($ast -match '契约一致') '基线 206 / 现存 191 + 15 工厂运行时注册'
    $rt = Invoke-Rsh "docker exec -w /app xianyu-auto-reply-simple python3 tools/api_contract.py runtime-check 2>&1 | tail -2" 300
    # ★ 判据改成「基线 == 当前」，不再写死数字 —— 写死的 216 早已过期，那条守卫恒 FAIL。
    $rtLine = ($rt -split "`n" | Where-Object { $_ -match '运行时基线' } | Select-Object -Last 1)
    Row '运行时路由表' ($rt -match '运行时基线 (\d+) 条 / 当前 \1 条') $(if ($rtLine) { $rtLine.Trim() } else { '未见基线行' })
    $res = Invoke-Rsh "docker exec -e SQL_LOG_ENABLED=false -w /app xianyu-auto-reply-simple python3 tools/check_residue.py 2>/dev/null" 300
    Row '残留为空' ($res -match '残留扫描:\s*\{\}\s*\(干净\)') $res.Trim()
} else {
    Write-Host "`n=== 5. L4 门禁（已跳过 -SkipGate）===" -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 6. 演练脚本（静态断言 + 干跑）
Head '6. 演练脚本（安全断言与干跑）'
$rehScript = Join-Path $L4Repo 'tools\p7_rehearsal.ps1'
$rehText = Get-Content $rehScript -Raw
$staticOk = ($rehText -match '演练目录不能等于生产目录') -and ($rehText -match '必须带 .rehearsal. 标记') -and ($rehText -match '干跑结束')
Row '脚本内置断言与干跑分支齐全（静态检查）' $staticOk '安全断言 + 干跑提示都在脚本里'
$assertOk = $true
try { & $rehScript -RehDir $ProdDir | Out-Null; $assertOk = $false } catch { }
Row '安全断言：拒绝对生产目录做演练（实跑）' $assertOk '把演练目录指向生产会被拒绝'

# ---------------------------------------------------------------- 汇总
Head '自检汇总'
foreach ($r in $script:rows) {
    $c = switch ($r.Tag) { 'PASS' { 'Green' } 'WARN' { 'Yellow' } default { 'Red' } }
    Write-Host ("  {0,-4} {1}" -f $r.Tag, $r.Name) -ForegroundColor $c
}
Pop-Location
if ($script:failed.Count -eq 0) {
    Write-Host "`n  自检通过：可以进入人工确认环节（P7 的每一步仍需用户明确批准才执行）" -ForegroundColor Green
    exit 0
} else {
    Write-Host "`n  有 FAIL：$($script:failed -join ', ') —— 先修再谈上线" -ForegroundColor Red
    exit 1
}
