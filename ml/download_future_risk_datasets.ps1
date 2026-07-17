param(
  [string]$KaggleConfigDir = "$HOME\.kaggle"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$framingham = Join-Path $root "datasets\raw\framingham"
New-Item -ItemType Directory -Force -Path $framingham | Out-Null

Write-Host "Installing Kaggle client (if needed)..."
python -m pip install kaggle
$env:KAGGLE_CONFIG_DIR = $KaggleConfigDir
if (-not (Test-Path (Join-Path $KaggleConfigDir "kaggle.json"))) {
  throw "Kaggle credentials were not found. Create an API token at kaggle.com/settings and save kaggle.json in $KaggleConfigDir."
}

Write-Host "Downloading community Framingham-derived CHD candidate data..."
kaggle datasets download -d noeyislearning/framingham-heart-study -p $framingham --unzip
if ($LASTEXITCODE -ne 0) { throw "Kaggle download failed; candidate data was not prepared." }
python (Join-Path $root "ml\prepare_framingham_chd.py")
if ($LASTEXITCODE -ne 0) { throw "Framingham preparation failed; do not train until this error is corrected." }

Write-Host "Heart candidate dataset prepared. It is not an official FHS release and remains a prototype-only source."
Write-Host "Diabetes and stroke future-risk datasets require approved longitudinal access; import approved downloads into datasets\approved before training."
