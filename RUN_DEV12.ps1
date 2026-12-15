[CmdletBinding()]
param(
    [switch]$ReviewAndRun,
    [switch]$Recover,
    [string]$PythonExe
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'R4_Launcher.ps1')
$mode = 'clean'
if ($Recover) { $mode = 'recover' }
$extra = @('--mode',$mode)
if ($ReviewAndRun) { $extra += '--review-and-run' }
Invoke-Team98Run -Executable $PythonExe -Extra $extra
exit $LASTEXITCODE
