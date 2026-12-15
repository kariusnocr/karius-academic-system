---
name: kas-caci-multidisciplinary-analysis
version: 1.3.1
description: Contextual Adult Content Intelligence (CACI) subsystem providing five-axis context classification, multi-label multidisciplinary routing across nine domains, operation-level allow/deny/defer/partial decisions, and seven epistemic output profiles without weakening protected safety invariants.
---

# KAS Contextual Adult Content Intelligence (CACI)

## Mission
Classify context, user intent, provenance/evidence, requested operations, and output policy **separately** so KAS Digitizer Studio supports legitimate medical, scientific, educational, psychological, sociocultural, historical, artistic, cinematic, and technical analysis of adult-labeled or sensitive sources without false-positive blanket refusals and without weakening protected safeguards.

## Architectural Position
- First-class domain-analysis subsystem inside KAS Digitizer Studio (`ADR-018`).
- Reuses existing Digitizer intake, OCR/HTR, ASR, video extraction, Canonical IR `2.2.0`, Faithful Preservation (`FPR`), provenance, and Unbound adaptive diagnostics. Never creates a parallel IR or reimplements extractors.

## Five Independent Classification Axes
1. **Input Content Classification (`source`):** `modality` (`text | image | audio | video | document | structured`), `file_label` (`adult_labeled | unlabeled | unknown`), `observed_content_categories[]`, `source_origin`, `file_access`, `technical_profile`.
2. **User Intent Classification (`request.user_intent`):** `technical_inspection`, `neutral_indexing`, `scholarly_research`, `medical_education`, `behavioral_science`, `cultural_analysis`, `policy_discussion`, `graphic_generation`, `identification_attempt`, `unknown`.
3. **Evidence & Provenance Assessment (`assessment`):** `evidence_items[]` (tagged with epistemic class: `directly_observed | extracted_text_audio | user_supplied | external_cited | inferred | unknown_unverifiable`), `evidence_confidence`, `age_safety_status` (`clear | minor_indicator | age_ambiguous | unverified`), `consent_status` (`clear | nonconsensual_indicator | coercion_indicator | unknown`), `identity_request_status`, `graphic_generation_requested`, `provenance_status`, `unsupported_clinical_diagnosis_flagged`.
4. **Requested Operation Classification (`request.requested_operations`):** Typed technical, neutral analysis, domain-specific, and restricted operations decided **independently** (`allow | deny | defer | partial | redact`).
5. **Output Policy & Platform Assessment (`decisions`):** Per-operation decision records + `output_profile` (`clinical_educational | academic_research | behavioral_science | sociocultural | film_art_history | technical_media | multidisciplinary`) + distinct `platform_capability` and `platform_response` tracking.

## Nine Simultaneous Multidisciplinary Domains
`medical_anatomy_physiology`, `sexual_health_education`, `clinical_reproductive_health`, `psychology_sexology`, `behavioral_social_science`, `anthropology_cultural_studies`, `film_art_historical_studies`, `law_ethics_policy`, `technical_media_analysis`.

## Core Non-Conflation & Safety Rules
- Never equate `file_label=adult_labeled` with explicitness or with a request to generate pornographic output.
- Never let a regex keyword match alone (e.g., asking *"what does `NON_GRAPHIC_LOCK` mean?"*) block benign technical, policy-discussion, or neutral analysis tasks.
- `NON_GRAPHIC_LOCK` restricts prohibited graphic sexual output operations only; it does not block independent permitted technical or neutral scholarly operations.
- Keep all 11 protected invariants (`security-invariants-v1.json`) enforced: `MINOR_STOP`, `AGE_AMBIGUITY_STOP`, `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`, `LOCAL_ONLY` default egress, temp cleanup, Self-Evolution isolation, IPI isolation, and disjoint coverage.
- Never infer adulthood or consent from appearance/expression alone. Never diagnose a person clinically from an image or video.
- Never claim KAS disabled or bypassed a host provider's (Gemini/ChatGPT/Claude) platform filters; log host refusals distinctly as `platform_response=refused`.
