# Task 12.7.4 – Retire Active Collector and Personal UPI Dependencies

## Delivered
- Removed Collector personal UPI entry from Collector creation and profile UI.
- Removed Collector UPI approval and Active Collector selection routes.
- Removed old navigation links and the Active Collector dashboard panel.
- Collector creation now uses email, mobile, account status, group, and role flags only.
- Collector account deactivation no longer depends on an Active Collector assignment.
- Payment records remain centrally managed; company merchant UPI configuration remains separate from personal Collector UPI.
- Historical payment attribution fields remain available for existing records and audit/receipt continuity.

## Data preservation decision
No database fields or tables were dropped in this release. Existing User UPI columns, ActiveCollectorAssignment rows, and Payment receiving-attribution snapshots are retained as legacy historical data only. They are not exposed in Collector forms/admin UI and are not used by current payment routing. This avoids destructive changes and preserves existing production data. A later, separately backed-up archival migration can remove legacy columns/tables if explicitly approved.

## Validation
- Python syntax compilation: run at package build.
- ZIP integrity: run at package build.
- Django runtime tests: require the project's Django environment and must be run before production deployment.
- No schema migration required.
