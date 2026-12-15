[CmdletBinding()]
param(
    [switch]$Execute,
    [string]$SourceRun
)

$ErrorActionPreference = 'Stop'
$Python = Get-Command python -ErrorAction Stop
$Script = Join-Path $PSScriptRoot 'r4_continuation.py'

if (-not (Test-Path -LiteralPath $Script -PathType Leaf)) {
    throw "Missing continuation script: $Script"
}

$PyArgs = @($Script)
if ($SourceRun) {
    $PyArgs += @('--source-run', $SourceRun)
}
if ($Execute) {
    $PyArgs += '--execute'
}

Write-Host ''
Write-Host 'R4 continuation launcher' -ForegroundColor Cyan
Write-Host 'Default: offline plan only. Use -Execute only after reviewing the plan.'
Write-Host 'Ollama is not used. No automatic retries.'
Write-Host ''

& $Python.Source -X utf8 -B @PyArgs
exit $LASTEXITCODE
