param(
    [ValidateSet("install", "uninstall", "start", "stop")]
    [string]$Action = "install",
    [Parameter(Mandatory = $true)]
    [string]$ExePath,
    [int]$Port = 8000,
    [string]$TaskName = "SiriSamadhiServer"
)

$ErrorActionPreference = "Stop"

function Stop-ServerProcess {
    Get-Process -Name "SiriSamadhiServer" -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

switch ($Action) {
    "install" {
        try {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        } catch {}
        Stop-ServerProcess

        $workDir = Split-Path -Parent $ExePath
        $taskAction = New-ScheduledTaskAction -Execute $ExePath -WorkingDirectory $workDir
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries `
            -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 5 `
            -RestartInterval (New-TimeSpan -Minutes 1)

        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $trigger `
            -Principal $principal `
            -Settings $settings `
            -Description "Siri Samadhi Dhamma School office server" `
            -Force | Out-Null

        Start-ScheduledTask -TaskName $TaskName
        Start-Sleep -Seconds 2

        $deadline = (Get-Date).AddSeconds(30)
        $healthy = $false
        while ((Get-Date) -lt $deadline) {
            try {
                $response = Invoke-WebRequest -UseBasicParsing `
                    -Uri ("http://127.0.0.1:{0}/health" -f $Port) -TimeoutSec 2
                if ($response.StatusCode -eq 200) {
                    $healthy = $true
                    break
                }
            } catch {}
            Start-Sleep -Milliseconds 500
        }
        if (-not $healthy) {
            Write-Warning "The server task was registered but the health check has not answered yet. Check C:\ProgramData\SiriSamadhi\server\data\logs\server.log."
        }
    }
    "stop" {
        try {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        } catch {}
        Stop-ServerProcess
    }
    "start" {
        Start-ScheduledTask -TaskName $TaskName
    }
    "uninstall" {
        try {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        } catch {}
        try {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        } catch {}
        Stop-ServerProcess
    }
}
