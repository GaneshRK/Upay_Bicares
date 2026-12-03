# UPAY BICARES – Stage 7 Revisions

## Loan-term editing
- Admin can revise loan contract terms, including principal, total interest, total payable, annual rate, interest calculation method, start date, repayment frequency, duration, future installment amount and next due date.
- Admin can grant `Modify application and active loan terms` to individual Collectors from Collector Management.
- A permission-granted Collector can edit loans assigned to them and to members of their Admin-assigned Collector groups; access remains group-scoped.
- Loans can be revised regardless of their current status. Completed or closed loans reopen as Active if revised terms create a new outstanding balance; otherwise they remain Completed.
- Installments with payment allocations and payment transactions are preserved. Only unallocated future schedule rows are revised or added.
- Every change is recorded in the audit log and the customer receives an in-app notification.
- Loan editing is denied unless the permission was explicitly granted in the Admin permission audit history.

## Collector role presentation
- New Collector creation no longer asks for a special Super Collector designation.
- Admin grants operational access using individual permission checkboxes.
- Legacy team-management records remain supported for backward compatibility, but the Super Collector title is removed from the customer/admin-facing navigation and templates.

## Customer loan and payment experience
- Customer loan cards show only principal amount and installment amount, plus one loan status.
- Removed total-paid and outstanding figures from the customer loan cards and dashboard cards.
- The displayed installment is the scheduled amount for the next unpaid installment, not the reduced balance after a partial payment.
- Payment now has an explicit amount-review and confirmation step before a payment attempt is created.
- The customer loan page and dashboard repeat the latest payment status and date. Payment status continues to distinguish a submitted/pending request from a verified payment. Test-mode success is not represented as a verified payment.

## Compatibility
- Enabled Django's built-in `django.contrib.humanize` app to fix the dashboard `{% load humanize %}` TemplateSyntaxError.
- No database schema migration is required. Permission grants are recorded in the existing append-only audit log.
