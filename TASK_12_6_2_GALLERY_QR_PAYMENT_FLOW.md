# Task 12.6.2 – Gallery QR payment flow

## Why the flow changed
The direct `upi://pay` launch and the QR image contain the same UPI payee and amount, but UPI apps and banks can apply different restrictions to app-to-app intent launches, camera scans, and QR images imported from Gallery. The app cannot override a bank or UPI-provider restriction.

## Customer flow
1. Save the generated QR image to the phone, or use Share QR Image if Android supports image sharing.
2. Open the preferred UPI app.
3. Choose Scan QR / Scan & Pay, then Gallery.
4. Select the saved UPAY BICARES QR.
5. Confirm the payee and prefilled amount in the UPI app and authorize payment.

The QR still uses the Active Collector UPI ID selected at payment initiation. Existing payment submission and independent verification remain unchanged.

## Important limitation
Android does not provide a universal, supported way for a website to open every UPI app directly into its private scanner and silently inject a QR image. UPI apps control their own scanner and Gallery picker. Do not attempt to bypass a bank/app restriction. If Gallery import is also blocked for an account, contact the issuing bank/UPI app provider or use an approved merchant payment provider.
