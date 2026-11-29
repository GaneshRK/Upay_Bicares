# UPAY BICARES – Approval, Payment Verification and Mobile Fixes

## 1. Automatic loan sanction on approval

New application approvals now create the loan account and all EMI schedule rows in the same database transaction as the approval action. The application is marked `ACTIVE` only after the loan and schedule have been created. The customer receives one notification containing the loan account number and a link to view the repayment schedule in **My Loans**.

The loan creation service is idempotent for an application: if its loan already exists, it returns that loan instead of creating a duplicate. Existing legacy applications that were previously left in `APPROVED` status are not bulk-converted automatically. Review those records first, then use the legacy sanction action on the application detail page to create their loan accounts.

## 2. Payment verification form fix

The global form busy-state JavaScript previously disabled the clicked submit button immediately. Since payment verification buttons carry `decision=verify` or `decision=reject`, disabled submit buttons can be omitted from the submitted form data. The script now copies the clicked submit button's name and value into a hidden input before disabling it.

The verification view remains POST-only and atomic. On verification it changes the payment to `VERIFIED`, allocates the payment oldest-installment-first, records the audit event and notifies the customer. If allocation raises a validation error, the transaction is rolled back so the payment does not remain verified without allocations.

**Operational reminder:** UPI app redirection is not proof of settlement. A Collector/Admin must independently confirm receipt (or a future gateway/bank webhook must confirm settlement) before verifying a payment.

## 3. Mobile browser testing

Responsive CSS refinements prevent the page shell, brand header, forms and content panels from exceeding the phone viewport. Wide data tables remain horizontally scrollable within their own containers.

### Testing a local development server from a phone

A phone cannot open `http://127.0.0.1:8000/` on the developer's PC; `127.0.0.1` on the phone refers to the phone itself.

1. Connect the PC and phone to the same Wi-Fi network.
2. Find the PC's LAN IPv4 address using `ipconfig` (for example `192.168.1.25`).
3. In the development `.env`, set `DEBUG=True` and add the PC address to `ALLOWED_HOSTS`, for example `127.0.0.1,localhost,192.168.1.25`.
4. Ensure `SECURE_SSL_REDIRECT=False` for this local HTTP-only test environment.
5. Start Django with `python manage.py runserver 0.0.0.0:8000`.
6. Allow Python/Django through Windows Defender Firewall on the private network if prompted.
7. On the phone, open `http://192.168.1.25:8000/` (replace the example with the actual PC IPv4 address).

Do not use `DEBUG=True`, HTTP, or permissive host settings on the public production site. Production must use HTTPS, a real domain in `ALLOWED_HOSTS`, correct `CSRF_TRUSTED_ORIGINS`, secure cookies and a production web server.

## 4. Runtime verification still required

Run these commands from the project directory in the developer's configured environment:

```powershell
python manage.py check
python manage.py test apps.core
python manage.py runserver
```

Then test on an actual phone:

- Sign in and open My Loans.
- Submit a new application, approve it as an authorized reviewer, and confirm the new loan and EMI schedule appear immediately.
- Submit a test payment and confirm it remains pending until independently verified.
- As an authorized Admin/Collector, click **Confirm received** and confirm the payment becomes verified, an allocation is created, and the customer receives a notification.
- Test the mobile menu, application form, My Loans, payment screen, notifications and tables at narrow screen widths.

Django runtime and real-device tests must be run against the user's configured database, browser and device before production release.

## Local-network mobile testing (Windows)
The configured `ALLOWED_HOSTS` must include the computer's current LAN IPv4 address. Start Django bound to all network interfaces:

```powershell
python manage.py runserver 0.0.0.0:8000
```

On the phone, connected to the same Wi-Fi network, open `http://<computer-lan-ip>:8000/`. Do not use `127.0.0.1` on the phone; that address points to the phone itself. If it does not connect, allow Python through Windows Defender Firewall on Private networks and confirm both devices are on the same Wi-Fi/LAN. Re-check the IPv4 address with `ipconfig` if the network changes. For local HTTP testing, keep `DEBUG=True` and `SECURE_SSL_REDIRECT=False`; do not use these development settings for a public deployment.


## UPI intent compatibility follow-up

The generated `upi://pay` query now encodes spaces as `%20` rather than `+`, while continuing to URL-encode reserved characters in payee name and transaction note. This improves compatibility with UPI apps whose intent parsers do not normalize plus signs consistently. It does not guarantee acceptance by every UPI app or bank; verify using the same receiver and amount, and keep payment status pending until independently verified.


## UPI intent parameter isolation (Task 12.4)

The UPI payment page now offers three diagnostic links: (1) receiver VPA + payee name, (2) receiver + payee + amount + INR currency, and (3) the original full intent including the transaction note. Use the links to compare app behavior and verify that the displayed receiver and amount are correct. Do not complete multiple transfers for the same instalment. A payment remains PENDING until independently verified; opening an intent or returning to the browser is not settlement evidence.

If all three variants are rejected while manual VPA entry succeeds, stop changing URI parameters and move to a merchant UPI gateway/QR integration with server-side order creation and verified webhook reconciliation.
