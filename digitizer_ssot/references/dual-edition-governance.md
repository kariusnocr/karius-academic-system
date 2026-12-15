# Dual-edition governance

## Source of truth
Advanced is the capability-complete source distribution. Compact is a separately maintained, self-contained deployment profile generated through deliberate capability composition, not blind concatenation.

## Promotion flow
1. Add or revise capability in Advanced.
2. Define the user-visible task contract and risk boundary.
3. Decide whether the capability belongs in Compact's core profile.
4. Update the relevant composite Compact skill and shared output rules.
5. Run Advanced and Compact conformance checks.
6. Record compatibility and migration notes.

## Parity
Parity means equivalent coverage of the Compact profile's declared use cases, not identical internal implementation or identical specialist granularity.

## Release controls
- Never silently remove safety, privacy, provenance, or uncertainty controls.
- Compact must not reference absent Advanced files.
- Keep edition versioning independent from Canonical IR versioning.
- Record source baseline and compiler version in release metadata.
