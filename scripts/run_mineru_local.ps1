param(
  [Parameter(Mandatory=$true)][string]$InputPdf,
  [Parameter(Mandatory=$true)][string]$OutputDir,
  [string]$Backend = "pipeline",
  [string]$Method = "auto",
  [string]$Device = "cpu",
  [string]$ModelSource = "modelscope"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$mineruExe = Join-Path $root ".venv-mineru\Scripts\mineru.exe"

if (-not (Test-Path $mineruExe)) {
  throw "mineru executable not found: $mineruExe"
}

$runtimeRoot = Join-Path $root ".mineru-runtime"
$null = New-Item -ItemType Directory -Force -Path $runtimeRoot
$env:YOLO_CONFIG_DIR = Join-Path $runtimeRoot "ultralytics"
$env:HF_HOME = Join-Path $runtimeRoot "hf"
$env:MODELSCOPE_CACHE = Join-Path $runtimeRoot "modelscope"
$env:TORCH_HOME = Join-Path $runtimeRoot "torch"

$null = New-Item -ItemType Directory -Force -Path $OutputDir

& $mineruExe -p $InputPdf -o $OutputDir -b $Backend -m $Method -d $Device --source $ModelSource
if ($LASTEXITCODE -ne 0) {
  throw "MinerU exited with code $LASTEXITCODE"
}
