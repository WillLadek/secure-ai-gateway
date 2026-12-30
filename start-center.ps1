$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$pythonExe = if ($pythonCommand) { $pythonCommand.Source } else { $null }
$knownPython = Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python313\python.exe'
if (Test-Path -LiteralPath $knownPython) { $pythonExe = $knownPython }
if (-not $pythonExe) { throw 'Install Python 3.10+ or run command_center.py using your Python executable.' }
foreach ($role in @('CLIENT', 'REVIEWER', 'DEVICE')) {
    $name = 'CENTER_' + $role + '_KEY'
    if (-not [Environment]::GetEnvironmentVariable($name, 'Process')) {
        $key = & $pythonExe -c 'import secrets; print(secrets.token_urlsafe(32))'
        if ($LASTEXITCODE -ne 0) { throw 'Could not run Python.' }
        [Environment]::SetEnvironmentVariable($name, $key.Trim(), 'Process')
    }
}
Write-Host 'Local session credentials (do not screenshot or commit):'
Write-Host "Client:   $env:CENTER_CLIENT_KEY"
Write-Host "Reviewer: $env:CENTER_REVIEWER_KEY"
Write-Host "Device:   $env:CENTER_DEVICE_KEY"
Write-Host 'Open http://127.0.0.1:8001 and paste client/reviewer keys into Connect.'
& $pythonExe command_center.py
