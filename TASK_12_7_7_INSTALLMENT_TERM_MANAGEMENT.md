# Task 12.7.7 — Installment Term Management

## Scope delivered
- Admin can edit proposed installment terms on an application.
- Super Collectors (existing `role=COLLECTOR` plus `is_supervisor=True`) can also edit proposed terms for applications within their existing supervised group scope.
- Normal Collectors retain term-edit access only when both `can_edit_applications` and `can_modify_terms` are enabled.
- Backend authorization is enforced on the POST endpoint; hiding the form is not the security boundary.
- Term edits remain limited to applications before approval, rejection, or activation.
- Proposed terms remain separate from the customer's original requested terms.
- Existing revision history and audit logging are retained; audit details now identify the actor's role, supervisor status, and scope.

## Safety boundaries
- No active agreement, sanctioned amount, or existing installment schedule is modified.
- Approved, rejected, and activated applications remain locked against proposed-term edits.
- Super Collectors cannot edit applications outside their assigned/supervised group scope.
- Normal Collector permissions are unchanged.
- No database schema migration; existing fields, revision records, and audit log are reused.
- Payment allocation, payment verification, and gateway behavior are unchanged.

## Validation
- Python compileall and AST parsing passed.
- Template and route references checked.
- Django runtime tests require Django and a configured database; they were not run in this build environment.
