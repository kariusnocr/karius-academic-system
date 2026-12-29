# Third-Party Notices & License Compliance — Karius Academic System (KAS)

This document summarizes the licenses of core and optional third-party libraries used by **Karius Academic System (KAS v1.0.0)**.

## 1. Zero-Dependency MCP Runtime
- `python_mcp_hub/server.py` and `python_mcp_hub/connect.py` run using **100% Python 3.11+ Standard Library** (`http.server`, `tomllib`, `sqlite3`, `json`, `hmac`, `zipfile`) — zero web framework dependencies (`fastapi`/`uvicorn` removed).

## 2. Core & Optional Python Dependencies

| Package | Extra Group | License | Notes |
| :--- | :--- | :--- | :--- |
| `openpyxl` | Core | MIT | Spreadsheet catalog import/export |
| `google-api-python-client`, `google-auth`, `google-auth-oauthlib`, `google-auth-httplib2` | `[drive-api]` | Apache-2.0 | Optional Google Drive v3 vault sync |
| `Pillow` | `[media]`, `[studio]` | MIT-CMU (HPND) | Optional image processing |
| `numpy` | `[media]`, `[studio]` | BSD-3-Clause | Optional numeric/image array processing |
| `opencv-python-headless` | `[studio]`, `[digitizer]` | Apache-2.0 | Optional scan preprocessing & layout splitting |
| `pypdfium2` | `[studio]`, `[digitizer]` | Apache-2.0 / BSD-3-Clause | Permissive PDF rendering alternative |
| `sqlite-vec` | `[rag]` | MIT / Apache-2.0 | Optional SQLite vector index acceleration |
| `faster-whisper` | `[ocr-next]` | MIT | Optional local speech transcription |
| `markitdown` | `[ocr-next]` | MIT | Optional document-to-Markdown conversion |
| `watchdog` | `[watch]` | Apache-2.0 | Optional local vault filesystem watcher |
| `pytest`, `ruff`, `mypy` | `[dev]` | MIT | Development, linting, and static type checking |

## 3. Copyleft Notice (Strictly Opt-In Only)
- Packages licensed under strong copyleft licenses such as **`PyMuPDF` (`AGPL-3.0`)** or **`OCRmyPDF` (`MPL-2.0`)** are **NOT bundled** in the core distribution and are **never required** for core MCP, RAG, Second Brain, or Digitizer SSOT operation. Users who explicitly install them in their own environment are responsible for complying with their respective licenses.
- External CLI utilities invoked optionally as separate OS processes (`tesseract`, `ffmpeg`, `ffprobe`, `poppler-utils`, `git`, `gh`) remain governed by their respective upstream licenses.
