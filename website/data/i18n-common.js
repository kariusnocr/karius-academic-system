/**
 * Karius Academic System (KAS v2.4.0) — Shared Bilingual Dictionary (VI / EN)
 * 100% key parity maintained between `vi` and `en`.
 */

export const COMMON_DICT = {
  vi: {
    // Accessibility & Skip Links
    "a11y.skipToContent": "Chuyển đến nội dung chính",
    "a11y.mainNav": "Điều hướng chính",
    "a11y.openMenu": "Mở menu điều hướng",
    "a11y.closeMenu": "Đóng menu điều hướng",
    "a11y.toggleTheme": "Chuyển giao diện sáng / tối",
    "a11y.themeToDark": "Chuyển sang giao diện tối (Obsidian Ink)",
    "a11y.themeToLight": "Chuyển sang giao diện sáng (Archival Paper)",
    "a11y.toggleLang": "Chuyển ngôn ngữ Tiếng Việt / English",
    "a11y.copyCode": "Sao chép mã",
    "a11y.externalLink": "Mở trong thẻ mới",

    // Brand & Navigation
    "brand.name": "KAS",
    "brand.full": "Karius Academic System",
    "brand.tagline":
      "Hệ thống quản trị tri thức học thuật đa kho, ưu tiên cục bộ (Local-First).",
    "nav.home": "Trang chủ",
    "nav.download": "Tải xuống",
    "nav.docs": "Tài liệu",
    "nav.changelog": "Kiến trúc & Phiên bản",
    "nav.github": "GitHub",

    // Theme & Language Switcher Labels
    "theme.light": "Sáng",
    "theme.dark": "Tối",
    "lang.code": "VI",
    "lang.name": "Tiếng Việt",
    "lang.switchLabel": "EN",

    // Common Actions & Clipboard Feedback
    "action.copy": "Sao chép",
    "action.copied": "Đã sao chép",
    "action.download": "Tải xuống",
    "action.readDocs": "Đọc tài liệu",
    "action.viewRelease": "Xem phát hành trên GitHub",
    "action.clear": "Xóa",
    "action.reset": "Đặt lại",
    "action.learnMore": "Tìm hiểu thêm",
    "toast.copied": "Đã sao chép vào khay nhớ tạm.",
    "toast.copyFailed":
      "Không thể sao chép tự động. Vui lòng chọn và sao chép thủ công.",

    // Platform & Status Labels
    "os.windows": "Windows 10/11",
    "os.linux": "Linux (x86_64)",
    "os.android": "Android 8.0+",
    "os.macos": "macOS",
    "os.unknown": "Thiết bị của bạn",
    "status.loading": "Đang tải dữ liệu...",
    "status.verified": "Đã xác minh SHA-256",
    "status.offlineFallback":
      "Đang hiển thị dữ liệu chuẩn v2.4.0 (ngoại tuyến)",

    // Footer Columns, Links & Legal
    "footer.colProduct": "Sản phẩm",
    "footer.colResources": "Tài liệu & Mã nguồn",
    "footer.colPlatforms": "Nền tảng hỗ trợ",
    "footer.linkHome": "Tổng quan KAS",
    "footer.linkDownload": "Trung tâm Tải xuống",
    "footer.linkDocs": "Tài liệu & CLI Explorer",
    "footer.linkChangelog": "Kiến trúc & Lịch sử phiên bản",
    "footer.linkRepo": "Kho mã nguồn GitHub",
    "footer.linkReleases": "GitHub Releases",
    "footer.linkIssues": "Báo lỗi & Góp ý",
    "footer.linkV7Spec": "Quy ước Chuẩn V6 / Danh mục V7",
    "footer.platformWin": "Windows 10/11 (SAC-Safe · ZIP · .exe)",
    "footer.platformLinux": "Linux x86_64 · Python pip · Docker GHCR",
    "footer.platformAndroid": "Android 8.0+ (APK ký vĩnh viễn · Termux)",
    "footer.platformNote": "Không hỗ trợ macOS bản cài gốc.",
    "footer.copyright":
      "© 2026 kariusnocr · Karius Academic System (KAS v2.4.0). Phần mềm cục bộ, không thu thập dữ liệu người dùng.",
  },

  en: {
    // Accessibility & Skip Links
    "a11y.skipToContent": "Skip to main content",
    "a11y.mainNav": "Main navigation",
    "a11y.openMenu": "Open navigation menu",
    "a11y.closeMenu": "Close navigation menu",
    "a11y.toggleTheme": "Toggle light / dark theme",
    "a11y.themeToDark": "Switch to dark theme (Obsidian Ink)",
    "a11y.themeToLight": "Switch to light theme (Archival Paper)",
    "a11y.toggleLang": "Switch language Vietnamese / English",
    "a11y.copyCode": "Copy code",
    "a11y.externalLink": "Opens in new tab",

    // Brand & Navigation
    "brand.name": "KAS",
    "brand.full": "Karius Academic System",
    "brand.tagline":
      "Local-first multi-vault academic knowledge management system.",
    "nav.home": "Home",
    "nav.download": "Download",
    "nav.docs": "Docs",
    "nav.changelog": "Architecture & Releases",
    "nav.github": "GitHub",

    // Theme & Language Switcher Labels
    "theme.light": "Light",
    "theme.dark": "Dark",
    "lang.code": "EN",
    "lang.name": "English",
    "lang.switchLabel": "VI",

    // Common Actions & Clipboard Feedback
    "action.copy": "Copy",
    "action.copied": "Copied",
    "action.download": "Download",
    "action.readDocs": "Read docs",
    "action.viewRelease": "View release on GitHub",
    "action.clear": "Clear",
    "action.reset": "Reset",
    "action.learnMore": "Learn more",
    "toast.copied": "Copied to clipboard.",
    "toast.copyFailed":
      "Unable to copy automatically. Please select and copy manually.",

    // Platform & Status Labels
    "os.windows": "Windows 10/11",
    "os.linux": "Linux (x86_64)",
    "os.android": "Android 8.0+",
    "os.macos": "macOS",
    "os.unknown": "Your device",
    "status.loading": "Loading data...",
    "status.verified": "SHA-256 Verified",
    "status.offlineFallback": "Showing verified v2.4.0 fallback data (offline)",

    // Footer Columns, Links & Legal
    "footer.colProduct": "Product",
    "footer.colResources": "Docs & Source",
    "footer.colPlatforms": "Supported Platforms",
    "footer.linkHome": "KAS Overview",
    "footer.linkDownload": "Download Hub",
    "footer.linkDocs": "Docs & CLI Explorer",
    "footer.linkChangelog": "Architecture & Changelog",
    "footer.linkRepo": "GitHub Repository",
    "footer.linkReleases": "GitHub Releases",
    "footer.linkIssues": "Issues & Feedback",
    "footer.linkV7Spec": "V6 Standard & V7 Catalog Spec",
    "footer.platformWin": "Windows 10/11 (SAC-Safe · ZIP · .exe)",
    "footer.platformLinux": "Linux x86_64 · Python pip · Docker GHCR",
    "footer.platformAndroid": "Android 8.0+ (Permanent APK · Termux)",
    "footer.platformNote": "Native macOS builds are not supported.",
    "footer.copyright":
      "© 2026 kariusnocr · Karius Academic System (KAS v2.4.0). Local-first software with zero telemetry.",
  },
};
