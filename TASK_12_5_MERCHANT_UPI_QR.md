# UPAY BICARES – Task 12.5 Merchant UPI QR and Receiving Route

## What changed
- Adds a configurable UPI destination mode in Super Admin > System Settings.
- Preserves the existing approved Collector UPI mode for backward compatibility.
- Adds Company Merchant UPI mode using a bank/provider-issued merchant VPA and payee name.
- Generates a scannable QR from the same amount-bound UPI intent and displays a copyable VPA.
- Keeps the active Collector attribution in the payment record and keeps all customer-submitted UPI payments pending until independently verified.
- Uses a transaction reference in the UPI intent and retains duplicate-submission protection.

## Required setup before using Merchant mode
1. Obtain a company merchant UPI VPA from the company's acquiring bank/authorized provider after its KYC and business-category approval.
2. Confirm that the merchant VPA can receive the company's loan repayments and that the acquiring bank/provider permits this business use.
3. In Super Admin > System Settings, choose `Company Merchant UPI`, enter the merchant VPA and the exact payee name returned by the bank/provider, then save.
4. Perform a small authorized test payment and confirm the credit in the merchant bank statement/merchant app.
5. Only then enable merchant mode for customer collections.

## Important limitations
- A QR code is only an encoded UPI payment address; it cannot remove a bank, PSP, or NPCI restriction on a recipient VPA/account. If the bank blocks the merchant VPA, the bank/provider must resolve it.
- This is a direct UPI intent/QR flow, not a payment gateway. It does not provide an authenticated webhook or automatic settlement confirmation. Do not automatically mark a payment successful from a browser return, screenshot, or customer-entered UTR.
- Payment status remains `PENDING` until an authorized Admin/Collector independently confirms the credit in the actual receiving account.
- The payment's receiving Collector remains recorded for attribution, but in Merchant mode funds are directed to the company merchant account. Ensure the verification permissions and operational reconciliation process match that arrangement.
- No customer UPI PIN is requested, collected, or stored.

## Install and test
```bash
pip install -r requirements.txt
python manage.py check
python manage.py test apps.core
python manage.py runserver
```

For an existing deployment, take a database backup before updating the code. This task adds no database model fields or migrations; it stores merchant settings in the existing SystemConfiguration JSON field. Run `collectstatic` after deployment.
