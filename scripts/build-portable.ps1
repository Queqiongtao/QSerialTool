param(
    [switch]$SkipChecks
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Virtual environment not found: $Python"
}

Push-Location $Root
try {
    if (-not $SkipChecks) {
        & $Python scripts\check_docs_sync.py --working-tree
        if ($LASTEXITCODE -ne 0) { throw "Documentation sync check failed." }
        & $Python -m ruff format --check .
        if ($LASTEXITCODE -ne 0) { throw "Ruff format check failed." }
        & $Python -m ruff check .
        if ($LASTEXITCODE -ne 0) { throw "Ruff check failed." }
        $env:QT_QPA_PLATFORM = "offscreen"
        & $Python -m pytest
        if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
    }

    & $Python -m PyInstaller --clean --noconfirm "packaging\qserialtool_onedir.spec"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller portable build failed." }

    $PortableDir = Join-Path $Root "dist\QSerialTool-portable"
    $Artifact = Join-Path $PortableDir "QSerialTool.exe"
    if (-not (Test-Path -LiteralPath $Artifact)) {
        throw "Expected artifact was not produced: $Artifact"
    }
    $Hash = (Get-FileHash -LiteralPath $Artifact -Algorithm SHA256).Hash.ToLowerInvariant()
    "$Hash  QSerialTool.exe" | Set-Content -LiteralPath "$Artifact.sha256" -Encoding ascii

    $Zip = Join-Path $Root "dist\QSerialTool-portable.zip"
    if (Test-Path -LiteralPath $Zip) {
        Remove-Item -LiteralPath $Zip -Force
    }
    Compress-Archive -Path (Join-Path $PortableDir "*") -DestinationPath $Zip -CompressionLevel Optimal
    $ZipHash = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
    "$ZipHash  QSerialTool-portable.zip" | Set-Content -LiteralPath "$Zip.sha256" -Encoding ascii

    Write-Output "Built: $Artifact"
    Write-Output "Portable folder: $PortableDir"
    Write-Output "Portable zip: $Zip"
    Write-Output "Exe SHA256: $Hash"
    Write-Output "Zip SHA256: $ZipHash"
}
finally {
    Pop-Location
}
