# KAS NEXT Windows x64 MSIX & Microsoft Trusted Signing Pipeline (M10, G6)
# Strict 7-bit ASCII + CRLF for Windows PowerShell 5.1 & Smart App Control (SAC).
param(
    [Parameter(Mandatory = $false)]
    [string]$ReleaseDir = "apps\kas_app\build\windows\x64\runner\Release",
    [Parameter(Mandatory = $false)]
    [string]$RustDllPath = "rust\target\x86_64-pc-windows-msvc\release\kas_ffi.dll",
    [Parameter(Mandatory = $false)]
    [string]$OutputMsix = "dist\kas_next_x64.msix",
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ReleaseDir)) {
    throw "Windows Release directory not found: $ReleaseDir"
}
if (-not (Test-Path $RustDllPath)) {
    throw "Native Rust FFI DLL not found: $RustDllPath"
}

$targetDll = Join-Path $ReleaseDir "kas_ffi.dll"
Copy-Item -Path $RustDllPath -Destination $targetDll -Force

$requiredFiles = @("kas_app.exe", "kas_ffi.dll")
foreach ($file in $requiredFiles) {
    $full = Join-Path $ReleaseDir $file
    if (-not (Test-Path $full)) {
        throw "Required Windows x64 release artifact missing: $full"
    }
}

Write-Host "[KAS NEXT] Verified Release bundle in $ReleaseDir"

if ($VerifyOnly) {
    exit 0
}

$trustedEndpoint = $env:AZURE_TRUSTED_SIGNING_ENDPOINT
$trustedAccount = $env:AZURE_TRUSTED_SIGNING_ACCOUNT
$trustedProfile = $env:AZURE_TRUSTED_SIGNING_CERT_PROFILE
$pfxPath = $env:KAS_AUTHENTICODE_PFX_PATH
$pfxPassword = $env:KAS_AUTHENTICODE_PFX_PASSWORD

$filesToSign = @(
    (Join-Path $ReleaseDir "kas_app.exe"),
    (Join-Path $ReleaseDir "kas_ffi.dll")
)
$pdfiumDll = Join-Path $ReleaseDir "pdfium.dll"
if (Test-Path $pdfiumDll) {
    $filesToSign += $pdfiumDll
}

if ($trustedEndpoint -and $trustedAccount -and $trustedProfile) {
    Write-Host "[KAS NEXT] Signing binaries via Microsoft Trusted Signing ($trustedAccount/$trustedProfile)..."
    foreach ($bin in $filesToSign) {
        & signtool sign /v /fd SHA256 /tr "http://timestamp.acs.microsoft.com" /td SHA256 `
            /dlib "Azure.CodeSigning.Dlib.dll" `
            /dmdf "packaging\kas_next\windows\trusted_signing_metadata.json" `
            $bin
        if ($LASTEXITCODE -ne 0) {
            throw "Microsoft Trusted Signing failed for $bin"
        }
        & signtool verify /pa /v $bin
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode signature verification failed for $bin"
        }
    }
} elseif ($pfxPath -and (Test-Path $pfxPath)) {
    Write-Host "[KAS NEXT] Signing binaries via Authenticode PFX certificate..."
    foreach ($bin in $filesToSign) {
        & signtool sign /v /fd SHA256 /f $pfxPath /p $pfxPassword `
            /tr "http://timestamp.digicert.com" /td SHA256 $bin
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode PFX signing failed for $bin"
        }
        & signtool verify /pa /v $bin
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode signature verification failed for $bin"
        }
    }
} else {
    Write-Host "[KAS NEXT] No signing credentials injected in environment; skipping signing step (dry-run)."
}
