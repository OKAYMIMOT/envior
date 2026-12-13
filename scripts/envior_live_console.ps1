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

            Write-Host ("  Status   : " + $stateText) -ForegroundColor $stateColor
            Write-Host ("  Progress : $doneCount / $total PRs") -ForegroundColor Cyan
            Write-Host ("  Current  : " + ($s.current_pr ?? "None")) -ForegroundColor White
            Write-Host ("  Model    : " + ($s.local_ollama_model ?? "agy") + " | L3 Reuse Caps: " + ($s.catalog_verified_l3 ?? 0)) -ForegroundColor Magenta
            Write-Host ("  Time     : " + ($s.total_duration_seconds ?? 0) + "s | Tokens: " + ($s.total_input_tokens ?? 0) + "+" + ($s.total_output_tokens ?? 0) + " | Cost: $" + ($s.total_cost_usd ?? 0)) -ForegroundColor Gray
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
