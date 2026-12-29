# KAS Optional Plugins (`plugins/`)

This directory contains optional, standalone Python plugin packages extracted from **Karius Academic System (KAS)** to keep the core repository lean while preserving full extensibility via the standard `[project.entry-points."kas.plugins"]` discovery mechanism (`karius_academic_system.core.plugins.KasPlugin`).

## Available Plugins

| Package | Entry Point (`kas.plugins`) | Capabilities | Summary |
| :--- | :--- | :--- | :--- |
| `kas-plugin-cloud-backends` | `kas-cloud-backends` | `backends` (`webdav`, `s3`, `r2`, `rclone`) | Pure-Python WebDAV/Nextcloud (RFC 4918), S3/Cloudflare R2/MinIO (AWS SigV4) & `rclone` storage backends |
| `kas-plugin-publishers` | `kas-publishers` | `mcp_tools`, Studio builders | Pure-Python EPUB 3.3 OCF, PowerPoint `.pptx` (16:9 OOXML) & Vietnamese Academic LaTeX/BibTeX builders |

## Installation

Install any individual optional plugin in editable mode from the repository root:

```bash
pip install -e plugins/kas-plugin-cloud-backends
pip install -e plugins/kas-plugin-publishers
```

Optional extras:

```bash
# Image dimension inspection via Pillow for kas-plugin-publishers
pip install -e "plugins/kas-plugin-publishers[media]"
```

Install all optional plugins at once:

```bash
pip install -e plugins/kas-plugin-cloud-backends \
            -e plugins/kas-plugin-publishers
```

## Verification & Management

Once installed, KAS automatically discovers plugins via `importlib.metadata.entry_points(group="kas.plugins")`:

```bash
kas plugins list
kas plugins doctor
kas plugins reload
kas plugins disable kas-publishers
kas plugins enable kas-publishers
```
