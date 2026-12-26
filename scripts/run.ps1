#requires -Version 5.1
# Knowledge Ark launcher for Windows: find Python 3.10+ and forward all arguments.
# Keep this file ASCII-only so Windows PowerShell 5.1 reads it correctly.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot

function Test-PythonCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [string[]]$Prefix = @()
    )
    try {
        & $Executable @Prefix -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
}

$command = @()
if ($env:KA_PYTHON -and (Test-Path -LiteralPath $env:KA_PYTHON)) {
    $command = @($env:KA_PYTHON)
}
if (-not $command) {
    $venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
    if ((Test-Path -LiteralPath $venvPython) -and (Test-PythonCommand -Executable $venvPython)) {
        $command = @($venvPython)
    }
}
if (-not $command) {
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        foreach ($version in @('-3.12', '-3.13', '-3')) {
            if (Test-PythonCommand -Executable $pyLauncher.Source -Prefix @($version)) {
                $command = @($pyLauncher.Source, $version)
                break
            }
        }
    }
}
if (-not $command) {
    foreach ($name in @('python', 'python3')) {
        $candidate = Get-Command $name -ErrorAction SilentlyContinue
        if ($candidate -and (Test-PythonCommand -Executable $candidate.Source)) {
            $command = @($candidate.Source)
            break
        }
    }
}
if (-not $command) {
    Write-Error 'Python 3.10+ was not found. Install Python or set KA_PYTHON to python.exe.'
    exit 1
}

$oldEncoding = [Console]::OutputEncoding
$oldPythonUtf8 = $env:PYTHONUTF8
$oldPythonIo = $env:PYTHONIOENCODING
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $executable = $command[0]
    $prefix = @()
    if ($command.Count -gt 1) {
        $prefix = $command[1..($command.Count - 1)]
    }
    Push-Location -LiteralPath $repoRoot
    try {
        & $executable @prefix -m knowledge_ark @args
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
finally {
    [Console]::OutputEncoding = $oldEncoding
    $env:PYTHONUTF8 = $oldPythonUtf8
    $env:PYTHONIOENCODING = $oldPythonIo
}
