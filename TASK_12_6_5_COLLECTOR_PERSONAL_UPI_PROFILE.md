# UPAY BICARES – Task 12.6.5 Collector Personal UPI Profile

## Changes
- Added a Collector-only `My UPI Profile` page at `/collector/upi-profile/`.
- A Collector can submit or update their own personal UPI ID.
- UPI ID format is validated server-side.
- Any changed UPI ID automatically resets `upi_approved=False`.
- Existing Admin approval (`collector_upi_approval`) remains the only approval path.
- Existing Active Collector selection still requires an active Collector with an approved UPI ID.
- Existing payment records and ActiveCollectorAssignment UPI snapshots are not rewritten when a Collector edits their profile.
- Added an audit event `COLLECTOR_UPI_ID_SUBMITTED`.

## Compatibility and data safety
- Reuses existing `User.upi_id` and `User.upi_approved` fields.
- No model changes and no database migration required.
- Existing customer payment bill, UPI Intent, QR fallback, verification and immutable payment ledger are unchanged.

## Important limitation
This is a standard payer-initiated UPI Intent, not a bank/PSP-generated collect request or push notification. A personal UPI ID does not provide an API to push a bill popup into Google Pay/PhonePe. Payment is still marked verified only after the receiving Collector/Admin independently confirms bank credit.

## Manual test
1. Sign in as a Collector and open My UPI Profile.
2. Submit a valid personal UPI ID; verify status becomes Pending Admin approval.
3. As Admin, open Collector Management and approve that UPI ID.
4. Open Active Collector and select the approved Collector.
5. Open a customer loan payment bill and verify payee/UPI ID/amount are shown.
6. Change the Collector UPI ID; verify approval resets and it is no longer eligible for new active assignment until reapproved.
7. Verify existing payment records and historical assignment snapshots remain unchanged.
