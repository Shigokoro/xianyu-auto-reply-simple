# L4 部署推送：把仓库文件推送到 NAS 部署目录，并逐个 md5 校验。
#
# 为什么不用 rsync：NAS 是 BusyBox（无 rsync），且部署目录里 data/logs/browser_data
# 属受保护路径，绝不能被覆盖。这里只推"点名的文件"，逐个 push + md5 对比。
#
# 用法：
#   pwsh -File tools\push.ps1                      # 推默认清单
#   pwsh -File tools\push.ps1 -Files 'XianyuAutoAsync.py','config.py'
#   pwsh -File tools\push.ps1 -DeployRoot '\\10.0.0.1\...'   # 反斜杠 UNC（可选，仅用于校验）
[CmdletBinding()]
param(
    [string]$RepoRoot  = (Split-Path -Parent $PSScriptRoot),
    [string]$DeployRoot = '/mnt/sda1/_NAS/_config/xianyu-auto-reply-simple',
    [string]$RshPath   = 'C:\Users\Shigokoro\dsh-work\rsh.ps1',
    [string]$PutPath   = 'C:\Users\Shigokoro\dsh-work\ssh_put.py',
    [string[]]$Files = @(
        'XianyuAutoAsync.py',
        'config.py',
        'global_config.yml',
        'db_manager.py',
        'kernel/slider_stealth.py',
        'utils/notification_dispatcher.py',
        'static/index.html',
        'static/js/app.js',
        'static/lib/chart.js/chart.min.js',
        'static/version.txt',
        'tools/l4_cutover_check.py',
        'tools/l4_strip_remote.py',
        'tests/test_no_third_party.py'
    )
)

$ErrorActionPreference = 'Continue'
# 从 rsh.ps1 里取连接参数，避免在本脚本里再写一遍口令
$rshText = Get-Content $RshPath -Raw
$m = [regex]::Match($rshText, 'python\s+\S+\s+([0-9\.]+)\s+(\S+)\s+(\S+)\s+"')
if (-not $m.Success) { throw "无法从 $RshPath 解析主机/账号/口令" }
$host_, $user, $pw = $m.Groups[1].Value, $m.Groups[2].Value, $m.Groups[3].Value

$ok = 0; $bad = @()
foreach ($f in $Files) {
    $local = Join-Path $RepoRoot ($f -replace '/', '\')
    if (-not (Test-Path $local)) { $bad += "$f (本地缺失)"; continue }
    $remote = "$DeployRoot/$f"
    $localMd5 = (Get-FileHash $local -Algorithm MD5).Hash.ToLower()
    $out = & python $PutPath $host_ $user $pw $local $remote 2>&1 | Out-String
    $remoteMd5 = (& $RshPath -Cmd "md5sum $remote" -TimeoutSec 120 2>&1 | Out-String).Trim().Split(' ')[0]
    if ($remoteMd5 -eq $localMd5) {
        Write-Host ("  [OK]   {0,-42} {1}" -f $f, $localMd5) -ForegroundColor Green
        $ok++
    } else {
        Write-Host ("  [FAIL] {0,-42} local={1} remote={2}" -f $f, $localMd5, $remoteMd5) -ForegroundColor Red
        $bad += "$f (md5 不一致 $localMd5 vs $remoteMd5)"
    }
}
Write-Host ("推送完成：{0}/{1} 一致" -f $ok, $Files.Count)
if ($bad.Count) { Write-Host ("失败：" + ($bad -join '; ')) -ForegroundColor Red; exit 1 }
exit 0
