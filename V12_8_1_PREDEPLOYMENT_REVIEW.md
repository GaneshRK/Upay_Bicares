# UPAY BICARES v12.8.1 – Pre-deployment review package

Base: UPAY_BICARES_v12_8_0_STAGE7_LOAN_MANAGEMENT_UPDATE
Purpose: reviewed handoff package. This is NOT certified as a complete production release.

## Existing functionality verified from source
- Stage 7 live loan-term editing endpoint and form are present.
- The loan edit view is transaction-wrapped and uses row locking.
- It preserves installment rows with payment allocations and updates/neutralizes only unallocated rows.
- It synchronizes the linked application's proposed-term snapshot after a live loan edit.
- It writes before/after term values and preserved installment IDs to AuditLog.
- It notifies the customer after a successful term change.
- Admin and permission-granted Collector scopes are enforced in the loan edit view.
- The project includes manual UPI QR / UPI ID submission and manual verification workflow.
- Existing dummy checkout is explicitly test-only; it is not a real gateway.
- Existing customer/application fields include name, email, phone, address, DOB, employment type, Aadhaar/PAN, document uploads, income, requested amount, frequency, duration, purpose and occupation.

## Excel source reviewed
Workbook: ADMIN -UPAY MICROFINANCE 2026-27 (Responses) (1).xlsx
Sheets:
- SUMMARY
- Form responses 1
- APPLICATIONS
- BORROWERS
- LOAN LEDGER
- FORMULA

`Form responses 1` columns:
Timestamp; SALES EXECUTIVE NAME; FULL NAME; FATHER/HUSBAND NAME; DATE OF BIRTH; GENDER; MOBILE NUMBER; ALTERNATE MOBILE NUMBER; WHATSAPP NUMBER; AADHAR NUMBER; PAN CARD; APPLICANT PHOTO; AADHAR FRONT; AADHAR BACK; PAN CARD PHOTO COPY; EB BILL (Recently paid); INCOME/SALARY PROOF; PERMANENT ADDRESS (As per Aadhar); TEMPORARY ADDRESS (Current Address); AREA (Current Address Area); DISTRICT; PINCODE; STATE; OCCUPATION; COMPANY/BUSINESS NAME; MONTHLY INCOME; LOAN PRODUCT; LOAN AMOUNT; LOAN INSTALLATION WEEK (RS.175); LOAN PURPOSE; REMARKS.

## Important gaps – do not deploy as if completed
1. PhonePe is NOT integrated. Current payment URL routes to a dummy test checkout when enabled; production online settlement requires a PhonePe merchant account, credentials, configured environment variables, signed callback/webhook verification, server-side status inquiry, idempotency and reconciliation. Never mark a payment verified from a browser redirect alone.
2. Google Pay / payment-provider KYC website requirements are NOT fully met by this codebase. Public pages and accurate business contact details, postal address, and transparent product/fee details must be published before resubmitting.
3. The Excel workbook contains more fields than the current application/customer models. In particular father/husband name, gender, alternate phone, WhatsApp, permanent/temporary addresses, area, district, PIN code, state, company/business name, sales executive, photo and separate KYC documents do not all have dedicated model fields. A migration-backed customer profile extension and tested import command are required before claiming the full Excel data is supported.
4. The workbook's `LOAN LEDGER` layout must be mapped and reconciled against actual verified payments before importing. Do not import spreadsheet balances as verified payment records without bank/UPI reconciliation.
5. The source README states this is an MVP foundation and that production controls, legal/compliance review, backup/restore drills and end-to-end testing remain necessary.

## KYC content that must be confirmed by the business before publication
- Exact registered legal entity name and trading name
- Customer-facing support phone number
- Customer-facing support email
- Full postal/registered office address
- Loan product names, principal ranges, interest calculation method, frequency, fees/charges, late-payment/penalty terms, eligibility and representative examples
- Privacy policy, terms, grievance/contact process and any required lender/NBFC/partner disclosures

Do not publish guessed contact details, addresses, rates or charges. Use the exact legal/business details and approved product terms.

## Validation performed for this package
- ZIP source extracted successfully.
- 28 Python files passed Python bytecode compilation.
- This is a static syntax check only. Django system checks, migrations against a copy of the production database, browser tests, payment-provider sandbox tests, webhook tests and end-to-end financial reconciliation were NOT run.

## Safe next deployment sequence
1. Back up the production database and media/private documents.
2. Clone production database into staging.
3. Resolve the Excel schema extension and import mapping with explicit duplicate handling.
4. Fix/verify loan duration, installment schedule and agreement display using representative 10-, 52- and partially-paid-loan test cases.
5. Integrate PhonePe only after merchant credentials and sandbox access are supplied; verify server-side.
6. Publish and verify accurate public KYC pages and fee disclosures.
7. Run Django checks, migrations on staging, full role-based UI tests, gateway tests, payment allocation tests and backup/restore drill.
8. Deploy only after sign-off.
