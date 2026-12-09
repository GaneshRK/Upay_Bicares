# UPAY BICARES — Razorpay Standard Checkout (V12.8.3)

## Payment behaviour

- Customer loan repayments use the Razorpay Standard Checkout gateway. No local/simulated success is used by this flow.
- The server creates a Razorpay order in INR and creates a UPAY `PENDING` payment record tied to that order.
- The browser callback is not trusted by itself. The server validates the Razorpay signature, fetches the payment from Razorpay, and checks order ID, amount, currency, and `captured` status.
- Only after those checks does UPAY mark the payment `VERIFIED`, allocate it through the existing installment allocation service, synchronize the loan balance, and write audit/notification records.
- A failed/uncertain gateway response never reduces the loan balance. Do not retry a payment if the gateway may have charged it; reconcile the Razorpay Dashboard transaction first.
- Razorpay secrets remain server-side. Only the public Key ID is sent to Checkout.

## 1. Install the gateway SDK in the same virtual environment as Django

From the folder containing `manage.py`, activate the project's virtual environment and run:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -c "import razorpay; print('Razorpay SDK ready')"
```

The `python` command above must resolve to the same `.venv` interpreter used to run `manage.py`. `python manage.py check` alone does not prove that the Razorpay SDK is installed or that Razorpay credentials can authenticate.

## 2. Configure test mode for development

Copy `.env.example` to `.env` in the project root (the same folder as `manage.py`). Set the test Key ID and test Key Secret from the Razorpay Dashboard:

```dotenv
RAZORPAY_MODE=test
RAZORPAY_KEY_ID=rzp_test_your_key_id
RAZORPAY_KEY_SECRET=your_test_key_secret
```

Do not paste the secret into source code, templates, JavaScript, Git, screenshots, or support chats. Restart Django after editing `.env`.

## 3. Validate a real gateway test transaction

1. Confirm `RAZORPAY_MODE=test` and that the Key ID starts with `rzp_test_`.
2. Run `python manage.py check` and start Django again.
3. Sign in as a customer with an active loan and select a payment amount not greater than the displayed outstanding balance.
4. Click **Pay securely**. Razorpay Standard Checkout must open from the gateway script.
5. Complete a test-mode transaction using the test payment method/instructions shown in the Razorpay Dashboard. Test mode does not debit real money.
6. Confirm the payment is `VERIFIED` in UPAY only after Razorpay reports it as `captured`; verify the payment allocation and updated outstanding balance.
7. Check the Razorpay Dashboard test-mode transaction and compare its order/payment IDs with the UPAY payment record.

If order creation fails, the browser now shows an actionable error and the Django terminal/server log records the underlying exception. Never share the Key Secret when sharing logs.

## 4. Switch to live mode for production

Do this only after test-mode transactions pass and the Razorpay account is activated for live payments:

```dotenv
DEBUG=False
RAZORPAY_MODE=live
RAZORPAY_KEY_ID=rzp_live_your_live_key_id
RAZORPAY_KEY_SECRET=your_live_key_secret
```

Use the live Key ID and live Key Secret as a pair from the Razorpay Dashboard. The application rejects a test/live mode and Key ID prefix mismatch. Do not put live credentials in the ZIP or commit them. Configure the production domain, HTTPS, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, a strong `SECRET_KEY`, PostgreSQL, static/media serving, and a production WSGI/ASGI server before launch.

## 5. Endpoints

- `POST /api/payments/razorpay/create-order/`
- `POST /api/payments/razorpay/verify/`

Both endpoints require an authenticated customer session and Django CSRF protection.

## 6. Operational requirement before production

Configure a Razorpay webhook for payment events (at minimum `payment.captured`, and refund events if refunds are enabled) and implement/reconcile webhook delivery before relying on this as a production payment ledger. The current browser verification path safely handles a completed checkout callback, but it cannot recover automatically if a customer closes the browser or loses connectivity after the gateway captures money. Reconcile uncertain payments in the Razorpay Dashboard before asking the customer to pay again.

## Troubleshooting

- `Razorpay SDK is missing`: run the pip commands in section 1 using the active `.venv`.
- `Key ID does not match`: use `rzp_test_...` with `RAZORPAY_MODE=test`, or `rzp_live_...` with `RAZORPAY_MODE=live`.
- `502` from order creation: inspect the Django terminal/server log for the exception type and stack trace. Check outbound internet access, DNS/TLS, credentials, account activation, and the active environment file.
- Never mark a payment verified manually merely because Checkout displayed a success message. The server-side Razorpay verification is authoritative.
