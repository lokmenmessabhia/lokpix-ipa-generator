# Builds the iPhone helper (Rust), the portable exe, the installer (if Inno Setup 6 is installed) and SHA256SUMS.txt.
# Usage: powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Python path\to\python.exe] [-Dist folder]
param([string]$Python = "python", [string]$Dist = "dist")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    $version = [regex]::Match((Get-Content ipaconverter.py -Raw), '__version__ = "(.+?)"').Groups[1].Value
    if (Test-Path $Dist) { Remove-Item $Dist -Recurse -Force }

    # Keep this computer's folder names out of the helper.
    $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { "$env:USERPROFILE\.cargo" }
    $separator = [char]0x1f
    $env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$cargoHome=cargo${separator}--remap-path-prefix=$root=lokpix"
    cargo build --release --locked --manifest-path installer-helper\Cargo.toml --target-dir installer-helper\target
    if ($LASTEXITCODE) { throw "Building the iPhone helper failed" }

    New-Item -ItemType Directory -Force build | Out-Null
    & $Python packaging\licenses.py build\THIRD-PARTY-LICENSES.txt
    if ($LASTEXITCODE) { throw "Collecting the licences failed" }

    & $Python -m PyInstaller packaging\lokpix.spec --noconfirm --log-level WARN --distpath $Dist --workpath build
    if ($LASTEXITCODE) { throw "PyInstaller failed" }

    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($iscc) {
        & $iscc /Qp "/DAppVersion=$version" "/DDist=$Dist" packaging\installer.iss
        if ($LASTEXITCODE) { throw "Inno Setup failed" }
    } else {
        Write-Warning "Inno Setup 6 not found: only the portable exe was built."
    }

    Copy-Item build\THIRD-PARTY-LICENSES.txt $Dist
    $sums = Get-ChildItem $Dist\*.exe | ForEach-Object {
        "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $($_.Name)"
    }
    [IO.File]::WriteAllText("$root\$Dist\SHA256SUMS.txt", ($sums -join "`n") + "`n")
    $sums
} finally {
    Pop-Location
}
