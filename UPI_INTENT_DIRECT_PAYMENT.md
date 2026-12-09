# UPAY BICARES — Direct UPI Intent (No Razorpay Gateway)

## What this build does

This build removes Razorpay Standard Checkout from the customer loan-repayment path and uses a standard `upi://pay` intent link generated from the company UPI ID configured in Admin → System Settings.

This is **not a payment gateway / payment aggregator integration**. The UPI app and bank execute the transfer directly. UPAY cannot receive a trusted automatic payment-status callback from a plain browser deep link. Therefore every direct-UPI payment is created as `PENDING` and remains pending until Admin or an authorized Collector independently confirms the actual credit in the receiving bank account.

## Customer flow

1. Customer opens My Loans and chooses Pay Now.
2. Customer enters and confirms an amount within the current outstanding balance.
3. UPAY creates an immutable `UPI` payment record with a unique UPAY reference and snapshots the receiving UPI ID.
4. The checkout page creates a standard URI with `pa`, `pn`, `am`, `cu`, `tn`, and `tr` parameters.
5. Customer taps **Open UPI App**. On a supported Android phone/browser, the OS should hand off to an installed UPI app. Customer checks the payee and amount and enters their UPI PIN only inside that UPI app.
6. Customer returns to UPAY and optionally submits the UTR / bank reference.
7. Payment remains `PENDING`. Admin / authorized Collector checks the receiving bank account and chooses Confirm received or Mark failed / not received.
8. Only the existing authorized verification workflow allocates the payment to installments and updates the loan balance.

## Configure the receiving UPI ID

1. Sign in as Admin.
2. Open Admin → System Settings.
3. Enable **Allow UPI payment initiation**.
4. Enter the **Company receiving UPI ID / VPA** and the payee name.
5. Save settings.
6. Confirm that the VPA is active and that the bank/provider permits it to receive the company's business collections.

Do not use a personal UPI account for company collections unless the account provider, bank and applicable legal/compliance arrangements explicitly permit it. A personal VPA does not become a merchant account merely because it is placed in a business website.

## HTTPS and device testing

- Use the public HTTPS domain for the site. A click on a `upi://pay` link is a user-initiated deep-link handoff; HTTPS alone does not guarantee that a UPI app will open.
- Test on a physical Android phone with a supported UPI app installed, using Chrome or another compatible mobile browser.
- `127.0.0.1`, `localhost`, and private LAN IPs are not public deployment origins. For phone testing, use a deployed HTTPS domain or a properly configured HTTPS tunnel with the correct host and CSRF settings.
- Desktop browsers do not have an installed Android UPI app to launch. Open the page on an Android phone.
- iOS behaviour differs by browser and installed apps; this implementation is primarily intended for Android mobile web.
- The UPI app may ask the customer to review the prefilled payee and amount. Do not assume the app locks those fields; staff must verify the actual bank credit and amount.

## Payment security rules

- UPI PIN is never requested, collected, or stored by UPAY.
- A deep-link launch, browser return, customer declaration, screenshot, or customer-entered UTR is not proof of settlement.
- A payment row is created as `PENDING` before the app handoff, so a payment can be reconciled even if the browser closes after the transfer.
- Existing pending direct-UPI payment is resumed rather than creating another pending payment for the same loan.
- The receiving UPI ID and amount are snapshotted on the immutable Payment record.
- Only the existing authorized Admin / Collector verification path changes status to `VERIFIED`, allocates installments, and updates outstanding balance.
- If the customer was debited but the receiving account was not credited, do not mark the payment verified. Follow the customer's bank/UPI app dispute process.

## Removed from this build

- Razorpay create-order and verify endpoints.
- Razorpay Checkout JavaScript integration.
- Razorpay SDK dependency and Razorpay environment settings.

The `RAZORPAY` value remains in the Payment model's choices only to preserve compatibility with any historical Razorpay payment rows; this build does not create new Razorpay payments.

## Test checklist

1. Configure a valid receiving UPI ID in Admin → System Settings.
2. Confirm Pay Now is available to a customer with an active loan.
3. Select a valid amount and confirm it.
4. Verify that the payment row is created with method `UPI`, status `PENDING`, a unique UPAY reference, and the receiving UPI ID snapshot.
5. On Android HTTPS, tap Open UPI App and verify that the UPI app opens with payee, amount and note prefilled.
6. Return to UPAY and submit a test UTR; verify that it appears in Admin → Payment Management → Audit trail.
7. Confirm that loan balance does not change while the payment is pending.
8. Only after checking the receiving bank account, use Confirm received and verify that installment allocation and loan balance update exactly once.
9. Mark a test payment failed/not received and verify that no allocation or balance reduction occurs.
10. Confirm that refreshing/reopening Pay Now resumes the existing pending payment instead of creating a duplicate.

## Git and deployment

Never commit `.env`, database files, media uploads, backups, or customer documents. The `.gitignore` excludes these local/private files. Configure HTTPS, secure Django settings, PostgreSQL, backups, and production hosting separately before deployment.
