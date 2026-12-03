# UPAY BICARES v12.8.0 – Stage 4: Customer Management & Loan Visibility

## Included
- Customer directory search supports name, email, Customer ID, registered phone number and application phone number.
- Added a customer profile/details page for Admin and authorized Collector/Super Collector access.
- Customer details page shows contact details, loan accounts, applications, total outstanding and loan statement links.
- Customer My Loans cards now show total payable, total paid, outstanding, repayment frequency, next due date and next installment amount.
- Customer can open their own loan statement; ownership is enforced server-side.
- Customer statement shows effective Fully Repaid status when verified payments clear the full loan payout, even if an old record still has ACTIVE status.
- Existing payment verification and allocation rules are unchanged.
- Stage 1, Stage 2 and Stage 3 changes are retained.

## Access control
- Customers can only open statements for loans belonging to their own account.
- Collectors can only view customers and loans in their assigned collection/team scope.
- Admin can view all customers and loan accounts.
- Customer profile page is read-only; no customer profile or financial ledger edits are introduced.

## Database / validation
- No database migration required.
- Python compilation and ZIP integrity are checked.
- Full Django runtime/browser/database integration testing has not been run.
- Back up production data and test with a staging database before deployment.
