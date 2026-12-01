/**
 * Karius Academic System (KAS v2.4.0) — Live Chuẩn V6 Naming Simulator
 * Faithful client-side port of KAS core/naming_rules.py (4 real presets).
 */

import { getLang } from "./i18n.js";

const TECH_EXCEPTIONS = new Map([
  ["pdf", "PDF"],
  ["ocr", "OCR"],
  ["ai", "AI"],
  ["mcp", "MCP"],
  ["sql", "SQL"],
  ["sqlite", "SQLite"],
  ["api", "API"],
  ["rag", "RAG"],
  ["llm", "LLM"],
  ["vnu", "VNU"],
  ["hcmus", "HCMUS"],
  ["hust", "HUST"],
  ["kas", "KAS"],
  ["usb", "USB"],
  ["lan", "LAN"],
  ["s3", "S3"],
  ["r2", "R2"],
  ["webdav", "WebDAV"],
  ["isbn", "ISBN"],
  ["doi", "DOI"],
  ["apa", "APA"],
  ["ieee", "IEEE"],
  ["v6", "V6"],
  ["v7", "V7"],
  ["v2", "v2"],
  ["c++", "C++"],
  ["c#", "C#"],
  ["ios", "iOS"],
  ["html", "HTML"],
  ["css", "CSS"],
  ["json", "JSON"],
]);

const KNOWN_EXTS = new Set([
  "pdf", "docx", "doc", "xlsx", "xls", "pptx", "ppt", "md", "txt", "epub",
  "djvu", "csv", "json", "bib", "ris", "png", "jpg", "jpeg", "webp", "svg",
  "mp3", "wav", "m4a", "mp4", "zip", "7z", "rar", "py", "js", "ts", "html", "css",
]);

function stripDiacritics(text) {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D");
}

function titleCaseToken(word) {
  if (!word) return "";
  const lower = word.toLowerCase();
  if (TECH_EXCEPTIONS.has(lower)) {
    return TECH_EXCEPTIONS.get(lower);
  }
  return lower.charAt(0).toLocaleUpperCase("vi-VN") + lower.slice(1);
}

export function normalizeV6(rawInput, { preset = "academic_v6", itemType = "file" } = {}) {
  const lang = getLang();
  const raw = String(rawInput ?? "");
  const trimmed = raw.trim();
  const rules = [];

  if (!trimmed) {
    return {
      output: "",
      rules: [
        {
          warn: true,
          text:
            lang === "en"
              ? "Enter a file or folder name to preview Chuẩn V6 normalization."
              : "Nhập tên tệp hoặc thư mục để xem kết quả chuẩn hóa Chuẩn V6.",
        },
      ],
    };
  }

  let stem = trimmed;
  let ext = "";

  if (itemType === "file") {
    const lastDot = trimmed.lastIndexOf(".");
    if (lastDot > 0 && lastDot < trimmed.length - 1) {
      const candidateExt = trimmed.slice(lastDot + 1).trim();
      if (/^[a-zA-Z0-9]{1,8}$/.test(candidateExt)) {
        stem = trimmed.slice(0, lastDot);
        ext = candidateExt.toLowerCase();
        if (candidateExt !== ext) {
          rules.push({
            warn: false,
            text:
              lang === "en"
                ? `Lowercased extension .${candidateExt} → .${ext} (Chuẩn V6).`
                : `Chuyển phần mở rộng .${candidateExt} → .${ext} (Chuẩn V6).`,
          });
        }
      }
    }
  }

  // Detect leading index prefix like [01], 01_, 01-, 1.
  let prefixNum = "";
  const prefixMatch = stem.match(/^[\[(]?\s*(\d{1,3})\s*[\])]?[\s._-]+(.+)$/);
  if (prefixMatch) {
    prefixNum = prefixMatch[1].padStart(2, "0");
    stem = prefixMatch[2];
    rules.push({
      warn: false,
      text:
        lang === "en"
          ? `Standardized numeric index prefix → "${prefixNum}".`
          : `Chuẩn hóa tiền tố số thứ tự → "${prefixNum}".`,
    });
  }

  // Strip noise tags like (final), (copy), [new], draft duplicates
  const beforeNoise = stem;
  stem = stem.replace(/\s*[\[(]\s*(final|copy|new|draft|ban sao|moi|v\d+\s*final)\s*[\])]\s*/gi, " ");
  if (stem !== beforeNoise) {
    rules.push({
      warn: true,
      text:
        lang === "en"
          ? "Removed redundant draft/copy noise tags (Audit V7: TEN_RAC)."
          : "Loại bỏ nhãn rác lặp lại như (final)/(copy) (Kiểm toán V7: TEN_RAC).",
    });
  }

  // Detect illegal filesystem chars
  const beforeIllegal = stem;
  stem = stem.replace(/[<>:"/\\|?*\u0000-\u001f]+/g, " ");
  if (stem !== beforeIllegal) {
    rules.push({
      warn: true,
      text:
        lang === "en"
          ? "Sanitized illegal cross-platform path characters (Windows/Android safe)."
          : "Loại bỏ ký tự cấm hệ tệp (an toàn trên Windows/Linux/Android).",
    });
  }

  // Split words cleanly
  const hadUnderscoreOrMultiSpace = /[_]{1,}|\s{2,}/.test(stem);
  const words = stem
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .split(" ")
    .filter(Boolean);

  if (hadUnderscoreOrMultiSpace) {
    rules.push({
      warn: false,
      text:
        lang === "en"
          ? "Collapsed underscores and repeated whitespace."
          : "Gộp dấu gạch dưới và khoảng trắng dư thừa.",
    });
  }

  let normalizedStem = "";

  if (preset === "academic_v6") {
    const formatted =
      itemType === "folder"
        ? words.map((w) => w.toLocaleUpperCase("vi-VN")).join(" ")
        : words.map(titleCaseToken).join(" ");
    normalizedStem = prefixNum ? `${prefixNum} - ${formatted}` : formatted;
    rules.push({
      warn: false,
      text:
        itemType === "folder"
          ? lang === "en"
            ? "Applied Preset academic_v6 (Folder): UPPERCASE Vietnamese title preserving diacritics."
            : "Áp dụng Preset academic_v6 (Thư mục): IN HOA tiếng Việt có dấu theo Chuẩn V6."
          : lang === "en"
          ? "Applied Preset academic_v6 (File): Vietnamese Title Case + tech acronyms (PDF, AI, MCP, VNU)."
          : "Áp dụng Preset academic_v6 (Tệp): Title Case tiếng Việt + bảo toàn từ viết tắt công nghệ (PDF, AI, MCP, VNU).",
    });
  } else if (preset === "general_clean") {
    const cleaned = words.join(" ");
    const cap = cleaned ? cleaned.charAt(0).toLocaleUpperCase("vi-VN") + cleaned.slice(1) : "";
    normalizedStem = prefixNum ? `${prefixNum} - ${cap}` : cap;
    rules.push({
      warn: false,
      text:
        lang === "en"
          ? "Applied Preset general_clean: preserves natural casing, cleans noise & spacing."
          : "Áp dụng Preset general_clean: giữ ngữ cảnh chữ tự nhiên, làm sạch ký tự rác và khoảng trắng.",
    });
  } else if (preset === "snake_case_dev") {
    const asciiWords = words
      .map((w) => stripDiacritics(w).toLowerCase().replace(/[^a-z0-9]+/g, ""))
      .filter(Boolean);
    const joined = asciiWords.join("_");
    normalizedStem = prefixNum ? `${prefixNum}_${joined}` : joined;
    rules.push({
      warn: false,
      text:
        lang === "en"
          ? "Applied Preset snake_case_dev: ASCII lowercase joined with underscores."
          : "Áp dụng Preset snake_case_dev: ASCII chữ thường nối bằng dấu gạch dưới (_).",
    });
  } else {
    // kebab_web
    const asciiWords = words
      .map((w) => stripDiacritics(w).toLowerCase().replace(/[^a-z0-9]+/g, ""))
      .filter(Boolean);
    const joined = asciiWords.join("-");
    normalizedStem = prefixNum ? `${prefixNum}-${joined}` : joined;
    rules.push({
      warn: false,
      text:
        lang === "en"
          ? "Applied Preset kebab_web: URL-friendly ASCII lowercase with hyphens."
          : "Áp dụng Preset kebab_web: ASCII chữ thường nối bằng gạch ngang (-) thân thiện URL.",
    });
  }

  let output = normalizedStem || (preset === "snake_case_dev" ? "tai_lieu" : "Tai Lieu");
  if (itemType === "file" && ext) {
    output = `${output}.${ext}`;
  } else if (itemType === "folder" && /\.[a-z0-9]{2,5}$/i.test(trimmed)) {
    const maybeExt = trimmed.split(".").pop().toLowerCase();
    if (KNOWN_EXTS.has(maybeExt)) {
      rules.push({
        warn: true,
        text:
          lang === "en"
            ? "Folder mode active: trailing dot segment is kept as part of folder title (no file extension stripped)."
            : "Đang ở chế độ Thư mục: không tách phần mở rộng tệp như chế độ Tệp tin.",
      });
    }
  }

  if (output.length > 80) {
    rules.push({
      warn: true,
      text:
        lang === "en"
          ? `Name length is ${output.length} chars (>80) — flagged by Audit V7 (TEN_QUA_DAI).`
          : `Độ dài tên ${output.length} ký tự (>80) — cảnh báo Kiểm toán V7 (TEN_QUA_DAI).`,
    });
  }

  return { output, rules };
}

export function initV6Simulator() {
  const inputEl = document.getElementById("v6Input");
  const typeToggleEl = document.getElementById("v6TypeToggle");
  const presetEl = document.getElementById("v6PresetSelect");
  const outputEl = document.getElementById("v6Output");
  const rulesEl = document.getElementById("v6RulesList");
  if (!inputEl || !typeToggleEl || !presetEl || !outputEl || !rulesEl) return;

  let currentType = "file";
  const typeButtons = Array.from(typeToggleEl.querySelectorAll("[data-v6-type]"));

  const syncTypeButtons = () => {
    for (const btn of typeButtons) {
      const isSelected = btn.getAttribute("data-v6-type") === currentType;
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
      btn.classList.toggle("is-active", isSelected);
    }
  };

  const render = () => {
    const { output, rules } = normalizeV6(inputEl.value, {
      preset: presetEl.value || "academic_v6",
      itemType: currentType,
    });
    outputEl.textContent = output || "—";
    rulesEl.replaceChildren();
    for (const rule of rules) {
      const li = document.createElement("li");
      if (rule.warn) li.className = "is-warn";
      li.textContent = rule.text;
      rulesEl.appendChild(li);
    }
  };

  for (const btn of typeButtons) {
    btn.addEventListener("click", () => {
      currentType = btn.getAttribute("data-v6-type") === "folder" ? "folder" : "file";
      syncTypeButtons();
      render();
    });
  }

  inputEl.addEventListener("input", render);
  presetEl.addEventListener("change", render);

  document.querySelectorAll("[data-v6-sample]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sample = btn.getAttribute("data-v6-sample") || "";
      const sampleType = btn.getAttribute("data-v6-sample-type") || "file";
      currentType = sampleType === "folder" ? "folder" : "file";
      syncTypeButtons();
      inputEl.value = sample;
      render();
    });
  });

  document.addEventListener("kas:langchange", render);
  document.addEventListener("kas:i18nready", render);

  syncTypeButtons();
  render();
}
