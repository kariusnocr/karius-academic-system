# Security Policy — Karius Academic System (KAS v1.1.0)

## 1. Supported Versions

| Version | Security Updates |
| --- | --- |
| `1.1.x` | Supported (active release line) |
| `1.0.x` | Critical security fixes only |
| `< 1.0.0` | Unsupported |

## 2. Reporting a Vulnerability

Please **do not** report security vulnerabilities in public GitHub issues.

1. Use **GitHub Private Security Advisories** (`Security` -> `Advisories` -> `Report a vulnerability`) in `kariusnocr/karius-academic-system`.
2. Include:
   - Affected KAS version, Python version, OS, and MCP client (if applicable).
   - Minimal reproduction steps or proof-of-concept payload.
   - Expected vs. actual security boundary behavior (e.g., `VaultRootJail`, SSRF check, IPI defense, or redaction gate).
3. Target response timeline:
   - Acknowledgement within **48 hours**.
   - Triage and severity assessment within **5 business days**.
   - Coordinated patch and advisory release once verified by automated regression tests.

## 3. Core Security Architecture (Zero-Bypass Controls)

KAS implements defense-in-depth across every local, MCP, web, and experience boundary:

1. **MCP `2026-07-28` 3-Layer Zero-Bypass Defense (`ADR-003`):**
   - **Default `read_only` policy:** Mutating tools require explicit operator opt-in (`read_write` / `full`).
   - **`VaultRootJail`:** All file reads/writes resolve canonical paths and block symlink escapes and path traversal (`..`).
   - **Indirect Prompt Injection (IPI) Defense:** Untrusted vault text, OCR outputs, web excerpts, and metadata are wrapped in `<untrusted_vault_data>` fences; detecting IPI across 10 languages or BiDi Trojan control characters automatically downgrades the active session to `read_only`.
   - **Streamable HTTP `/mcp` hardening:** Binds strictly to `127.0.0.1`, validates Bearer tokens in constant time (`hmac.compare_digest`), rejects `Origin: null` (`403`), and exposes zero remote code execution endpoints.
2. **Preflight Enum-Locked Anti-IPI Guard (`v1.1.0`):**
   - All preflight `question_id` and `option_id` values are validated against static allowlists; untrusted file contents cannot inject options or mark `allow_cloud_egress=true` / destructive `dry_run=false` as recommended.
3. **Web-to-Markdown SSRF & Hidden-DOM Hardening (`v1.1.0`):**
   - Outbound web egress is disabled by default (`allow_web_egress=false`).
   - Every HTTP redirect hop (`max_redirects <= 5`) is re-validated against private, loopback, and link-local IP ranges.
   - Hidden DOM nodes (`display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`, `aria-hidden="true"`) are stripped before Markdown distillation.
4. **Experience Store Zero-Leak Redaction Gate (`ADR-006`):**
   - All writes pass through `foundation/redaction.py` to strip API keys, Bearer tokens, private keys, and local user paths; device-local `experience_index.sqlite` stays outside cloud-synced folders.
5. **Supply Chain Integrity & Zero-AGPL/GPL (`ADR-005`):**
   - Every release ships a CycloneDX 1.5 SBOM (`kas-sbom-vX.Y.Z.cdx.json`) verifying `0` strong-copyleft dependencies, deterministic ZIP archives, `SHA256SUMS-vX.Y.Z.txt`, and GitHub SLSA build provenance attestations (`actions/attest-build-provenance@v2`).

## 4. Verifying Downloaded Releases

```bash
sha256sum -c SHA256SUMS-v1.1.0.txt
gh attestation verify karius_academic_system-1.1.0-py3-none-any.whl \
  --repo kariusnocr/karius-academic-system
```
