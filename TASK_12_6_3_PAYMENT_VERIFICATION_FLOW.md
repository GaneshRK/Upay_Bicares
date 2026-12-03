# UPAY BICARES – Task 12.6.3 Payment Verification Flow

## Intended lifecycle
1. Customer initiates a UPI payment using the active Collector destination and fixed amount QR.
2. Customer completes or cancels in their UPI app and returns to the website.
3. Customer submits the payment details/UTR if available. The app records `PENDING` (displayed as **Verification Pending**). A browser return, QR scan, screenshot, or customer declaration is not proof of settlement.
4. The receiving Collector/Admin checks the actual bank/UPI account statement for the matching credit, amount, date/time and UTR.
5. If the credit is present, choose **Confirm received**. The app changes the record to `VERIFIED`, allocates it to the EMI ledger, updates the loan balance and makes the receipt available.
6. If the credit is not present after checking, choose **Mark failed / not received**, and enter a reason. The app stores `REJECTED` (displayed as **Failed / Not received**). No EMI allocation or balance reduction occurs.

## Important failed/debited case
If the customer's bank account was debited but the receiving account was not credited, marking the app record failed does NOT itself refund money. The customer must raise a UPI dispute with their bank/UPI app using the UTR; the bank/PSP handles reversal or investigation. Do not create a refund or mark the payment paid unless the receiving account credit is confirmed.

## Security / accounting rules
- UPI Intent, QR scan, app close, redirect, screenshot and customer-entered UTR do not automatically verify settlement.
- Only verified credit updates the EMI ledger.
- Pending/rejected payments do not reduce the outstanding balance.
- The receiving Collector and UPI ID snapshot remain attached to the historical payment even if the active Collector changes later.
- No automatic webhook/bank API settlement confirmation is included in this direct-QR workflow.

## Test checklist
- Customer submits a UPI payment: status is Verification Pending.
- Customer loan balance is unchanged while pending.
- Authorized reviewer confirms actual bank credit: status becomes Verified, ledger allocation occurs, receipt becomes available.
- Authorized reviewer marks not received with a reason: status displays Failed / Not received, no ledger allocation occurs.
- Bank debit without receiver credit: customer follows bank/UPI dispute and reversal process; app record remains failed/pending according to review until reconciled.
