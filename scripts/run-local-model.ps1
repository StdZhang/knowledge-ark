param(
    [int]$Port = 8080,
    [int]$Context = 4096,
    [int]$Threads = 0,
    [string]$Model = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$llamaDir = Join-Path $root "local_models\llama.cpp"

$server = Get-ChildItem -LiteralPath $llamaDir -Recurse -Filter "llama-server.exe" -File -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $server) {
    throw "llama-server.exe was not found under local_models\llama.cpp. See README for local model setup."
}

if (-not $Model) {
    $candidate = Get-ChildItem -LiteralPath (Join-Path $root "local_models") -Filter "*q4_k_m.gguf" -File -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $candidate) {
        throw "No GGUF model was found under local_models. Put a Qwen2.5 GGUF file there first."
    }
    $Model = $candidate.FullName
}

if ($Threads -le 0) {
    $Threads = [Math]::Max(4, [Math]::Min(8, [Environment]::ProcessorCount))
}

Write-Host "Starting local model: http://127.0.0.1:$Port/v1"
Write-Host "Model: $Model"
Write-Host "Context: $Context   Threads: $Threads   (CPU inference)"

& $server.FullName --model $Model --host 127.0.0.1 --port $Port --ctx-size $Context --threads $Threads --parallel 1
