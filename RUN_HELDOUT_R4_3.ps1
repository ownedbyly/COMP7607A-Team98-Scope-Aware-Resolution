[CmdletBinding()]
param(
    [string]$SealedDir,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Project = Join-Path $Root 'CURRENT_PROJECT_R4_3'
$DevArchive = Join-Path $Root 'R4_2_DEV_EVIDENCE.zip'

Write-Host 'Team 98 | R4.3 | one-time Held-out evaluation' -ForegroundColor Cyan
Write-Host 'No Ollama. No real email. No automatic retry of an uncertain POST.'
Write-Host 'R4.2 Development evidence is embedded and independently replayed offline.'

if (-not (Test-Path -LiteralPath $DevArchive -PathType Leaf)) {
    throw 'Embedded R4.2 Development evidence archive is missing.'
}
if (-not $CheckOnly) {
    if (-not $SealedDir) {
        $SealedDir = Read-Host 'Enter the local folder containing the sealed Held-out files'
    }
    if (-not (Test-Path -LiteralPath $SealedDir -PathType Container)) {
        throw 'Sealed Held-out folder not found.'
    }
    foreach ($name in @('episodes.jsonl','ground_truth.jsonl','coverage_matrix.csv','SHA256SUMS.txt')) {
        if (-not (Test-Path -LiteralPath (Join-Path $SealedDir $name) -PathType Leaf)) {
            throw "Sealed folder is missing $name"
        }
    }
}

$Python = Get-Command -Name 'python.exe' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $Python) {
    throw 'Python 3.10+ not found. Use Anaconda PowerShell Prompt or specify a Python installation on PATH.'
}
& $Python.Source -B -X utf8 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ is required.' }

Push-Location -LiteralPath $Project
try {
    Write-Host 'Running offline regression tests (no API calls)...' -ForegroundColor Cyan
    & $Python.Source -B -X utf8 -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw 'Offline regression tests failed. No API request was sent.' }
    if ($CheckOnly) {
        & $Python.Source -B -X utf8 .\r4.py --mode heldout
    } else {
        $ResolvedSealed = (Resolve-Path -LiteralPath $SealedDir).Path
        & $Python.Source -B -X utf8 .\r4.py --mode heldout --review-and-run --dev $DevArchive --sealed $ResolvedSealed
    }
    if ($LASTEXITCODE -ne 0) {
        throw "R4.3 stopped with exit code $LASTEXITCODE. Preserve the generated run folder and upload package if one was created."
    }
} finally {
    Pop-Location
}
