# Builds the portable exe, the installer (if Inno Setup 6 is installed) and SHA256SUMS.txt.
# Usage: powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Python path\to\python.exe]
param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    $version = [regex]::Match((Get-Content ipaconverter.py -Raw), '__version__ = "(.+?)"').Groups[1].Value
    if (Test-Path dist) { Remove-Item dist -Recurse -Force }

    & $Python -m PyInstaller packaging\lokpix.spec --noconfirm --clean --log-level WARN --distpath dist --workpath build
    if ($LASTEXITCODE) { throw "PyInstaller failed" }

    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($iscc) {
        & $iscc /Qp "/DAppVersion=$version" packaging\installer.iss
        if ($LASTEXITCODE) { throw "Inno Setup failed" }
    } else {
        Write-Warning "Inno Setup 6 not found: only the portable exe was built."
    }

    $sums = Get-ChildItem dist\*.exe | ForEach-Object {
        "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $($_.Name)"
    }
    [IO.File]::WriteAllText("$root\dist\SHA256SUMS.txt", ($sums -join "`n") + "`n")
    $sums
} finally {
    Pop-Location
}
