# Platform Compatibility and Portability

## Design goal
The same skill instructions should be reusable across AI platforms with different skill loaders, tool names, file APIs, memory models and execution environments.

## Supported integration patterns
1. Native skill directory with relative references.
2. Single root skill plus attached specialist/reference files.
3. Project/system prompt plus knowledge files.
4. Agent framework that loads instructions from a repository.
5. Manual specialist inclusion where nested skill calls are unavailable.

## Portability rules
- Use Markdown and JSON as the baseline interchange formats.
- Keep instructions independent of vendor-specific function names.
- Treat all tool names in examples as conceptual unless a host adapter confirms them.
- Do not assume filesystem paths, shell access, Python, network access, browser access or persistent memory.
- Do not require a particular model, vector database, cloud service or orchestration framework.
- Keep optional integrations outside the core skill.
- Keep relative references and avoid absolute paths.
- Provide graceful degradation when an optional capability is missing.

## Agent platform setup
The host-specific installer or user should:
- place the root skill where the platform loads instructions;
- keep specialist and reference paths accessible;
- expose available file/media tools;
- define output location and permission boundaries;
- configure any optional OCR/ASR/document engines separately.

## Runtime compatibility check
Before processing, the agent should report:
- instruction loading: available/unavailable;
- file input/output: available/unavailable;
- image/PDF rendering: available/unavailable;
- OCR/HTR/ASR: available/unavailable per modality;
- code execution: available/unavailable;
- persistent checkpoint: available/unavailable;
- external processing: allowed/disallowed/unknown.

Do not claim universal compatibility with every AI platform. Compatibility means the instruction architecture is portable; actual execution depends on each host's capabilities and policies.
