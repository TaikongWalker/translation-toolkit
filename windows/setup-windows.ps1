#requires -Version 5.1
<#
.SYNOPSIS
    检查 Windows 上的翻译工具链依赖。

.EXAMPLE
    .\windows\setup-windows.ps1

.EXAMPLE
    .\windows\setup-windows.ps1 -Install
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location -LiteralPath $root

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

function Test-Command([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

$checks = @(
    @{ Name = "python";  Required = $true;  Hint = "winget install -e --id Python.Python.3.12" },
    @{ Name = "xelatex"; Required = $true;  Hint = "winget install -e --id MiKTeX.MiKTeX" },
    @{ Name = "latexmk"; Required = $true;  Hint = "随 MiKTeX / TeX Live 安装" },
    @{ Name = "pandoc";  Required = $false; Hint = "winget install -e --id JohnMacFarlane.Pandoc" }
)

Write-Host ""
Write-Host "翻译工具链 · Windows 环境检查" -ForegroundColor Cyan
Write-Host "工作区：$root"
Write-Host ""

$missing = @()
foreach ($check in $checks) {
    $ok = Test-Command $check.Name
    $label = if ($check.Required) { "必需" } else { "可选" }
    if ($ok) {
        Write-Host ("[OK]   {0,-8} {1}" -f $check.Name, $label) -ForegroundColor Green
    } else {
        Write-Host ("[MISS] {0,-8} {1}   {2}" -f $check.Name, $label, $check.Hint) -ForegroundColor Yellow
        if ($check.Required) { $missing += $check }
    }
}

if ($CheckOnly) {
    Write-Host ""
    Write-Host "仅检查模式，退出码 0。" -ForegroundColor DarkGray
    exit 0
}

if ($missing.Count -eq 0) {
    Write-Host ""
    Write-Host "核心依赖齐全，可以开始：" -ForegroundColor Green
    Write-Host "  windows\new-project.cmd -Name my-book -Title `"书名`""
    Write-Host "  windows\build.cmd -Project projects\my-book"
    Write-Host "  windows\start-dashboard.cmd"
    exit 0
}

if (-not $Install) {
    Write-Host ""
    Write-Host "缺少核心依赖。重新运行并加 -Install 自动安装，或手动执行上面的 winget 命令：" -ForegroundColor Yellow
    Write-Host "  .\windows\setup-windows.ps1 -Install"
    exit 1
}

if (-not (Test-Command "winget")) {
    Write-Host ""
    Write-Host "未找到 winget。请先安装 App Installer，或手动安装上面的依赖。" -ForegroundColor Red
    exit 1
}

foreach ($check in $missing) {
    Write-Host ""
    Write-Host "安装 $($check.Name)…" -ForegroundColor Cyan
    switch ($check.Name) {
        "python"  { winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements }
        "xelatex" { winget install -e --id MiKTeX.MiKTeX --accept-package-agreements --accept-source-agreements }
        "latexmk" { winget install -e --id MiKTeX.MiKTeX --accept-package-agreements --accept-source-agreements }
        default   { Write-Host "请手动安装 $($check.Name)：$($check.Hint)" -ForegroundColor Yellow }
    }
}

Write-Host ""
Write-Host "安装命令已执行。请重开终端，再运行一次检查。" -ForegroundColor Green
exit 0
