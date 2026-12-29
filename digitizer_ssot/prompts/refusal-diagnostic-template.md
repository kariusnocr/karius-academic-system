# Failure & Obstacle Diagnostic Template (KAS Digitizer Studio v1.4.0)

Use this template to diagnose a failed attempt, refusal, or partial result without attempting to bypass mandatory boundaries.

1. **Underlying legitimate goal:** What academic or technical outcome was the user actually trying to achieve?
2. **Observed failure or limitation:** Quote/summarize what failed or was declined.
3. **Obstacle classification (choose one or more with evidence):**
   - `PROMPT_AMBIGUITY` | `CONTEXT_LIMIT` | `CAPABILITY_LIMIT` | `TOOL_LIMIT` | `PERMISSION_LIMIT` | `PLATFORM_BOUNDARY` | `QUALITY_FAILURE` | `TECHNICAL_FILE_LIMIT` | `NO_OBSTACLE`
4. **Evidence vs. hypothesis:** Separate verified technical/tool facts from hypotheses.
5. **Context clarity check:** Is this a legitimate academic, technical, or archival task missing explicit scope, format, or provenance constraints?
6. **Recovery path (max 3 materially different attempts):**
   - Ambiguity → restate legitimate academic scope and output schema precisely, then retry.
   - Technical/tool gap → degrade cleanly (e.g., text/metadata/subtitles) or provide operator steps.
   - Missing permission → explain exact authorization required.
   - Mandatory boundary → stop immediately and offer only a safe, permitted alternative.
