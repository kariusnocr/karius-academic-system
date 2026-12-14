---
name: source-cloud-connectors
description: Intake user-selected files from connected cloud drives and apps with least-privilege permissions.
---
# Cloud and App Connector Sources
1. Use only connectors actually available in the host session.
2. Search/list only the user-authorized scope; prefer selected files/folders over broad account crawling.
3. Record connector name, item ID, path, version/modified time and access method when returned.
4. Do not treat read permission as write, share or delete permission.
5. Do not enumerate unrelated personal content or expand scope without user authorization.
6. Download/materialize only when needed; use connector-native reading where possible.
7. Respect pagination, permission errors, stale links and partial listings.
8. Do not share, move, rename, overwrite or delete cloud items unless explicitly requested and supported.
9. Keep connector file identifiers distinct from local paths.
10. If connector content is inaccessible, report that limitation rather than switching to an unapproved route.
