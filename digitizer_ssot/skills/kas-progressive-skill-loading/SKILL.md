---
name: kas-progressive-skill-loading
description: Load skill instructions and references incrementally to control context use and reduce instruction conflicts.
---
# Progressive Skill Loading

## Purpose
Use staged loading instead of placing the entire skill library into every task context.

## Loading stages
1. **Bootstrap:** load the edition entrypoint and core safety rules.
2. **Route:** identify task type, domain, modalities, output and risk.
3. **Select:** resolve the minimal skill set and dependencies.
4. **Load:** load selected skill instructions; fetch references only when needed.
5. **Expand:** add a skill only when a concrete unmet requirement appears.
6. **Retire:** stop carrying irrelevant skill instructions into later stages when the host supports context scoping.

## Constraints
- Preserve mandatory global policies across all stages.
- Resolve version and dependency conflicts before loading.
- Do not unload instructions required to interpret an active operation.
- If dynamic loading is unsupported, simulate staged selection by consulting only relevant sections.
- Record selected skills and the reason for selection in the task trace.
