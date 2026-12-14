# KAS Digitizer Studio Advanced

**Edition:** Advanced  
**Edition version:** 1.0.0  
**Capability baseline:** KAS Digitizer Studio 4.0.0

## Purpose
The full modular distribution for complex, multi-domain AI assistants and agents. It preserves the 4.0.0 baseline's specialist skills, schemas, templates, references, examples, platform adapters, and validation assets.

## Installation
1. Extract this folder.
2. Upload the complete skill folder to a compatible agent platform, or register `SKILL.md` as the entry point where supported.
3. If the platform imposes per-skill file limits, use the Compact edition instead.
4. Review `LICENSE-NOTICE.md`; the license remains unspecified and must be clarified before redistribution.

## Design
- Specialist skills remain independently addressable.
- Shared contracts and Canonical IR are preserved from the baseline.
- Runtime execution, persistent storage, distributed workers, and model access are host-provided capabilities, not bundled services.
- Apply platform permission controls and least privilege.

## Validation
Run `python tests/validate_package.py` from this directory where Python and the validator's declared dependencies are available.


## 1.1.0 additions
This release adds progressive skill loading, explicit skill registry and dependency contracts, portable runtime adapters, resumable checkpoints, structured observability and layered evaluation. These are portable instructions and contracts; host runtime services remain external.
