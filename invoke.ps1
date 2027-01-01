#!/usr/bin/env pwsh
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)

$ErrorActionPreference = "Stop"
$Python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$SearchPaths = @(Join-Path $PSScriptRoot "src")
$SharedSrc = $env:MTG_SHARED_AUTH_SRC
if (-not [string]::IsNullOrWhiteSpace($SharedSrc)) {
    if (-not (Test-Path -LiteralPath $SharedSrc -PathType Container)) {
        Write-Error "Shared auth source directory not found at '$SharedSrc'. Set MTG_SHARED_AUTH_SRC to the mtg-microsoft-auth src directory."
        exit 1
    }
    $SearchPaths += (Resolve-Path -LiteralPath $SharedSrc).Path
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Python = (Get-Command py -ErrorAction SilentlyContinue).Source
}
if (-not $Python) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $Python) {
    Write-Error "Python not found."
    exit 1
}

$OriginalPythonPath = $env:PYTHONPATH
if ($OriginalPythonPath) {
    $SearchPaths += $OriginalPythonPath
}
try {
    $env:PYTHONPATH = $SearchPaths -join [IO.Path]::PathSeparator
    & $Python -m todo @Arguments
} finally {
    $env:PYTHONPATH = $OriginalPythonPath
}
exit $LASTEXITCODE
