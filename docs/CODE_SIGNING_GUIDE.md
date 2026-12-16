# Hướng dẫn Tạo, Quản lý & Ký số Phát hành cho KAS NEXT (Windows & Android)

> Tài liệu này hướng dẫn từng bước cách tạo/đăng ký chứng chỉ ký số (**Code Signing**) cho **Windows 10/11 x64** và **Android APK**, chuyển đổi an toàn sang **GitHub Actions Secrets**, và kích hoạt quy trình phát hành tự động [`kas-next-release.yml`](../.github/workflows/kas-next-release.yml).

---

## Tổng quan nhanh: Nền tảng nào cần loại chữ ký nào?

| Nền tảng | Trạng thái hiện tại của repo | Loại chứng chỉ khuyến nghị | Secret GitHub Actions |
| :--- | :--- | :--- | :--- |
| **Windows 10/11 (x64)** | *Chưa nạp secret ký số* | **1. Microsoft Trusted Signing** *(khuyến nghị cho Smart App Control)*<br>**2. Authenticode PFX** từ CA công cộng (Sectigo/DigiCert/SSL.com/Certum)<br>**3. Self-Signed PFX** *(chỉ thử nghiệm nội bộ)* | `AZURE_TRUSTED_SIGNING_*` **hoặc** `KAS_AUTHENTICODE_PFX_B64` + `KAS_AUTHENTICODE_PFX_PASSWORD` |
| **Android (API 26–35)** | **ĐÃ CÓ SẴN & ĐANG HOẠT ĐỘNG** (`SHA-1: FF:D4:BA:CE:...`) | **Java Keystore (`.jks` / `.p12`) cố định vĩnh viễn** cho `io.github.kariusnocr.kas` | `KAS_ANDROID_KEYSTORE_B64`, `KAS_ANDROID_KEYSTORE_PASS`, `KAS_ANDROID_KEY_ALIAS`, `KAS_ANDROID_KEY_PASS` |

---

## Phần 1 — Tạo Chữ ký số cho Windows 10/11 (x64)

### Cách 1 (Khuyến nghị cho phát hành công khai & Windows 11 Smart App Control): Microsoft Trusted Signing (Azure Artifact Signing)

Đây là phương án chính thức đã chốt cho KAS NEXT vì **vượt qua ngay Smart App Control (SAC)** và **Windows SmartScreen** với chi phí thấp (~$9.99/tháng) mà không cần giữ khóa riêng trong file `.pfx`.

1. **Tạo tài khoản Microsoft Azure** tại [portal.azure.com](https://portal.azure.com) (bật xác thực 2 lớp MFA).
2. **Tạo tài nguyên `Trusted Signing Account`** (tên mới trên Azure là *Artifact Signing*):
   - Chọn **Subscription** → **Resource Group** (ví dụ `rg-kas-signing`) → **Region** gần nhất hỗ trợ (ví dụ `East US` / `West Europe`) → **Pricing tier: Basic**.
   - Ghi lại **Endpoint URL** (ví dụ: `https://eus.codesigning.azure.net`) và **Account Name** (ví dụ: `kas-trusted-signing`).
3. **Xác minh danh tính (`Identity Validation`):**
   - Trong Trusted Signing Account → **Identity validations** → chọn **New identity** → chọn **Individual Developer** (cá nhân) hoặc **Organization** (tổ chức).
   - Hoàn tất xác minh giấy tờ tùy thân (CCCD/Hộ chiếu theo hướng dẫn của Microsoft, thường duyệt trong 1–3 ngày làm việc).
4. **Tạo Certificate Profile:**
   - Vào **Certificate profiles** → **Create** → chọn loại **`PublicTrust`** → gắn Identity vừa được duyệt → đặt tên profile (ví dụ: `kas-public-trust`).
5. **Cấp quyền ký cho CI (RBAC):**
   - Trong Trusted Signing Account → **Access control (IAM)** → gán vai trò **`Trusted Signing Certificate Profile Signer`** cho tài khoản/Service Principal (App Registration) dùng trong GitHub Actions.
6. **Nạp 3 biến bí mật vào GitHub Repository Secrets** (`Settings → Secrets and variables → Actions → New repository secret`):
   - `AZURE_TRUSTED_SIGNING_ENDPOINT` = `https://<region>.codesigning.azure.net`
   - `AZURE_TRUSTED_SIGNING_ACCOUNT` = `<tên-trusted-signing-account>`
   - `AZURE_TRUSTED_SIGNING_CERT_PROFILE` = `<tên-certificate-profile>`
   - *(Lưu ý: cần cấu hình đăng nhập Azure bằng `azure/login@v2` kèm `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` nếu chạy trực tiếp từ GitHub Actions.)*

---

### Cách 2 (Chứng chỉ Authenticode `.pfx` từ CA công cộng)

Nếu bạn đã mua chứng chỉ Code Signing từ CA uy tín (**Certum, Sectigo, DigiCert, SSL.com, GlobalSign** — lưu ý từ 06/2023 hầu hết CA yêu cầu token USB HSM hoặc Cloud HSM):

1. Nếu bạn có tệp chứng chỉ `.pfx` hợp lệ kèm mật khẩu, mã hóa tệp `.pfx` sang chuỗi **Base64 1 dòng** trên Windows PowerShell:
   ```powershell
   # Chạy trong PowerShell trên máy cá nhân (KHÔNG chạy trong thư mục Git)
   $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\secure\kas_codesign.pfx"))
   Set-Clipboard -Value $b64
   Write-Host "Da sao chep Base64 vao Clipboard (do dai: $($b64.Length) ky tu)"
   ```
   *(Hoặc trên Linux/macOS: `base64 -w 0 kas_codesign.pfx`)*
2. Nạp 2 secret vào **GitHub → Settings → Secrets and variables → Actions**:
   - `KAS_AUTHENTICODE_PFX_B64`: dán chuỗi Base64 vừa copy.
   - `KAS_AUTHENTICODE_PFX_PASSWORD`: mật khẩu mở tệp `.pfx`.
3. Workflow [`kas-next-release.yml`](../.github/workflows/kas-next-release.yml) và script [`build_and_sign_msix.ps1`](../packaging/kas_next/windows/build_and_sign_msix.ps1) sẽ tự động giải mã vào thư mục tạm `$env:RUNNER_TEMP`, ký `kas_app.exe`, `kas_ffi.dll`, `pdfium.dll` bằng `signtool` kèm **RFC 3161 Timestamp** (`http://timestamp.digicert.com`), kiểm chứng `signtool verify /pa /v` rồi **xóa ngay tệp `.pfx` tạm**.

---

### Cách 3 (Tự ký Self-Signed `.pfx` — CHỈ DÙNG THỬ NGHIỆM NỘI BỘ)

> **Cảnh báo:** Chứng chỉ tự ký (self-signed) **KHÔNG** vượt qua Smart App Control / SmartScreen trên máy người dùng khác. Chỉ dùng để kiểm thử quy trình ký trên máy của chính bạn.

Chạy PowerShell **với quyền Administrator** trên Windows 10/11:

```powershell
# 1. Tao chung chi Code Signing tu ky (hieu luc 5 nam)
$cert = New-SelfSignedCertificate `
    -Type CodeSigningCert `
    -Subject "CN=Karius Academic System (Dev Self-Signed)" `
    -KeyAlgorithm RSA `
    -KeyLength 3072 `
    -HashAlgorithm SHA256 `
    -CertStoreLocation "Cert:\CurrentUser\My" `
    -NotAfter (Get-Date).AddYears(5)

# 2. Xuat ra file .pfx kem mat khau manh
$pwd = ConvertTo-SecureString -String "THAY_BANG_MAT_KHAU_MANH" -Force -AsPlainText
New-Item -ItemType Directory -Force -Path "C:\kas-keys" | Out-Null
Export-PfxCertificate -Cert $cert -FilePath "C:\kas-keys\kas_dev_selfsigned.pfx" -Password $pwd

# 3. (Tuy chon) Tin cay chung chi nay tren chinh may tinh cua ban de test
Export-Certificate -Cert $cert -FilePath "C:\kas-keys\kas_dev_selfsigned.cer"
Import-Certificate -FilePath "C:\kas-keys\kas_dev_selfsigned.cer" -CertStoreLocation "Cert:\LocalMachine\Root"
```

Ký thử cục bộ bằng `signtool.exe` (có sẵn trong Windows SDK):
```powershell
$env:KAS_AUTHENTICODE_PFX_PATH = "C:\kas-keys\kas_dev_selfsigned.pfx"
$env:KAS_AUTHENTICODE_PFX_PASSWORD = "THAY_BANG_MAT_KHAU_MANH"
pwsh -File packaging\kas_next\windows\build_and_sign_msix.ps1
```

---

## Phần 2 — Chữ ký số Android APK (`keytool` & `apksigner`)

### CẢNH BÁO QUAN TRỌNG VỚI DỰ ÁN KAS (`io.github.kariusnocr.kas`)
- Kho mã nguồn này **ĐÃ CÓ SẴN** keystore phát hành cố định trong GitHub Actions Secrets:
  - **SHA-1:** `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
  - **SHA-256:** `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
- **TUYỆT ĐỐI KHÔNG tạo keystore mới đè lên 4 secret Android hiện tại của KAS**, vì Android sẽ từ chối cài đặt nâng cấp đè lên phiên bản v3.0.0 cũ nếu chữ ký thay đổi.

### A. Cách tạo mới Android Release Keystore (khi cần cho dự án mới hoặc sao lưu/thử nghiệm riêng)

Yêu cầu đã cài **JDK 17 hoặc JDK 21** (`keytool` đi kèm JDK):

```bash
# 1. Tao file keystore RSA 4096-bit, hieu luc ~27 nam (10.000 ngay)
keytool -genkeypair -v \
  -keystore kas-release.jks \
  -storetype PKCS12 \
  -keyalg RSA \
  -keysize 4096 \
  -validity 10000 \
  -alias kas-release-key \
  -dname "CN=Karius Academic System, OU=Engineering, O=Karius, L=Hanoi, C=VN"

# 2. Xem lai dau van tay SHA-1 & SHA-256 de luu ho so
keytool -list -v -keystore kas-release.jks -alias kas-release-key
```

### B. Chuyển Keystore sang Base64 để nạp vào GitHub Actions Secrets

- **Trên Windows (PowerShell):**
  ```powershell
  $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\kas-keys\kas-release.jks"))
  Set-Clipboard -Value $b64
  ```
- **Trên Linux / macOS:**
  ```bash
  base64 -w 0 kas-release.jks   # Linux
  base64 -i kas-release.jks | tr -d '\n'  # macOS
  ```

Nạp đủ **4 secret** vào GitHub (`Settings → Secrets and variables → Actions`):
1. `KAS_ANDROID_KEYSTORE_B64` = chuỗi Base64 1 dòng của file `.jks`
2. `KAS_ANDROID_KEYSTORE_PASS` = mật khẩu keystore
3. `KAS_ANDROID_KEY_ALIAS` = tên alias (ví dụ `kas-release-key`)
4. `KAS_ANDROID_KEY_PASS` = mật khẩu key (với PKCS12 nên đặt trùng mật khẩu keystore)

### C. Kiểm chứng APK đã ký đúng chuẩn (APK Signature Scheme v2/v3 + 16 KB ELF)

```bash
# 1. Kiem tra chu ky v2/v3 bang apksigner (Android SDK build-tools)
apksigner verify --print-certs kas-next-android-v4.0.0-beta.1.apk

# 2. Kiem tra khop tuyet doi chung chi co dinh cua KAS
python3 scripts/verify_android_release_cert.py kas-next-android-v4.0.0-beta.1.apk

# 3. Kiem tra 100% thu vien .so dat can chinh trang 16 KB (Android 15+)
python3 scripts/verify_elf_16kb.py kas-next-android-v4.0.0-beta.1.apk
```

---

## Phần 3 — Chạy phát hành có ký số tự động trên GitHub Actions

Sau khi nạp đủ secret ký số Windows (và giữ nguyên 4 secret Android có sẵn):

1. Mở GitHub → tab **Actions** → chọn workflow **`KAS NEXT Release Candidate (Windows x64 + Android API 35)`**.
2. Bấm **Run workflow** → chọn nhánh `main` → nhập `release_tag` (ví dụ `v4.0.0-beta.1` hoặc `v4.0.0-beta.2`) → bật `publish_github_release = true`.
3. Hoặc chạy trực tiếp bằng GitHub CLI:
   ```bash
   gh workflow run kas-next-release.yml --ref main \
     -f release_tag=v4.0.0-beta.1 \
     -f publish_github_release=true
   ```

---

## Phần 4 — Nguyên tắc Bảo mật Bắt buộc

1. **Tuyệt đối không commit khóa bí mật vào Git:** Không bao giờ đưa tệp `.pfx`, `.p12`, `.jks`, `.keystore`, `.key`, hay chuỗi Base64/mật khẩu vào mã nguồn, commit, issue hay chat.
2. **Sao lưu ngoại tuyến tối thiểu 2 nơi (3-2-1):** Lưu bản gốc file `.jks`/`.pfx` và mật khẩu vào trình quản lý mật khẩu (Bitwarden/1Password/KeePassXC) + 1 USB mã hóa cất ngoại tuyến. Mất Android keystore đồng nghĩa mất quyền cập nhật ứng dụng vĩnh viễn.
3. **Luôn ký kèm Timestamp RFC 3161 (Windows):** Các lệnh trong [`build_and_sign_msix.ps1`](../packaging/kas_next/windows/build_and_sign_msix.ps1) đã gắn `/tr "http://timestamp.acs.microsoft.com"` hoặc `/tr "http://timestamp.digicert.com"` giúp chữ ký vẫn hợp lệ mãi mãi ngay cả sau khi chứng chỉ hết hạn.
4. **Xác minh lại bằng công cụ độc lập:** Luôn kiểm tra `signtool verify /pa /v` (Windows) và `apksigner verify --print-certs` + `verify_android_release_cert.py` (Android) trước khi phân phối.
