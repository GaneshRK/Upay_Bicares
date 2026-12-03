# UPAY BICARES — Task 12.6: Same-Phone UPI QR Share & Gallery Flow

## Goal
Improve the 12.5 merchant QR payment experience for customers paying on the same Android phone, without assuming that every UPI app exposes a public scanner deep link.

## Customer payment flow
1. The server creates a merchant UPI QR containing the configured company VPA, approved payee name, INR currency, fixed amount and loan reference.
2. Customer taps **Share QR to UPI App**.
3. On browsers/devices supporting Web Share with files, the native Android share sheet opens with the QR PNG. The customer can choose an available receiving app or save/share the image.
4. If image sharing is unavailable or cancelled, customer can use **Download QR Image**.
5. Customer opens their UPI app and chooses **Scan & Pay → Gallery**, then selects the downloaded QR image. The UPI app should decode the payee and amount if it supports gallery QR import.
6. Customer checks the payee and amount and authorizes payment inside the UPI app.
7. Customer returns to UPAY BICARES and submits the actual amount and optional UTR. Existing status remains **PENDING** until independent bank-credit verification.

## Compatibility and important limitation
There is no single public Android intent/API supported by all UPI apps that guarantees opening each app's internal QR scanner or its Gallery picker. The website therefore uses the standards-based Web Share API to share the QR image where supported, and a direct QR download fallback. The exact share targets shown depend on the installed apps and Android/browser version. If a UPI app does not accept a shared image or import QR images from Gallery, use its Pay to UPI ID option or scan the website QR from a second device.

The Web Share API requires a secure context (normally HTTPS) and browser support. On the current HTTP test URL, the Download QR fallback remains available; deploy HTTPS before expecting the native share sheet to work reliably.

## Security and payment accounting
- No customer UPI PIN is requested or handled by the website.
- QR display, sharing, download, app switching, or customer-entered UTR is not proof of settlement.
- Payment submissions remain PENDING and do not allocate EMI or reduce the loan balance until an authorized Admin/Collector verifies actual credit in the company merchant bank account.
- The QR is not a way to bypass a blocked/restricted VPA. The bank/acquirer must resolve any merchant VPA restriction.

## Database / deployment
- No model changes or migrations.
- Existing merchant VPA settings and pending-payment verification flow are preserved.
- No `.env`, database, private uploads, media, or customer data is included in this source ZIP.


## 12.6 Active Collector UPI hotfix

- New UPI payment QR codes use the currently selected Active Collector's approved UPI ID, not a global Company Merchant UPI ID setting.
- Admin must create a Collector with a UPI ID, approve that UPI ID, and select the Collector under Active UPI Receiving Collector.
- Changing the Active Collector affects new payment initiations only. The payment intent and Payment record snapshot the receiver UPI ID and Collector, preserving historical attribution.
- A one-phone universal scanner launch is not available across all UPI apps. The supported cross-app method is standard UPI QR plus native share/download and Scan & Pay → Gallery.
- Payment submissions remain PENDING until the receiving account is independently checked.


### Admin setup for Active Collector routing
1. Open Admin → Collector Management.
2. Create the Collector and enter their receiving UPI ID.
3. Use **Approve UPI** only after checking the UPI destination/account with the Collector and the bank/provider.
4. Open **Payment Routing → Active Collector** and select that approved Collector.
5. New customer QR codes now use that Collector's UPI ID and the exact payment amount.
6. When the receiving Collector changes, select the new approved Collector; only future payment QR codes change.

Do not use an employee's personal UPI destination for company collections unless the company's legal/compliance and bank/provider arrangements explicitly permit it.
