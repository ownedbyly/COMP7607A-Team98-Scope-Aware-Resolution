[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$RemoteUrl = ""
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

function Invoke-Git {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$GitArgs)
    & git @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Git command failed: git $($GitArgs -join ' ')"
    }
}

Write-Host "`nTeam 98 R4 GitHub publisher" -ForegroundColor Cyan
Write-Host "Project root: $PSScriptRoot"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git was not found. Install Git for Windows, reopen PowerShell, and run this script again."
}

if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot "README.md"))) {
    throw "README.md is missing. Run this script from the extracted Team98_R4_WORK_PACKAGE root."
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot "CURRENT_PROJECT_R4_3"))) {
    throw "CURRENT_PROJECT_R4_3 is missing. The current R4.3 source directory was not found."
}
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot ".git")) {
    throw "A .git directory already exists. This publisher expects a fresh extraction; inspect the existing repository manually rather than overwriting it."
}

# Scan readable project files for common credential formats before staging.
$credentialPatterns = @(
    '\bsk-[A-Za-z0-9_-]{20,}\b',
    '\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b',
    '\bgithub_pat_[A-Za-z0-9_]{20,}\b',
    '(?i)Bearer\s+[A-Za-z0-9._~+/-]{20,}',
    '-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'
)
$textExtensions = @(
    ".py", ".ps1", ".js", ".ts", ".json", ".jsonl", ".md", ".txt",
    ".csv", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".env"
)
$scanFiles = Get-ChildItem -LiteralPath $PSScriptRoot -Recurse -File -Force |
    Where-Object {
        $_.FullName -notmatch '[\\/](\.git|\.venv|venv|__pycache__|node_modules)[\\/]' -and
        $textExtensions -contains $_.Extension.ToLowerInvariant()
    }

$hits = @()
foreach ($file in $scanFiles) {
    $matches = Select-String -LiteralPath $file.FullName -Pattern $credentialPatterns -AllMatches -ErrorAction SilentlyContinue
    if ($matches) {
        foreach ($match in $matches) {
            $hits += "$($file.FullName):$($match.LineNumber)"
        }
    }
}
if ($hits.Count -gt 0) {
    Write-Host "Potential credentials were found:" -ForegroundColor Red
    $hits | ForEach-Object { Write-Host $_ -ForegroundColor Red }
    throw "Publishing stopped. Review these files and remove credentials before continuing."
}

$secretFiles = Get-ChildItem -LiteralPath $PSScriptRoot -Recurse -File -Force |
    Where-Object {
        $_.Name -in @(".env", "id_rsa", "id_ed25519", "credentials.json", "secrets.json") -or
        $_.Extension.ToLowerInvariant() -in @(".pem", ".p12", ".pfx", ".key")
    }
if ($secretFiles) {
    $secretFiles | ForEach-Object { Write-Host $_.FullName -ForegroundColor Red }
    throw "Potential secret files are present. Publishing stopped."
}

if ([string]::IsNullOrWhiteSpace($RemoteUrl)) {
    $RemoteUrl = Read-Host "Paste the empty GitHub repository URL (HTTPS or SSH)"
}
$RemoteUrl = $RemoteUrl.Trim()

if ($RemoteUrl -notmatch '^https://github\.com/[^/]+/[^/]+(?:\.git)?$' -and
    $RemoteUrl -notmatch '^git@github\.com:[^/]+/[^/]+(?:\.git)?$') {
    throw "Remote URL must be a GitHub HTTPS or SSH repository URL."
}

Write-Host "`nChecking whether the GitHub repository is empty..." -ForegroundColor Cyan
$remoteOutput = & git ls-remote $RemoteUrl 2>&1
$remoteExit = $LASTEXITCODE
if ($remoteExit -ne 0) {
    throw "Cannot access the remote repository. Confirm that it exists, is empty, and that GitHub authentication is complete. Details: $remoteOutput"
}
if (-not [string]::IsNullOrWhiteSpace(($remoteOutput | Out-String).Trim())) {
    throw "The remote repository is not empty. Create a new empty repository without a README, .gitignore, or License, then run this script with that URL."
}

Write-Host "`nInitializing local Git repository..." -ForegroundColor Cyan
Invoke-Git init -b main

$gitName = (& git config user.name 2>$null)
if ([string]::IsNullOrWhiteSpace($gitName)) {
    $gitName = Read-Host "Git commit author name"
    if ([string]::IsNullOrWhiteSpace($gitName)) { throw "A Git author name is required." }
    Invoke-Git config user.name $gitName
}
$gitEmail = (& git config user.email 2>$null)
if ([string]::IsNullOrWhiteSpace($gitEmail)) {
    $gitEmail = Read-Host "Git commit email (you may use your GitHub noreply email)"
    if ([string]::IsNullOrWhiteSpace($gitEmail)) { throw "A Git author email is required." }
    Invoke-Git config user.email $gitEmail
}

Invoke-Git remote add origin $RemoteUrl
Invoke-Git add --all

$staged = & git diff --cached --name-only
if ($LASTEXITCODE -ne 0) { throw "Could not inspect staged files." }
if (-not $staged) { throw "No files were staged; nothing to publish." }

Write-Host "`nFiles staged for the first commit:" -ForegroundColor Cyan
$staged | ForEach-Object { Write-Host "  $_" }
Write-Host "`nStaged file count: $(@($staged).Count)"
Write-Host "Remote: $RemoteUrl"
Write-Host "Branch: main"

$confirm = Read-Host "`nType y to create the commit and push these files to GitHub"
if ($confirm -notmatch '^(y|yes)$') {
    Write-Host "Cancelled. No commit or push was performed." -ForegroundColor Yellow
    exit 0
}

Invoke-Git commit -m "Publish Team 98 R4 research package"
Invoke-Git push -u origin main

Write-Host "`nPublished successfully." -ForegroundColor Green
Write-Host "Repository: $($RemoteUrl -replace '\.git$', '')"
Write-Host "Latest commit:"
Invoke-Git log -1 --oneline
