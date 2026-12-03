# UPAY BICARES v12.8.0 – Stage 2: Super Collector Portal UI

## Included changes
1. Hide Overdue EMIs from the Super Collector navigation.
2. Hide Reports from the Super Collector navigation.
3. Rename the shared Dashboard navigation label to Team Dashboard for Super Collectors.
4. Keep the Super Collector Portal link, assigned-group dashboard, group management, and recent team activity available.
5. Normal Collector navigation is unchanged; their existing permissions still control access to Overdue EMIs and Reports.

## Scope and safety
- UI/navigation changes only.
- No database schema or payment data changes.
- Existing group assignment and team management backend behavior is unchanged.
- The Stage 1 Super Admin navigation and currency formatting changes are retained.

## Validation
- Python source compilation checked.
- ZIP integrity checked.
- Django runtime/browser testing was not performed in this environment.

## Deployment
Back up the current project and database, extract this ZIP, preserve production environment configuration and database files, then restart Django.
