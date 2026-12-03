# UPAY BICARES – Task 12.6.4 UPI Bill Review and App Handoff

## Customer experience
1. Customer selects Pay Now and the backend validates the active approved Collector UPI destination.
2. The page presents a bill-style review: loan account, payee, UPI ID, exact amount, purpose and INR currency.
3. **Open UPI App** launches the standard `upi://pay` URI with the payee, amount, currency and transaction note pre-filled. The customer reviews and authorizes the payment in the selected UPI app.
4. **Decline / Cancel payment** returns to My Loans without submitting a payment record.
5. If the UPI app cannot open the intent or the bank blocks it, the customer can use the existing QR Gallery fallback.
6. After a successful transfer, the customer returns to the website and submits the amount actually paid and optional UTR. The record remains Verification Pending.
7. The receiving Collector/Admin checks the actual receiving bank account. Confirm received => Verified, EMI allocation, loan balance update and receipt. Not received => Failed / Not received with reason; no allocation or balance update.

## Important platform limitation
A standard UPI payment intent is a payer-initiated payment link. It can prefill payee/amount and open a compatible UPI app, but it cannot force Google Pay, PhonePe, Paytm or BHIM to display a standardized incoming collect-request bill with universal Confirm/Decline controls. A true UPI collect request / provider-generated payment request requires an eligible merchant/PSP/acquirer integration and the provider's API credentials, supported account model, server-side status verification and webhook/callback configuration. No such provider integration or credentials were present in this project source; this task does not pretend to create one.

## Accounting and refund rules
- App launch, app return, screenshot, QR scan or customer-entered UTR never marks a payment Paid.
- Only authorized Collector/Admin confirmation after independently checking the receiving account can verify a direct-UPI payment.
- Failed / Not received does not itself refund a debit. Customer must raise a dispute with their bank/UPI app if debited without receiver credit.
- Active Collector and UPI ID snapshots on payment records remain unchanged.

## Files changed
- `templates/customer/upi_payment.html`: bill-style review, Open UPI App action, Decline/Cancel action, QR fallback and precise verification guidance.
- Existing payment view, signed intent, Pending workflow, collector verification and ledger allocation were preserved. No database schema changes or migrations are required.

## Test checklist
- Verify bill shows the active Collector, UPI ID, loan ID and exact amount.
- Android with compatible UPI app: Open UPI App launches app and pre-fills payee/amount.
- Cancel action returns to My Loans and creates no payment.
- QR Gallery fallback still works if intent launch is blocked.
- After customer submits details, status is Verification Pending and loan balance is unchanged.
- Confirm received applies allocation exactly once; mark failed applies no allocation.
