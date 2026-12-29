#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KAS_SHARED="${HOME}/.local/share/kas"
TESS_DIR="${KAS_SHARED}/tessdata"

mkdir -p "${HOME}/.local/bin" "${TESS_DIR}"

# 1. Cài công cụ hệ thống cho OCR tiếng Việt, PDF và font Unicode (Debian/Ubuntu, idempotent)
if command -v apt-get >/dev/null 2>&1 && command -v dpkg >/dev/null 2>&1; then
  APT_PKGS=(fonts-dejavu-core tesseract-ocr tesseract-ocr-vie poppler-utils)
  MISSING_PKGS=()
  for pkg in "${APT_PKGS[@]}"; do
    if ! dpkg -s "${pkg}" >/dev/null 2>&1; then
      MISSING_PKGS+=("${pkg}")
    fi
  done
  if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then
    if [ "$(id -u)" -eq 0 ]; then
      DEBIAN_FRONTEND=noninteractive apt-get update
      DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${MISSING_PKGS[@]}"
    elif command -v sudo >/dev/null 2>&1 && sudo -n apt-get --version >/dev/null 2>&1; then
      sudo DEBIAN_FRONTEND=noninteractive apt-get update
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${MISSING_PKGS[@]}"
    fi
  fi
fi

# 2. Đảm bảo dữ liệu ngôn ngữ tiếng Việt OCR (`vie`, `eng`, `osd`) cho Tesseract
SYS_TESS_DIR=""
for candidate in "/usr/share/tesseract-ocr/5/tessdata" "/usr/share/tesseract-ocr/4.00/tessdata" "/usr/share/tessdata"; do
  if [ -d "${candidate}" ]; then
    SYS_TESS_DIR="${candidate}"
    break
  fi
done

for f in vie.traineddata eng.traineddata osd.traineddata; do
  if [ -n "${SYS_TESS_DIR}" ] && [ -f "${SYS_TESS_DIR}/${f}" ]; then
    ln -sfn "${SYS_TESS_DIR}/${f}" "${TESS_DIR}/${f}"
  fi
done

if [ ! -f "${TESS_DIR}/vie.traineddata" ]; then
  if [ -f "${HOME}/storage_data/tessdata/vie.traineddata" ]; then
    ln -sfn "${HOME}/storage_data/tessdata/vie.traineddata" "${TESS_DIR}/vie.traineddata"
  else
    curl -fsSL "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/vie.traineddata" -o "${TESS_DIR}/vie.traineddata" || true
  fi
fi

# 3. Cài gói Python karius-academic-system (editable + media, drive-api, dev — đồng bộ với CI)
PIP_TARGET="${REPO_ROOT}[media,drive-api,dev]"
if python3 -c "import os, pathlib, sys, sysconfig; p = sysconfig.get_path('purelib'); s = sysconfig.get_path('stdlib'); ext = bool(s and (pathlib.Path(s) / 'EXTERNALLY-MANAGED').exists()); raise SystemExit(0 if (sys.prefix != sys.base_prefix or (bool(p) and os.access(p, os.W_OK) and not ext)) else 1)"; then
  python3 -m pip install --no-input -e "${PIP_TARGET}"
else
  python3 -m pip install --no-input --user --break-system-packages -e "${PIP_TARGET}" || \
    python3 -m pip install --no-input --user -e "${PIP_TARGET}"
fi

if command -v pyenv >/dev/null 2>&1; then
  pyenv rehash
fi

# 4. Cấu hình ~/.bashrc cho shell non-interactive và lưu biến môi trường (idempotent)
BASHRC="${HOME}/.bashrc"
touch "${BASHRC}"
if [ "$(uname -s)" = "Linux" ] && grep -q 'case \$- in' "${BASHRC}"; then
  sed -i '/case \$- in/,/esac/d' "${BASHRC}" 2>/dev/null || true
fi
grep -qxF 'export PATH="${HOME}/.local/bin:${PATH}"' "${BASHRC}" || echo 'export PATH="${HOME}/.local/bin:${PATH}"' >> "${BASHRC}"
grep -q '^export TESSDATA_PREFIX=' "${BASHRC}" || echo 'export TESSDATA_PREFIX="${HOME}/.local/share/kas/tessdata"' >> "${BASHRC}"

export PATH="${HOME}/.local/bin:${PATH}"
export TESSDATA_PREFIX="${TESS_DIR}"

KAS_VER="$(kas version 2>/dev/null | head -n1 || echo 'KAS v1.0.0')"
echo "Karius Academic System (${KAS_VER}) ready (CLI: $(command -v kas || echo 'python3 -m karius_academic_system'))."
