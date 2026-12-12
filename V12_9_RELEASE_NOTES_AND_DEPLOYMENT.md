# UPAY BICARES V12.9 — Build Notes and Test Gate

Build base: the uploaded `UPAY_BICARES_V12.8.3_DIRECT_UPI_INTENT.zip`.

## Included in this V12.9 build

- Direct UPI checkout now has a primary **Pay with Navi UPI** action targeting Android package `com.naviapp`, plus a standard UPI-app chooser fallback.
- The UPI URI carries the saved payee, VPA, amount, currency and UPAY reference. The payment remains `PENDING` until an Admin or authorized Collector verifies actual bank credit.
- Customer loan cards show principal, installment, weekly interest and outstanding contract balance. Customer-facing loan statement links have been removed from the portal.
- Customer dashboard loan cards use **Pay Now** instead of **View Loan**.
- Payment amount entry displays a minimum based on the current installment interest and caps the amount at the current outstanding contract balance; the server validates both values again before creating the payment.
- New loan sanction terms use a per-week/per-installment interest amount (not an annual percentage) and calculate total payable as principal + per-period interest × number of periods. Average installment is calculated automatically.
- Live-loan term editing presents the per-period interest amount and recalculates total interest, total payable and average installment.
- Overdue reminder generation notifies the customer, active Admin accounts and the loan's assigned Collector. When verified payments complete a loan's contract balance, Admin and the assigned Collector receive a closure-review notification.
- Admin dashboard pending-verification tile shows a count only, not a currency total.
- Customer directory is linked from Admin navigation. Customer detail pages expose the application history and existing protected document-view links.
- Branding controls are embedded in System Settings. Logo cache-busting is applied to the navbar, footer and browser favicon.
- Navigation header is sticky; navigation icons were removed; footer has a redesigned multi-column layout.
- Collector creation no longer presents the Group field. Existing group records remain in the database for legacy/supervision compatibility.
- Session persistence is extended to a sliding 30-day period; explicit Logout still ends the session.
- Per-file document upload limit is fixed at 5 MB.
- Responsive CSS refinements cover the header, cards, tables, forms, spacing and footer at mobile/tablet widths.
- Footer credit reads **Developed by Ramganesh**. To make it a clickable link, set `DEVELOPER_WEBSITE_URL` in the server environment to the actual website URL. No URL was guessed.

## Important limits — do not treat these as completed

The uploaded source has no migration files beyond `apps/core/migrations/__init__.py`. It also does not contain a separate principal/interest allocation ledger. These items need a properly versioned database migration and full regression testing before production use:

1. **Principal-only outstanding balance and payment waterfall:** the existing `PaymentAllocation` model stores only one allocation amount. It does not separately record interest paid and principal paid. Existing FIFO allocation therefore cannot reliably implement the requested rule “charge only this week's interest, then apply every remaining rupee to principal, without prepaying future weeks' interest.” The UI still labels the displayed figure as outstanding contract balance, not outstanding principal. Do not rename it as principal balance.
2. **Aadhaar/PAN front and back uploads:** current application schema has one identity document plus address and income documents. Separate Aadhaar-front, Aadhaar-back, PAN-front and PAN-back file fields require new model fields, private storage validation, protected document endpoints and migrations.
3. **Customer profile editing from Admin:** customer detail is currently a view/review surface; a complete Admin-only profile-edit workflow and audit trail have not been added.
4. **Pending closing queue:** automatic completion status and the existing manual close workflow remain; a separate Admin dashboard queue for review-and-close is not fully implemented.
5. **Navi amount locking:** UPI Intent pre-fills the exact amount. A website cannot force a third-party UPI app to make that amount non-editable; the customer must review the amount in Navi. The server-side payment record remains immutable and staff must verify actual bank credit.

## Navi compatibility

The Navi Android app package identifier is `com.naviapp` (Google Play listing: https://play.google.com/store/apps/details?id=com.naviapp). The targeted Android Intent is best-effort and depends on Navi being installed and accepting the standard UPI `pay` intent. If it is not installed or does not accept the intent, the customer can use the fallback UPI-app chooser.

## Deployment and verification

1. Back up the production database and private media before replacing application files.
2. Preserve the server `.env`, database, media/private uploads and existing deployment secrets. Do not overwrite them with example files.
3. Deploy this source to a staging copy first.
4. In the project virtual environment run:
   - `python manage.py check`
   - `python manage.py test`
   - `python manage.py migrate`
   - `python manage.py collectstatic --noinput`
5. Configure `DEVELOPER_WEBSITE_URL` to the intended personal website URL if the footer credit should be clickable.
6. On a physical Android phone, open the public HTTPS site in Chrome, test the Navi button with Navi installed, then test the standard UPI fallback.
7. Verify that opening Navi does not mark a payment as paid. Confirm the bank credit independently before staff uses **Confirm received**.
8. Test the responsive layout at narrow mobile, large mobile, portrait tablet, landscape tablet and desktop widths.

## Build validation

This archive is a source build, not a claim of production certification. The current build environment did not have Django installed, so Django system checks, migrations and the full test suite could not be executed here. Complete the deployment test gate above before replacing the live application.
