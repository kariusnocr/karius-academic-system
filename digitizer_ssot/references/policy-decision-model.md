# Policy Decision Model
## Decision tuple
`actor × action × resource × data_class × authority × context × side_effect`.

## Outcomes
- `allow`: action is authorized within the stated scope.
- `deny`: action conflicts with policy or lacks authority.
- `approval_required`: a human decision is required before proceeding.
- `defer`: insufficient information; ask or investigate safely.

## Revalidation
Re-evaluate before each consequential side effect, including retries, scheduled jobs and delegated actions. Approval must identify action, target, scope, expiry and approver.
