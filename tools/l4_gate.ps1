# 一键门禁：AST 契约 → 运行时路由表 → 容器全量用例 → 残留扫描（+ 部署源一致性）
#
# 为什么有这个脚本：交接文档 §1 给的命令要穿过 PowerShell → ssh → 容器 shell 三层，
# 引号、路径、超时都很容易出错（踩坑清单 §7-2 / §7-4）。P7 上线时不该把时间花在拼命令上。
#
# 用法（在仓库根目录或任意位置）：
#     pwsh -File tools\l4_gate.ps1                 # 全量（含 366 用例，约 2 分钟）
#     pwsh -File tools\l4_gate.ps1 -SkipSuite      # 快速模式（只跑契约 + 残留，约 20 秒）
#     pwsh -File tools\l4_gate.ps1 -DeployRoot ''  # 跳过部署源一致性检查（Z: 掉盘时）
#
# 退出码：0 = 四道门禁全绿；1 = 有门禁不过（脚本会明确打印是哪一道）。
[CmdletBinding()]
param(
    [string]$RepoRoot   = (Split-Path -Parent $PSScriptRoot),
    [string]$RshPath    = 'C:\Users\Shigokoro\dsh-work\rsh.ps1',
    [string]$Container  = 'xianyu-auto-reply-l4',
    [string]$SuiteContainer = 'xianyu-l4-test',
    [string]$DeployRoot = 'Z:\_NAS\_config\xianyu-l4',
    [switch]$SkipSuite,
    [int]$TimeoutSec    = 1800
)

$ErrorActionPreference = 'Continue'
$script:results = [ordered]@{}
$script:failures = @()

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

# 部署源一致性（只查最近一次提交改过的**运行时会读到的**文件；Z: 掉盘时跳过而不是误判失败）
#   排除两类不参与容器运行的文件：
#     · docs/          文档，P7 的整树 rsync 会带上，但不影响运行
#       ★ 例外：docs/contract/ 是**测试夹具**（容器用例读那四份 JSON），必须同步
#     · *.ps1          Windows 侧操作工具（容器里不会执行）
if ($DeployRoot -and (Test-Path $DeployRoot)) {
    # ★ core.quotepath=false：git 默认会把非 ASCII 路径**八进制转义**成
    #   "\345\220\257..." 这样的串，Test-Path 会直接报 "Illegal characters in path"。
    #   同一坑在 tools/deploy_reconcile.py 里也踩过（那边用 -z 解决）；这里用配置项关掉转义。
    #   再兜一层：路径里若仍出现引号/转义残留，跳过而不是让整道门禁崩掉。
    $changed = (git -c core.quotepath=false show --name-only --pretty=format: HEAD |
                Where-Object { $_ -and ($_ -notmatch '^"') -and ($_ -notmatch '\\[0-7]{3}') -and
                               (Test-Path -LiteralPath $_) -and
                               ($_ -notmatch '^docs/(?!contract/)') -and ($_ -notmatch '\.ps1$') })
    $mismatch = @()
    foreach ($f in $changed) {
        $deployFile = Join-Path $DeployRoot $f
        if (-not (Test-Path $deployFile)) { $mismatch += "$f (部署源缺失)"; continue }
        if ((Get-FileHash $f -Algorithm MD5).Hash -ne (Get-FileHash $deployFile -Algorithm MD5).Hash) { $mismatch += $f }
    }
    if ($changed.Count -eq 0) {
        Write-Host '  [SKIP] 部署源一致性（最近一次提交没有改动运行时文件）' -ForegroundColor Yellow
    } else {
        Add-Result '部署源一致' ($mismatch.Count -eq 0) $(if ($mismatch.Count) { ($mismatch -join ', ') } else { "最近提交的 $($changed.Count) 个运行时文件在部署源中一致" })
    }
} else {
    Write-Host "  [SKIP] 部署源一致性（找不到 $DeployRoot）" -ForegroundColor Yellow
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
$runtime = (Invoke-Rsh "docker exec -w /app $Container python3 tools/api_contract.py runtime-check 2>&1 | tail -2" 300)
$runtimeLine = ($runtime -split "`n" | Where-Object { $_ -match '运行时基线' } | Select-Object -Last 1)
Write-Host "  $($runtimeLine.Trim())"
Add-Result '运行时路由表' ($runtime -match '运行时基线 206 条 / 当前 206 条') $(if ($runtimeLine) { $runtimeLine.Trim() } else { '未见基线行' })

# ---------------------------------------------------------------- 3. 容器全量用例
if ($SkipSuite) {
    Write-Host ''
    Write-Host '  [SKIP] 容器全量用例（-SkipSuite）' -ForegroundColor Yellow
} else {
    Write-Head '3. 容器全量用例（独立库副本）'
    $mods = (Get-ChildItem (Join-Path $RepoRoot 'tests') -Filter 'test_*.py' |
             ForEach-Object { 'tests.' + $_.BaseName }) -join ' '
    $moduleCount = ($mods -split ' ').Count
    Write-Host "  模块数: $moduleCount（约 90 秒）"
    $suiteCmd = "docker exec $SuiteContainer sh -c 'cp -f /app/data/xianyu_data.db /tmp/l4-test.db'; docker exec -w /app -e DB_PATH=/tmp/l4-test.db $SuiteContainer python3 -m unittest $mods 2>&1 | tail -6"
    $suite = (Invoke-Rsh $suiteCmd $TimeoutSec)
    $ran = ($suite -split "`n" | Where-Object { $_ -match '^Ran \d+ tests' } | Select-Object -Last 1)
    Write-Host "  $($ran.Trim())"
    $ok = ($suite -match '(?m)^OK\s*$') -and ($suite -notmatch 'FAILED')
    Add-Result '容器全量用例' $ok $(if ($ran) { $ran.Trim() } else { '未见 Ran 行' })
}

# ---------------------------------------------------------------- 4. 残留扫描
Write-Head '4. 测试残留扫描（应用库必须为空）'
$residue = (Invoke-Rsh "docker exec -e SQL_LOG_ENABLED=false -w /app $Container python3 tools/check_residue.py 2>/dev/null" 300)
$residueLine = ($residue -split "`n" | Where-Object { $_ -match '残留扫描' } | Select-Object -Last 1)
Write-Host "  $($residueLine.Trim())"
Add-Result '残留为空' ($residue -match '残留扫描:\s*\{\}\s*\(干净\)') $(if ($residueLine) { $residueLine.Trim() } else { '未见残留行' })

# ---------------------------------------------------------------- 汇总
Write-Head '门禁汇总'
foreach ($k in $script:results.Keys) {
    $r = $script:results[$k]
    $color = if ($r.Ok) { 'Green' } else { 'Red' }
    Write-Host ("  {0,-10} {1}" -f $(if ($r.Ok) { 'PASS' } else { 'FAIL' }), $k) -ForegroundColor $color
}
Pop-Location
if ($script:failures.Count -eq 0) {
    Write-Host ''
    Write-Host '  四道门禁全绿 ✓' -ForegroundColor Green
    exit 0
} else {
    Write-Host ''
    Write-Host ("  有门禁不过: " + ($script:failures -join ', ')) -ForegroundColor Red
    exit 1
}
