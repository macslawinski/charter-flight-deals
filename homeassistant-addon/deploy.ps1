# Copy the Anex add-on and current code to Home Assistant OS over the Samba share add-on.
#   powershell -File homeassistant-addon\deploy.ps1 [-WithEnv]
# -WithEnv also writes DATABASE_URL from the local .env to config/charter-flight-deals/.env.
param([switch]$WithEnv, [string]$HaHost = "homeassistant.local")
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot
$addon = "\\$HaHost\addons\charter-anex"

New-Item -ItemType Directory -Force $addon | Out-Null
Copy-Item "$PSScriptRoot\config.yaml", "$PSScriptRoot\Dockerfile", "$repo\pyproject.toml" $addon -Force
# run.sh must keep Unix line endings or the container fails with "not found"
[IO.File]::WriteAllText("$addon\run.sh", ([IO.File]::ReadAllText("$PSScriptRoot\run.sh") -replace "`r`n", "`n"))
foreach ($dir in "ingest", "config") {
    robocopy "$repo\$dir" "$addon\$dir" /MIR /XD __pycache__ opendata /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy $dir failed ($LASTEXITCODE)" }
}

if ($WithEnv) {
    $data = "\\$HaHost\config\charter-flight-deals"
    New-Item -ItemType Directory -Force $data | Out-Null
    # only DATABASE_URL: other local secrets (cookies, tokens) stay on this PC
    $keep = Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -match '^\s*DATABASE_URL=' }
    if (-not $keep) { throw "DATABASE_URL not found in $repo\.env" }
    [IO.File]::WriteAllText("$data\.env", (($keep -join "`n") + "`n"))
}
Write-Host "OK: $addon. In HA: Apps -> Store -> ... -> Check for updates -> Charter deals - Anex ingest (Local) -> Install / Rebuild."
