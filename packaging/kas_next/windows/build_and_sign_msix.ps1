# KAS NEXT Windows x64 MSIX & Authenticode / Trusted Signing Pipeline (M10, G6)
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

function Resolve-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    $kitRoot = "C:\Program Files (x86)\Windows Kits\10\bin"
    if (Test-Path $kitRoot) {
        $found = Get-ChildItem -Path $kitRoot -Filter "signtool.exe" -Recurse -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -like "*\x64\signtool.exe" } |
            Sort-Object FullName -Descending |
            Select-Object -First 1
        if ($found) {
            return $found.FullName
        }
    }
    throw "signtool.exe not found on PATH or in Windows 10/11 SDK."
}

function Verify-SignedBinary {
    param(
        [string]$SignToolPath,
        [string]$BinaryPath,
        [string]$ExpectedThumbprint = ""
    )
    $sig = Get-AuthenticodeSignature -FilePath $BinaryPath
    if (-not $sig.SignerCertificate) {
        throw "No Authenticode SignerCertificate found on $BinaryPath"
    }
    if ($sig.Status -eq "HashMismatch" -or $sig.Status -eq "NotSigned") {
        throw "Authenticode signature integrity failed for ${BinaryPath}: $($sig.Status) ($($sig.StatusMessage))"
    }
    if ($ExpectedThumbprint -and ($sig.SignerCertificate.Thumbprint -ne $ExpectedThumbprint)) {
        throw "Signer thumbprint mismatch on ${BinaryPath}: got $($sig.SignerCertificate.Thumbprint), expected $ExpectedThumbprint"
    }
    $tsInfo = if ($sig.TimeStamperCertificate) { $sig.TimeStamperCertificate.Subject } else { "none" }
    Write-Host "[KAS NEXT] Verified signature on $(Split-Path -Leaf $BinaryPath): Status=$($sig.Status) | Thumbprint=$($sig.SignerCertificate.Thumbprint) | Timestamp=$tsInfo"
    if ($sig.Status -eq "Valid") {
        & $SignToolPath verify /pa /v $BinaryPath
        if ($LASTEXITCODE -ne 0) {
            throw "signtool verify /pa failed for $BinaryPath"
        }
    }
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
foreach ($optionalName in @("pdfium.dll", "kas.exe")) {
    $optPath = Join-Path $ReleaseDir $optionalName
    if (Test-Path $optPath) {
        $filesToSign += $optPath
    }
}

if ($trustedEndpoint -and $trustedAccount -and $trustedProfile) {
    $signTool = Resolve-SignTool
    Write-Host "[KAS NEXT] Signing $($filesToSign.Count) binaries via Microsoft Trusted Signing ($trustedAccount/$trustedProfile)..."
    foreach ($bin in $filesToSign) {
        & $signTool sign /v /fd SHA256 /tr "http://timestamp.acs.microsoft.com" /td SHA256 `
            /dlib "Azure.CodeSigning.Dlib.dll" `
            /dmdf "packaging\kas_next\windows\trusted_signing_metadata.json" `
            $bin
        if ($LASTEXITCODE -ne 0) {
            throw "Microsoft Trusted Signing failed for $bin"
        }
        Verify-SignedBinary -SignToolPath $signTool -BinaryPath $bin
    }
} elseif ($pfxPath -and (Test-Path $pfxPath)) {
    $signTool = Resolve-SignTool
    $pfxCert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(
        $pfxPath,
        $pfxPassword,
        [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet
    )
    try {
        $expectedThumb = $pfxCert.Thumbprint
        Write-Host "[KAS NEXT] Signing $($filesToSign.Count) binaries via Authenticode PFX (Subject=$($pfxCert.Subject), Thumbprint=$expectedThumb)..."

        # Export ONLY the public certificate (.cer, zero private key) alongside the release bundle.
        $publicCerPath = Join-Path $ReleaseDir "kas-next-windows-codesign-public.cer"
        [IO.File]::WriteAllBytes($publicCerPath, $pfxCert.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert))
        Write-Host "[KAS NEXT] Exported public verification certificate: $publicCerPath"

        foreach ($bin in $filesToSign) {
            & $signTool sign /v /fd SHA256 /f $pfxPath /p $pfxPassword `
                /tr "http://timestamp.digicert.com" /td SHA256 $bin
            if ($LASTEXITCODE -ne 0) {
                throw "Authenticode PFX signing failed for $bin"
            }
            Verify-SignedBinary -SignToolPath $signTool -BinaryPath $bin -ExpectedThumbprint $expectedThumb
        }
    } finally {
        $pfxCert.Dispose()
    }
} else {
    Write-Host "[KAS NEXT] No signing credentials injected in environment; skipping signing step (dry-run)."
}
