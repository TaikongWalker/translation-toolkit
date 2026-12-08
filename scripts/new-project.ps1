#requires -Version 5.1
<#
.SYNOPSIS
    Create a new translation project from templates/project (delegates to scripts/new_project.py).

.EXAMPLE
    .\scripts\new-project.ps1 -Name yurchak -Title "一切皆永恒，直到不复存在" -Source "D:\books\book.epub"

.EXAMPLE
    .\scripts\new-project.ps1 -Name my-essay -Title "我的文章" -SourceLang en
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Name,

    [string]$Title = "",
    [string]$Subtitle = "",
    [string]$Author = "",
    [string]$Translator = "",
    [string]$SourceLang = "en",
    [string]$Year = (Get-Date -Format "yyyy"),
    [string]$Source = ""
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyArgs = @(
    (Join-Path $scriptDir "new_project.py"),
    "--name", $Name,
    "--title=$Title",
    "--subtitle=$Subtitle",
    "--author=$Author",
    "--translator=$Translator",
    "--source-lang=$SourceLang",
    "--year=$Year"
)
if ($Source) {
    $pyArgs += @("--source", $Source)
}

& python @pyArgs
exit $LASTEXITCODE
