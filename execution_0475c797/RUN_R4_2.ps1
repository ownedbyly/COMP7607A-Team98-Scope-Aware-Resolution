param([switch]$Offline, [string]$PythonExe="python")
$ErrorActionPreference="Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach($line in (Get-Content -LiteralPath ".\CODE.sha256")) {
        $name=$line.Substring(66)
        $sha=[System.Security.Cryptography.SHA256]::Create()
        try {
            $hash=[BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes((Join-Path $PSScriptRoot $name)))).Replace('-','')
            if ($hash -ne $line.Substring(0,64)) {throw "Source mismatch $name"}
        } finally { $sha.Dispose() }
    }
    $params=@("-B","-X","utf8","resume.py")
    if ($Offline) {$params+="--offline"}
    Write-Host "Team 98 | Development only | Checking archives and running offline regression tests..."
    & $PythonExe @params
    if ($LASTEXITCODE -ne 0) { throw "Stopped safely. Keep the journal. Exit code $LASTEXITCODE" }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    if (-not $Offline -and [Environment]::UserInteractive) { [void](Read-Host "Stopped. Press Enter to close") }
    throw
} finally {
    Pop-Location
}
