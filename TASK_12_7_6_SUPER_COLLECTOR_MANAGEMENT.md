# Task 12.7.6 — Super Collector Management

## Scope delivered
- Uses the existing `is_supervisor` account flag as the Super Collector designation; no new role value or database field was introduced.
- Adds a separate Super Collector dashboard and team-management page.
- Super Collectors can manage normal Collector membership only in groups already assigned to them.
- Super Collectors can add/remove normal Collectors from their own groups, activate/deactivate those group members, and update delegated per-Collector permissions.
- Super Collector management endpoints enforce group membership and reject attempts to manage another Super Collector or an out-of-scope Collector.
- Permission changes are written to the append-only audit log and are read by the existing permission-state resolver.
- Admin retains control over creating/designating Super Collectors and assigning groups. Super Collectors cannot access Admin-only management routes.
- Existing group, Collector, customer, payment, and audit records are preserved.

## Database
- No schema migration. Existing `User.is_supervisor`, `CollectorGroup.members`, `CollectorLoanPermission`, and `AuditLog` are reused.

## Tests added
- Separate Super Collector dashboard.
- Group-scope restriction for management.
- Delegated permission update and audit record.
- Add/remove normal Collector group membership.
- Normal Collector denied Super Collector management access.

## Validation
- Python compileall and AST parsing passed.
- ZIP integrity passed.
- Django runtime tests could not run in this build environment because Django is not installed.
