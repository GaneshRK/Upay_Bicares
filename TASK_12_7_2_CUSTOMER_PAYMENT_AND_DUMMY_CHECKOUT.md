> **Superseded:** The customer dummy-checkout flow described below is not used by the current UPI Intent build. `DUMMY_CHECKOUT_ENABLED` now defaults to `False`. See `UPI_INTENT_DIRECT_PAYMENT.md` for the current direct-UPI flow; no simulated success is used.

# Task 12.7.2 – Customer Payment Amount & Dummy Checkout

## Scope
- Replace the customer-facing personal UPI handoff with a customer-entered amount flow.
- Validate positive amounts not exceeding the current outstanding balance.
- Create a pending payment attempt and open a test-only dummy checkout.
- Simulate success, pending, and failure outcomes.
- Preserve existing payment verification and allocation controls.

## Payment safety
- Simulated success is **not** a real gateway confirmation and remains `PENDING`.
- Simulated pending remains `PENDING`.
- Simulated failure is recorded as `REJECTED`.
- No dummy result directly allocates a payment or reduces outstanding.
- Only authorized staff verification can transition a pending payment to verified and trigger allocation.
- Dummy attempts use the existing Payment table and do not require a schema migration.

## Configuration
`DUMMY_CHECKOUT_ENABLED` controls the test simulator. It defaults to enabled only in DEBUG mode and disabled otherwise. Keep it disabled in production.

## Routes
- `customer/loans/<loan_id>/pay/` – amount entry and payment attempt creation.
- `customer/payments/<payment_id>/checkout/` – dummy checkout simulator.
- `customer/payments/<payment_id>/result/` – result display.

## Gateway status
PhonePe integration remains on hold. No live payment gateway calls or credentials are used.
