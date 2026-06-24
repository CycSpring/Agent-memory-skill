param(
    [string]$TaskName = 'AgentMemoryDailyIndex',
    [string]$MemoryDir = $(if ($env:AGENT_MEMORY_DIR) { $env:AGENT_MEMORY_DIR } elseif ($env:SESSION_SYNC_MEMORY_DIR) { $env:SESSION_SYNC_MEMORY_DIR } else { 'D:\Notes\memory-session' }),
    [string]$SkillDir = $(Split-Path -Parent (Split-Path -Parent $PSCommandPath)),
    [string]$At = $(if ($env:AGENT_MEMORY_DAILY_INDEX_TIME) { $env:AGENT_MEMORY_DAILY_INDEX_TIME } else { '18:00' }),
    [int]$BatchSize = 8,
    [double]$BatchDelay = $(if ($env:AGENT_MEMORY_DAILY_BATCH_DELAY) { [double]$env:AGENT_MEMORY_DAILY_BATCH_DELAY } else { 1.0 }),
    [switch]$StartNow,
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'

$oldWatcherTask = 'AgentMemoryAutoIndex'
if (Get-ScheduledTask -TaskName $oldWatcherTask -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $oldWatcherTask -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $oldWatcherTask -Confirm:$false
}

Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -like '*\scripts\watch_memory.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

if ($Remove) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task: $TaskName"
    } else {
        Write-Host "Scheduled task not found: $TaskName"
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $MemoryDir)) {
    throw "Memory directory not found: $MemoryDir"
}

$cli = Join-Path $SkillDir 'scripts\memory_cli.py'
if (-not (Test-Path -LiteralPath $cli)) {
    throw "memory_cli.py not found: $cli"
}

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    throw 'python was not found on PATH.'
}

$tempDir = if ($env:AGENT_MEMORY_TEMP) { $env:AGENT_MEMORY_TEMP } else { 'D:\Temp\agent-memory' }
if (-not (Test-Path -LiteralPath $tempDir)) {
    New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
}

$logPath = Join-Path $tempDir 'daily-index.log'
$launcher = Join-Path $tempDir 'agent-memory-daily-index.ps1'
$hiddenLauncher = Join-Path $tempDir 'agent-memory-daily-index-hidden.vbs'

$launcherContent = @"
`$ErrorActionPreference = 'Continue'
`$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(`$false)
`$OutputEncoding = [System.Text.UTF8Encoding]::new(`$false)
`$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
Add-Content -LiteralPath '$logPath' -Encoding UTF8 -Value "[`$stamp] daily index started"
`$output = & '$($python.Source)' '$cli' index --memory-dir '$MemoryDir' --quiet --batch-size $BatchSize --batch-delay $BatchDelay --format json 2>&1
`$exitCode = `$LASTEXITCODE
foreach (`$line in `$output) { Add-Content -LiteralPath '$logPath' -Encoding UTF8 -Value "[`$stamp] `$line" }
`$done = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
Add-Content -LiteralPath '$logPath' -Encoding UTF8 -Value "[`$done] daily index finished with exit code `$exitCode"
exit `$exitCode
"@
Set-Content -LiteralPath $launcher -Encoding UTF8 -Value $launcherContent

$pwsh = Get-Command pwsh -ErrorAction SilentlyContinue
$powershell = if ($pwsh) { $pwsh.Source } else { "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" }
$vbs = @"
Set shell = CreateObject("WScript.Shell")
shell.Run ""$powershell"" -NoProfile -ExecutionPolicy Bypass -File ""$launcher"", 0, False
"@
Set-Content -LiteralPath $hiddenLauncher -Encoding ASCII -Value $vbs

$runAt = [datetime]::ParseExact($At, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\wscript.exe" -Argument ('"{0}"' -f $hiddenLauncher)
$trigger = New-ScheduledTaskTrigger -Daily -At $runAt
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Run agent-memory semantic index once per day." `
    -Force | Out-Null

Write-Host "Installed scheduled task: $TaskName"
Write-Host "Schedule: daily at $At"
Write-Host "Memory directory: $MemoryDir"
Write-Host "Log: $logPath"

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Started scheduled task: $TaskName"
}
