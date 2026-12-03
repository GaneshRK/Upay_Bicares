# Task 12.7.5 — Collector Permission Management

## Implemented
- Admin can configure an individual permission set for each normal Collector from Collector Management.
- The permission list includes customer directory access, customer add/edit capability flags, application view/review/edit/approve/reject, assigned-account access, payment viewing/verification, collection recording, reports, notification/reminder actions, term modification, and agreement activation.
- New Collector accounts receive every permission disabled. Admin must explicitly enable the required permissions.
- Existing Collector accounts keep their pre-release behavior until Admin edits and saves their permissions.
- Permission updates are recorded with actor, Collector ID, full new permission state, and timestamp in the existing append-only AuditLog.
- Collector navigation and dashboard quick actions are filtered by the saved permission state.
- Server-side guards enforce customer directory, cash/collection recording, application review notes, payment listing/receipts, reports, overdue account viewing, and reminder actions. Existing application decision, term editing, payment verification, and assigned-account scope checks remain in place.
- Inactive accounts remain unable to authenticate; permission checks also reject inactive Collector accounts.
- No database schema migration was added. Expanded permission state is stored in the existing append-only AuditLog JSON details to avoid an unsafe initial-migration retrofit on this project.
- No Active Collector or personal UPI workflow was reintroduced. No PhonePe integration or payment-allocation logic was changed.

## Scope notes
- `Add customers` and `Edit customers` are configurable permission flags, but this release does not add new Collector customer-creation or customer-edit routes because those workflows do not currently exist in the application.
- Super Collector administration remains Task 12.7.6.
- Admin/Supervisor installment-term management remains Task 12.7.7.

## Validation
- Python AST parsing and compileall checks passed.
- Runtime Django tests were not run in the build environment because Django is not installed there. Run the project's full test suite and a database-backed smoke test before production deployment.
- No production database, `.env`, media, or private-upload files are included in this source ZIP.
