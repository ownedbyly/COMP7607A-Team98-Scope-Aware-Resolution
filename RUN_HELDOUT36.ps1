[CmdletBinding()]
param(
    [switch]$ReviewAndRun,
    [string]$DevRun,
    [string]$SealedDir,
    [string]$PythonExe
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'R4_Launcher.ps1')
$extra = @('--mode','heldout')
if ($ReviewAndRun) {
    if (-not $DevRun -or -not $SealedDir) { throw 'Specify -DevRun and -SealedDir on the local machine.' }
    $extra += @('--review-and-run','--dev',(Resolve-Path -LiteralPath $DevRun).Path,'--sealed',(Resolve-Path -LiteralPath $SealedDir).Path)
}
Invoke-Team98Run -Executable $PythonExe -Extra $extra
exit $LASTEXITCODE
