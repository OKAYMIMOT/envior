$Host.UI.RawUI.WindowTitle = "ENVIOR Autonomous Builder — Live Feed"
$statusPath = "C:\Users\miles\ENVIOR\project-inbox\runner_status.json"
$runnerScript = "C:\Users\miles\ENVIOR\scripts\envior_autonomous_runner.py"
$pythonExe = "C:\Users\miles\ENVIOR\.venv\Scripts\python.exe"

while ($true) {
    Clear-Host
    Write-Host "==================================================================" -ForegroundColor DarkYellow
    Write-Host "  ENVIOR AUTONOMOUS BUILDER  |  LIVE EXECUTION CONSOLE" -ForegroundColor Yellow
    Write-Host "==================================================================" -ForegroundColor DarkYellow
    Write-Host "  Controls: [S] Stop Build   [G] Start/Resume Build   [Q] Quit Console" -ForegroundColor Gray
    Write-Host "------------------------------------------------------------------" -ForegroundColor DarkGray

    if (Test-Path $statusPath) {
        try {
            $s = Get-Content $statusPath -Raw | ConvertFrom-Json
            $stateText = if ($s.running) { "RUNNING" } else { "IDLE / STOPPED" }
            $stateColor = if ($s.running) { "Green" } else { "Red" }
            $doneCount = if ($s.completed_prs) { $s.completed_prs.Count } else { 0 }
            $total = if ($s.total_prs) { $s.total_prs } else { 0 }

            $curPr = if ($s.current_pr) { $s.current_pr } else { "None" }
            $modelName = if ($s.local_ollama_model) { $s.local_ollama_model } else { "agy" }
            $l3Count = if ($s.catalog_verified_l3) { $s.catalog_verified_l3 } else { 0 }
            $durSec = if ($s.total_duration_seconds) { $s.total_duration_seconds } else { 0 }
            $inTok = if ($s.total_input_tokens) { $s.total_input_tokens } else { 0 }
            $outTok = if ($s.total_output_tokens) { $s.total_output_tokens } else { 0 }
            $costUsd = if ($s.total_cost_usd) { $s.total_cost_usd } else { 0 }

            Write-Host ("  Status   : " + $stateText) -ForegroundColor $stateColor
            Write-Host ("  Progress : $doneCount / $total PRs") -ForegroundColor Cyan
            Write-Host ("  Current  : " + $curPr) -ForegroundColor White
            Write-Host ("  Model    : " + $modelName + " | L3 Reuse Caps: " + $l3Count) -ForegroundColor Magenta
            Write-Host ("  Time     : " + $durSec + "s | Tokens: " + $inTok + "+" + $outTok + " | Cost: $" + $costUsd) -ForegroundColor Gray
            Write-Host "------------------------------------------------------------------" -ForegroundColor DarkGray
            Write-Host "  LIVE FEED:" -ForegroundColor Yellow
            if ($s.logs) {
                $s.logs | Select-Object -Last 14 | ForEach-Object { Write-Host ("  " + $_) }
            }
        } catch {
            Write-Host "  Reading status..." -ForegroundColor DarkGray
        }
    } else {
        Write-Host "  Waiting for runner_status.json..." -ForegroundColor DarkGray
    }

    for ($i = 0; $i -lt 20; $i++) {
        if ([Console]::KeyAvailable) {
            $key = [Console]::ReadKey($true).Key
            if ($key -eq "S") {
                Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%envior_autonomous_runner.py%'" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
                if (Test-Path $statusPath) {
                    $j = Get-Content $statusPath -Raw | ConvertFrom-Json
                    $j.running = $false
                    $j | ConvertTo-Json -Depth 6 | Set-Content $statusPath -Encoding UTF8
                }
                Write-Host "`n  [STOPPED BY USER]" -ForegroundColor Red
                Start-Sleep -Seconds 1
            } elseif ($key -eq "G") {
                Start-Process $pythonExe -ArgumentList $runnerScript -WindowStyle Hidden
                Write-Host "`n  [STARTED BY USER]" -ForegroundColor Green
                Start-Sleep -Seconds 1
            } elseif ($key -eq "Q") {
                exit 0
            }
        }
        Start-Sleep -Milliseconds 150
    }
}
