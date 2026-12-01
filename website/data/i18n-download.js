/**
 * Karius Academic System (KAS v2.4.0) — Download Page Bilingual Dictionary (VI / EN)
 */
export const PAGE_DICT = {
  vi: {
    "meta.download.title": "Tải xuống KAS v2.4.0 — Windows SAC-Safe, Linux, Docker & Android APK",
    "meta.download.description":
      "Tải Karius Academic System (KAS v2.4.0) cho Windows 10/11, Linux x86_64, Docker GHCR và Android 8.0+ kèm kiểm tra toàn vẹn SHA-256 và chứng chỉ ký vĩnh viễn.",

    "dl.kicker": "TRUNG TÂM TẢI XUỐNG CHÍNH THỨC",
    "dl.h1": "Tải xuống Karius Academic System",
    "dl.lead":
      "Tất cả bản phát hành được xây dựng tự động qua GitHub Actions kèm tệp kiểm chứng SHA256SUMS.txt. Hỗ trợ chính thức Windows 10/11, Linux và Android 8.0+.",

    "dl.tabWin": "Windows 10/11",
    "dl.tabLinux": "Linux & Docker",
    "dl.tabAndroid": "Android 8.0+",

    "dl.winPsTitle": "Cài nhanh 1 dòng PowerShell (Windows 11 SAC-Safe)",
    "dl.winPsDesc": "Tự cài vào thư mục người dùng, giữ tương thích Smart App Control, không cần quyền Administrator.",
    "dl.winZipTitle": "Gói Ngoại tuyến SAC-Safe ZIP",
    "dl.winZipDesc": "Không chứa tệp .exe biên dịch PyInstaller — lý tưởng cho Windows 11 bật Smart App Control.",
    "dl.winExeTitle": "Tệp thực thi độc lập (.exe)",
    "dl.winExeDesc": "Chạy trực tiếp không cần cài sẵn Python trên Windows 10/11 x64.",

    "dl.linBinTitle": "Nhị phân Linux x86_64 độc lập",
    "dl.linBinDesc": "Tải về, cấp quyền thực thi và chạy ngay trên Ubuntu / Debian / Arch / Fedora.",
    "dl.linPipTitle": "Cài đặt qua Python Wheel / pip",
    "dl.linPipDesc": "Khuyên dùng khi muốn cài thêm công cụ OCRmyPDF, Whisper hoặc viết Plugin kas.plugins.",
    "dl.linDockerTitle": "Ảnh Docker chính thức (GHCR)",
    "dl.linDockerDesc": "Triển khai Web Workspace & máy chủ MCP 2026-07-28 gọn nhẹ trong container.",

    "dl.andApkTitle": "Ứng dụng Native Android APK v2",
    "dl.andApkDesc": "Nhúng sẵn Python 3.11 (Chaquopy), hỗ trợ SAF, Share-to-KAS, quét QR/ISBN và đồng bộ nền JobScheduler.",
    "dl.andTermuxTitle": "Chạy trên Android qua Termux",
    "dl.andTermuxDesc": "Dành cho người dùng nâng cao muốn dùng đầy đủ CLI kas trong môi trường Termux.",

    "dl.certTitle": "Chứng chỉ ký phát hành Android cố định (Permanent Signing)",
    "dl.certDesc": "Mọi bản phát hành kas-android.apk đều được ký cùng một khoá phát hành để bạn có thể cập nhật đè an toàn mà không mất dữ liệu kho.",

    "dl.shaKicker": "KIỂM CHỨNG TOÀN VẸN TỆP",
    "dl.shaTitle": "Công cụ đối chiếu mã băm SHA-256",
    "dl.shaLead": "Chọn tệp bạn vừa tải xuống để xem mã SHA-256 chính thức từ SHA256SUMS.txt và sao chép lệnh kiểm tra nhanh.",
    "dl.shaSelectLabel": "Chọn gói phát hành",
    "dl.shaExpectedLabel": "Mã SHA-256 chính thức (64 ký tự hex)",
    "dl.shaCmdLabel": "Lệnh kiểm tra trên máy (PowerShell & Linux)",
    "dl.shaCopyBtn": "Sao chép lệnh kiểm tra",
    "dl.shaDownloadSums": "Tải SHA256SUMS.txt",
    "dl.allAssetsTitle": "Danh sách đầy đủ tệp phát hành",
    "dl.colFile": "Tên tệp",
    "dl.colSize": "Dung lượng",
    "dl.colSha": "SHA-256 (rút gọn)",
    "dl.colAction": "Tải về",
  },
  en: {
    "meta.download.title": "Download KAS v2.4.0 — Windows SAC-Safe, Linux, Docker & Android APK",
    "meta.download.description":
      "Download Karius Academic System (KAS v2.4.0) for Windows 10/11, Linux x86_64, GHCR Docker, and Android 8.0+ with SHA-256 verification and permanent Android signing.",

    "dl.kicker": "OFFICIAL DOWNLOAD HUB",
    "dl.h1": "Download Karius Academic System",
    "dl.lead":
      "All release artifacts are built reproducibly via GitHub Actions with SHA256SUMS.txt verification. Officially supported on Windows 10/11, Linux, and Android 8.0+.",

    "dl.tabWin": "Windows 10/11",
    "dl.tabLinux": "Linux & Docker",
    "dl.tabAndroid": "Android 8.0+",

    "dl.winPsTitle": "1-Line PowerShell Installer (Windows 11 SAC-Safe)",
    "dl.winPsDesc": "Installs cleanly in user space, compatible with Smart App Control, no Administrator required.",
    "dl.winZipTitle": "Offline SAC-Safe ZIP Package",
    "dl.winZipDesc": "Pure Python/stdlib package without PyInstaller binaries — built for Windows 11 Smart App Control.",
    "dl.winExeTitle": "Standalone Executable (.exe)",
    "dl.winExeDesc": "Single-file binary for Windows 10/11 x64 without pre-installing Python.",

    "dl.linBinTitle": "Standalone Linux x86_64 Binary",
    "dl.linBinDesc": "Download, chmod +x, and run immediately on Ubuntu / Debian / Arch / Fedora.",
    "dl.linPipTitle": "Install via Python Wheel / pip",
    "dl.linPipDesc": "Recommended when adding OCRmyPDF, Whisper, or developing custom kas.plugins.",
    "dl.linDockerTitle": "Official Docker Image (GHCR)",
    "dl.linDockerDesc": "Run the Web Workspace and MCP 2026-07-28 server cleanly inside a container.",

    "dl.andApkTitle": "Native Android APK v2",
    "dl.andApkDesc": "Embeds Python 3.11 (Chaquopy) with SAF folder picker, Share-to-KAS, QR/ISBN scanner, and JobScheduler background sync.",
    "dl.andTermuxTitle": "Run on Android via Termux",
    "dl.andTermuxDesc": "For power users who want the full kas CLI inside a Termux environment.",

    "dl.certTitle": "Permanent Android Release Signing Certificate",
    "dl.certDesc": "Every kas-android.apk release is signed with the same permanent keystore so in-place updates preserve all local vaults and notes.",

    "dl.shaKicker": "INTEGRITY VERIFICATION",
    "dl.shaTitle": "Interactive SHA-256 Verifier",
    "dl.shaLead": "Select your downloaded asset to inspect its official SHA-256 digest from SHA256SUMS.txt and copy a ready-to-run verification command.",
    "dl.shaSelectLabel": "Select release asset",
    "dl.shaExpectedLabel": "Official SHA-256 digest (64 hex chars)",
    "dl.shaCmdLabel": "Verification commands (PowerShell & Linux)",
    "dl.shaCopyBtn": "Copy verification command",
    "dl.shaDownloadSums": "Download SHA256SUMS.txt",
    "dl.allAssetsTitle": "Complete release asset list",
    "dl.colFile": "Asset name",
    "dl.colSize": "Size",
    "dl.colSha": "SHA-256 (short)",
    "dl.colAction": "Download",
  },
};
