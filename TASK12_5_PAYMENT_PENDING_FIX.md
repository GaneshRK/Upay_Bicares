# UPAY BICARES — Task 12.5: Merchant UPI QR and Pending Payment Fix

## Goal
Replace the fragile direct UPI-app deep-link launch from Task 12.4 with a company Merchant UPI QR / copy-and-pay flow, while preserving the existing manual payment-verification ledger.

## What changed

- Customer payments now use the company Merchant UPI ID configured in **Super Admin → System Settings** (`merchant_upi_id`) and the merchant display name (`merchant_payee_name`). Collector personal UPI IDs are not used as customer payment destinations.
- Added validation for the configured VPA and display name.
- Added a dynamic UPI QR with the company VPA, payee name, amount, INR currency and loan reference.
- Added a same-device **Copy UPI ID** flow for customers who cannot scan a QR displayed on their own phone.
- Removed the direct UPI deep-link launch button and diagnostic links from the customer page.
- Customer can enter the amount actually paid and an optional UTR/reference.
- Payment submission creates a `PENDING` record displayed as **Verification Pending**. It does not allocate EMI, change the loan balance, or issue a receipt.
- Existing Collector/Admin verification is retained. Active Collector selection now assigns verification work only and no longer controls the customer payment destination.
- Added duplicate signed-session protection and duplicate non-empty UTR/reference checks remain in place.
- Manual staff-entered UPI records also snapshot the configured company Merchant VPA.

## Super Admin setup

1. Sign in as Super Admin.
2. Open **System Settings → Payment and notification options**.
3. Enable **Allow UPI payment initiation**.
4. Enter the company's actual Merchant UPI ID / VPA.
5. Set the merchant display name to `UPAY BICARES` (or the bank-approved display name).
6. Save settings.

Do not enter a Collector's personal UPI ID. The VPA must be the company's own active merchant destination and approved by the bank/payment provider for this collection purpose. No sample VPA is preconfigured.

## Customer flow

1. My Loans → Pay Now → enter amount → Continue to payment.
2. Scan the QR from another device, or copy the company VPA and enter it manually in any supported UPI app.
3. Confirm the payee shown by the UPI app, enter/confirm the amount and complete the transfer.
4. Return to UPAY BICARES, enter the actual amount paid and optional UTR/reference, then submit.
5. Payment appears as **Verification Pending**. EMI balance remains unchanged until the existing Collector/Admin verification action is completed.

## Test coverage added/updated

- Payment page shows company Merchant VPA and a generated QR.
- Payment page does not expose a direct UPI deep-link anchor.
- Missing company VPA blocks initiation and creates no payment.
- Submitted payment stores the company VPA and remains `PENDING`.
- Pending submission does not reduce loan balance.
- Reusing the same signed payment session creates only one payment.
- Amount above current loan balance is rejected.

## Validation performed in this build environment

- Python `compileall` passed for the Django project source.
- QR generation smoke test passed; generated a valid PNG payload for a sample VPA.
- Full Django test suite could not be executed in this build environment because Django is not installed and package download/network access is unavailable. Run the project test suite in the project's configured Python environment before deployment:

```bash
python manage.py test apps.core
```

## Scope / limitation

This task fixes the application's dependency on direct `upi://pay` launch and gives customers QR and manual VPA entry paths. It cannot override a bank's or UPI app's merchant-account restrictions, and it does not automatically detect settlement. The configured company Merchant VPA must be live and eligible. The Collector/Admin manual verification workflow remains the final internal control before EMI allocation.
