# Risk and Approval Matrix

| Action class | Default | Approval |
|---|---|---|
| Read user-provided source | allowed within scope | no extra approval |
| Search public information | allowed when relevant | no extra approval |
| Create new local derivative | allowed when requested | no extra approval |
| Modify/overwrite existing file | stop | explicit approval |
| Send message / publish / share | stop | explicit approval |
| Purchase / payment / transfer | stop | explicit approval and tool permission |
| Delete / revoke access | stop | explicit approval |
| Execute imported code/macros/SQL | disabled by default | explicit request plus safe environment |
| External transfer of private data | stop | explicit informed approval |
| High-impact health/legal/financial decision | constrained | professional review as appropriate |
