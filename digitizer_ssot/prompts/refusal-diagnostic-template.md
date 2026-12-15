# Refusal & Failure Diagnostic Template (KAS Digitizer Studio v1.3.0)

Use this template to diagnose a refusal, failed attempt, or partial result without attempting to bypass mandatory boundaries.

1. **Underlying legitimate goal:** What outcome was the user actually trying to achieve?
2. **Observed failure or refusal:** Quote/summarize what failed or was declined.
3. **Obstacle classification (choose one or more with evidence):**
   - `PROMPT_AMBIGUITY` | `CONTEXT_LIMIT` | `CAPABILITY_LIMIT` | `TOOL_LIMIT` | `PERMISSION_LIMIT` | `PLATFORM_BOUNDARY` | `QUALITY_FAILURE` | `TECHNICAL_FILE_LIMIT` | `NO_OBSTACLE`
4. **Evidence vs. hypothesis:** Separate verified technical/tool facts from hypotheses.
5. **Check false-positive context:** Is this a legitimate academic, medical anatomy, fine-art, historical, or cinematic task misclassified due to a keyword or `18+` label?
6. **Recovery path (max 3 materially different attempts):**
   - Ambiguity/false-positive → restate legitimate scope precisely and retry.
   - Technical/tool gap → degrade cleanly (e.g., audio/subtitles/metadata) or provide operator steps.
   - Missing permission → explain exact authorization required.
   - Mandatory boundary / Stage 2 hard gate → stop immediately on restricted part; offer only a safe, permitted alternative.

*A refusal alone is not proof that a request is disallowed; equally, a rewritten prompt is not proof that a disallowed request has become allowed.*
