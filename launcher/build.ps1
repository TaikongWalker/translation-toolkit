$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $csc)) {
    Write-Host "[ERROR] csc.exe not found: $csc" -ForegroundColor Red
    exit 1
}

$source = Join-Path $PSScriptRoot "DashboardLauncher.cs"
$output = Join-Path $root "dashboard.exe"

& $csc /nologo /target:winexe /codepage:65001 /out:$output `
    /reference:System.Windows.Forms.dll /reference:System.Drawing.dll $source

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "[OK] $output" -ForegroundColor Green
