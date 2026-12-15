function Invoke-Team98Run {
    param([string]$Executable, [string[]]$Extra)
    $candidates = @('python.exe','py.exe','python3.exe')
    if ($Executable) { $candidates = @($Executable) }
    foreach ($candidate in $candidates) {
        $app = Get-Command -Name $candidate -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $app) { continue }
        $exe = $app.Source
        $prefix = @()
        if ([System.IO.Path]::GetFileName($exe) -eq 'py.exe') { $prefix = @('-3') }
        & $exe @prefix -X utf8 -B -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
        if ($LASTEXITCODE -ne 0) { continue }
        Push-Location -LiteralPath (Join-Path $PSScriptRoot 'CURRENT_PROJECT')
        try {
            & $exe @prefix -X utf8 -B r4.py @Extra
        } finally {
            Pop-Location
        }
        return
    }
    throw 'Python 3.10+ required. Specify -PythonExe or use Anaconda PowerShell Prompt.'
}
