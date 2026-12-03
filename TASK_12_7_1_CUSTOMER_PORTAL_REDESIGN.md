# UPAY BICARES – Task 12.7.1
## Customer Portal Redesign

**Baseline:** Task 12.7.0 source backup (Version 12.6.6)
**Scope:** Customer dashboard and My Loans presentation, plus customer access to detailed loan statements.
**Database:** No model or schema changes; no migrations required.

## Customer-visible financial information
Each customer loan card displays only:
- Principal Amount
- Weekly Installment Amount (for weekly schedules)
- Installment Amount (for existing non-weekly schedules)
- Current Outstanding
- Existing Pay Now action when the existing payment route is available

The customer dashboard uses the same three financial values for each loan. It no longer shows aggregate Total Paid or Remaining Balance cards.

## Removed from customer My Loans
- Interest and total repayment values
- Amount paid summary
- Next payment / next due date and installment status
- Overdue installment breakdown
- Repayment schedule table and paid installment information
- Recent payment transaction history
- Customer-facing account statement link and statement PDF link
- Internal Active Collector availability details

Customer access to the detailed loan statement endpoint is denied for both HTML and PDF requests. Existing Collector/Admin statement access remains governed by the existing role and assignment checks.

## Preserved
- Existing customer login and role access
- Loan application flow
- Existing Pay Now route and payment submission behavior
- Existing loan, installment, payment, allocation and audit records
- Existing database schema and deployment settings

## Task completion checklist
- [x] Rebuild customer My Loans page with a clean responsive layout
- [x] Show Principal Amount
- [x] Show weekly installment amount from the first existing schedule row (or Installment Amount for non-weekly legacy schedules)
- [x] Show Current Outstanding
- [x] Keep Pay Now action
- [x] Hide interest and total payable information from customer dashboard/My Loans
- [x] Hide upcoming/paid installment details and payment history from My Loans
- [x] Remove statement and PDF links from customer My Loans
- [x] Deny customer direct access to detailed loan statement HTML/PDF endpoint
- [x] Remove dashboard Total Paid and Remaining Balance aggregate cards
- [x] Keep customer-facing UI text in English
- [x] Add regression tests for customer statement access and My Loans visible fields
- [x] Run Python syntax compilation
- [x] Verify ZIP archive integrity
- [ ] Run Django system checks and automated tests (Django is not installed in the build runtime and network access prevented installation)
- [ ] Verify visual rendering in a live browser/device

## Validation limitations
Python `compileall` passed. Django runtime checks and automated tests were not executable because Django is not installed in the isolated build runtime and package installation was unavailable. No claim is made that browser rendering or live database behavior has been verified. No live production database or customer data was included or modified.
