# UPAY BICARES v12.8.0 – Stage 1

## Included changes
1. Removed these items from the Super Admin navbar:
   - Overdue EMIs
   - Reports
   - Audit & Security
   - Backups
   - Verification Collector
2. Removed Reports & Analytics and Audit Logs quick links from the Super Admin dashboard.
3. Formatted Super Admin dashboard Collected Amount using Indian digit grouping and exactly two decimal places (e.g. ₹1,23,456.78).

## Scope and safety
- This is a frontend/navigation-only stage.
- Shared URLs, backend views, database models, payment records, and collector navigation have not been deleted or changed. This avoids breaking any existing role workflows that may still depend on shared pages.
- No database migration is required.
- Stage 1 does not include loan-term editing or customer/collector portal changes; those are later stages.

## Validation
- ZIP integrity checked after packaging.
- Python source compilation checked.
- Django runtime/browser testing was not performed in this environment.

## Deployment
1. Back up the current project and database.
2. Extract this ZIP.
3. Replace the existing project code with the extracted project (preserve your production `.env` and database).
4. Restart the Django application.
