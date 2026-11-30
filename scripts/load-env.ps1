# Dot-source from the repo root to load .env into the current PowerShell session:
#   . ./scripts/load-env.ps1
$envFile = Join-Path (Split-Path $PSScriptRoot -Parent) ".env"
if (-not (Test-Path $envFile)) { throw ".env not found - copy .env.example to .env first" }
Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$' -and $_ -notmatch '^\s*#') {
        $value = $Matches[2].Trim('"').Trim("'")
        if ($Matches[1] -eq 'DBT_PROFILES_DIR') { $value = (Resolve-Path (Join-Path (Split-Path $envFile) $value)).Path }
        Set-Item -Path "env:$($Matches[1])" -Value $value
    }
}
Write-Host "Loaded $envFile"
