param([switch]$NoBrowser)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

function Test-ArkHealth([string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Wait-ArkHealth([string]$Url, [int]$Seconds) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        if (Test-ArkHealth $Url) { return $true }
        Start-Sleep -Seconds 1
    }
    return (Test-ArkHealth $Url)
}

$modelUrl = "http://127.0.0.1:8080/health"
$webUrl = "http://127.0.0.1:8765/api/health"

if (Test-ArkHealth $modelUrl) {
    Write-Host "Local model is already running (port 8080)."
} else {
    Write-Host "Starting local model in a new window; keep that window open..."
    Start-Process -FilePath (Join-Path $PSScriptRoot "run-local-model.cmd") -WorkingDirectory $root | Out-Null
    if (-not (Wait-ArkHealth $modelUrl 150)) {
        throw "Local model did not become ready on port 8080. Check the model window for errors."
    }
    Write-Host "Local model is ready."
}

if (Test-ArkHealth $webUrl) {
    Write-Host "Knowledge Ark web server is already running (port 8765)."
} else {
    Write-Host "Starting Knowledge Ark web server in a new window; keep that window open..."
    Start-Process -FilePath (Join-Path $PSScriptRoot "run.cmd") -ArgumentList "serve", "--port", "8765" -WorkingDirectory $root | Out-Null
    if (-not (Wait-ArkHealth $webUrl 45)) {
        throw "Knowledge Ark did not become ready on port 8765. Check the web window for errors."
    }
    Write-Host "Knowledge Ark is ready."
}

Write-Host ""
Write-Host "Open: http://127.0.0.1:8765"
Write-Host "Demo login: employee / employee123, manager / manager123, admin / admin123"
if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:8765"
}
