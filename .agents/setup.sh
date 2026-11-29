#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KAS_SHARED="${HOME}/.local/share/kas"
TESS_DIR="${KAS_SHARED}/tessdata"

# 1. Cài đặt công cụ hệ thống đa phương tiện, OCR & giải nén (khớp CI Ubuntu/Debian, idempotent)
MISSING_SYS=0
for cmd in ffmpeg ffprobe tesseract pdftotext pdfinfo pdftoppm 7z; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    MISSING_SYS=1
    break
  fi
done
if [ "${MISSING_SYS}" -eq 0 ] && \
   [ ! -f "/usr/share/tesseract-ocr/5/tessdata/vie.traineddata" ] && \
   [ ! -f "/usr/share/tesseract-ocr/4.00/tessdata/vie.traineddata" ] && \
   [ ! -f "${TESS_DIR}/vie.traineddata" ]; then
  MISSING_SYS=1
fi
if [ "${MISSING_SYS}" -eq 0 ] && [ ! -f "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf" ]; then
  MISSING_SYS=1
fi

if [ "${MISSING_SYS}" -eq 1 ] && command -v apt-get >/dev/null 2>&1; then
  APT_PKGS=(ffmpeg tesseract-ocr tesseract-ocr-vie poppler-utils p7zip-full fonts-dejavu-core)
  if [ "$(id -u)" -eq 0 ]; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${APT_PKGS[@]}"
  elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${APT_PKGS[@]}"
  fi
fi

# 2. Đảm bảo dữ liệu ngôn ngữ OCR (vie, eng, osd) trong ~/.local/share/kas/tessdata
mkdir -p "${TESS_DIR}"
SYS_TESS=""
for d in "/usr/share/tesseract-ocr/5/tessdata" "/usr/share/tesseract-ocr/4.00/tessdata"; do
  if [ -d "${d}" ]; then
    SYS_TESS="${d}"
    break
  fi
done

if [ ! -e "${TESS_DIR}/vie.traineddata" ]; then
  if [ -n "${SYS_TESS}" ] && [ -f "${SYS_TESS}/vie.traineddata" ]; then
    ln -sfn "${SYS_TESS}/vie.traineddata" "${TESS_DIR}/vie.traineddata"
  elif [ -f "${HOME}/storage_data/tessdata/vie.traineddata" ]; then
    ln -sfn "${HOME}/storage_data/tessdata/vie.traineddata" "${TESS_DIR}/vie.traineddata"
  else
    curl -fsSL "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/vie.traineddata" -o "${TESS_DIR}/vie.traineddata"
  fi
fi

if [ -n "${SYS_TESS}" ]; then
  for f in eng.traineddata osd.traineddata; do
    if [ ! -e "${TESS_DIR}/${f}" ] && [ -f "${SYS_TESS}/${f}" ]; then
      ln -sfn "${SYS_TESS}/${f}" "${TESS_DIR}/${f}"
    fi
  done
fi

# 3. Cài đặt gói karius-academic-system (editable) cùng đầy đủ phụ thuộc CI/Dev
PIP_ARGS=(--no-input --disable-pip-version-check)
PY_PREFIX="$(python3 -c 'import sys; print(sys.prefix)')"
if [ -w "${PY_PREFIX}" ]; then
  if ! python3 -c 'import setuptools, wheel; assert int(setuptools.__version__.split(".")[0]) >= 66' >/dev/null 2>&1; then
    python3 -m pip install "${PIP_ARGS[@]}" --upgrade pip setuptools wheel
  fi
  python3 -m pip install "${PIP_ARGS[@]}" --no-build-isolation -e "${REPO_ROOT}[media,web,drive-api,dev]"
else
  python3 -m pip install "${PIP_ARGS[@]}" --user --break-system-packages -e "${REPO_ROOT}[media,web,drive-api,dev]" 2>/dev/null || \
    python3 -m pip install "${PIP_ARGS[@]}" --user -e "${REPO_ROOT}[media,web,drive-api,dev]"
fi

if command -v pyenv >/dev/null 2>&1; then
  pyenv rehash
fi

# 4. Cấu hình ~/.bashrc (gỡ guard non-interactive và xuất biến môi trường idempotent)
BASHRC="${HOME}/.bashrc"
touch "${BASHRC}"
sed -i '/case \$- in/,/esac/d' "${BASHRC}" 2>/dev/null || true
grep -qxF 'export PATH="${HOME}/.local/bin:${PATH}"' "${BASHRC}" || echo 'export PATH="${HOME}/.local/bin:${PATH}"' >> "${BASHRC}"
grep -qxF "export TESSDATA_PREFIX=${TESS_DIR}" "${BASHRC}" || echo "export TESSDATA_PREFIX=${TESS_DIR}" >> "${BASHRC}"

export PATH="${HOME}/.local/bin:${PATH}"
export TESSDATA_PREFIX="${TESS_DIR}"

KAS_VERSION="$(python3 -c 'import karius_academic_system as k; print(k.__version__)')"
echo "Karius Academic System (KAS) ${KAS_VERSION} ready (CLI: $(command -v kas || echo 'python3 -m karius_academic_system'))."
