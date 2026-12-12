# UPAY BICARES V12.9.1 – Release Notes

Base archive: `UPAY_BICARES_V12.9_DIRECT_NAVI_UPI.zip` supplied in this conversation.
This release is an incremental update from V12.9; it is not based on V12.8.3.

## Changes included

### Customer portal and payments
- Loan cards show the weekly interest field from the active installment schedule and a customer-facing balance derived as remaining principal plus the current period's unpaid interest.
- Payment amount screen shows this week's unpaid interest, minimum amount, and the customer-facing maximum.
- Server-side amount validation uses the same displayed maximum and rechecks the balance after locking the loan.
- The post-UPI return action is labeled clearly as **I Have Paid – Confirm Payment**.
- Submitting the return form notifies active Admin users and the loan's assigned Collector, then redirects the customer to Dashboard.
- A payment-return marker prevents duplicate notifications from repeated submissions.
- Payment remains `PENDING` until staff independently verifies actual bank credit. UPI handoff, return, or UTR is not proof of settlement.

### Loan/application identification
- Loan display number uses the linked global application sequence: for example, `APP000050` maps to `LN000050`.
- The same display loan number is used on customer cards and management screens where updated.
- Searching by a displayed `LN` number also checks the linked application sequence.
- Legacy loans without a linked application keep their primary-key-derived display number.

### Admin and Collector
- Payment records show the recorder's stable ID (`CUST...`, `COL...`, or `ADM...`) rather than their name.
- Collector payment page is view-only by default. Payment verification is shown and accepted only when Admin has explicitly granted `can_verify_payments`; payment amount editing is Admin-only.
- Collector dashboard uses one permission-scoped dashboard; the separate managed/active collector dashboard metrics are removed.
- Collector Reports navigation is removed and the Reports endpoint is Admin-only.
- Collector loan editing is restricted to loans assigned directly to that Collector.
- Collector dashboard amount-collected metric is the all-time verified collection total in the Collector's permitted scope.
- Permission defaults are deny; Admin must explicitly grant each access capability.
- Overdue list is based on contractual maturity: when the final scheduled week is reached and verified allocations leave principal unpaid, the loan appears overdue.
- After a final-week payment is verified, an overdue notification is sent to active Admin users and the assigned Collector if principal remains. The notification is recorded once per loan.

### Loan closure
- A loan can be closed only after its full contractual balance is repaid.
- Closing marks the linked application as `Loan Closed`.
- Closed loans remain viewable for history, but loan terms are read-only and cannot be edited.

### Application documents
- Loan application form now requires exactly two image uploads: one Aadhaar card image and one PAN card image.
- Aadhaar/PAN number text inputs and the additional income-document upload are removed from the customer form.
- Existing private document fields are reused (`identity_document` for Aadhaar and `address_document` for PAN) to avoid introducing new DB columns.

### UI, branding and local development
- Navigation bar is sticky while scrolling.
- Responsive CSS improves button wrapping, form sizing, and mobile/tablet layout to reduce overlap and vertically broken labels.
- Footer logo background is transparent; company name and footer headings are brighter.
- Footer Support section contains Terms and Conditions and Privacy Policy labels; copyright is centered and displays `© 2026 UPAY BICARES PRIVATE LIMITED. All rights reserved.`
- Developer credit displays `Developed by Ram Ganesh`; its link remains controlled by `DEVELOPER_WEBSITE_URL` in the environment.
- `.env.example` and `.env.production.example` allow `127.0.0.1`, `localhost`, `192.168.102.126`, and `10.195.168.126`.
- `run_windows.bat` runs `python manage.py runserver 0.0.0.0:8000`.

## Important limitations / verification notes (superseded where noted by V12.9.1.2)

1. **Superseded by V12.9.1.2:** customer principal/interest balances now use an interest-first ledger computed from verified Payment rows and bank-received dates. The old `PaymentAllocation` schedule table remains for legacy schedule compatibility and is no longer the source of truth for principal outstanding. Do not treat the displayed customer balance as a complete replacement for an audited principal/interest ledger.
2. The pending loan-closure review queue on the Admin dashboard has not been added.
3. Admin editing of customer profile details has not been added.
4. The ZIP's `apps/core/migrations/` directory contains only `__init__.py`. Do not overwrite production migration history or run this ZIP directly over the live VPS. Preserve the live migration files, take a database/media backup, reconcile migration history, and test on staging first.
5. Django is not installed in the build runtime, so Django system checks and database-backed tests could not be run here. Python syntax compilation and ZIP integrity checks are run separately.
6. Responsive CSS has not been physically tested on the target phones/tablets/browsers.
7. Navi intent amount is prefilled, but a third-party UPI app may still let the payer edit it. Staff bank-credit verification remains mandatory.
8. The footer contains the requested Terms and Conditions / Privacy Policy labels; legal policy text has not been authored because approved company wording was not supplied.
9. No actual `.env` file or secrets are included. Add the ALLOWED_HOSTS values to the server's private `.env` as well.

## Local Windows run

```bat
run_windows.bat
```

The script binds Django to `0.0.0.0:8000` so other devices on either allowed Wi-Fi network can reach the development server. The PC firewall must also allow inbound TCP port 8000.
