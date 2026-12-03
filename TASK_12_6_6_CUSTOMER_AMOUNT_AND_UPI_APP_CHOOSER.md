# UPAY BICARES – Task 12.6.6 Customer-entered amount and UPI app chooser

## Customer flow
- Loan Review / My Loans → Pay Now opens Payment Bill directly.
- Bill displays outstanding loan balance and Active Collector approved Personal UPI ID.
- No amount is prefilled in UPI URI or QR; customer enters amount in the UPI app.
- Separate best-effort buttons for GPay, PhonePe, Paytm and BHIM, plus QR/copy-UPI fallback.
- On return, customer enters actual paid amount and optional UTR; payment is Verification Pending.

## Amount correction
- Admin can correct only Verification Pending payment amounts.
- Collector can correct only if Supervisor and `can_verify_payments` is enabled, and payment is in their collection scope.
- Mandatory reason (minimum five characters); old/new amount, actor and reason are stored in append-only AuditLog.
- Verified/Rejected payments remain immutable.

## Safety and compatibility
- App-specific URI schemes are best-effort and vary by installed app/version; they do not bypass bank restrictions or create a PSP Collect Request.
- No fake `mc` merchant category is added to personal UPI.
- Payment is not Paid until receiving bank credit is checked and authorized verifier confirms it.
- No schema changes; existing Payment/User/AuditLog fields reused.

## Manual tests
1. Pay Now opens bill directly; no amount field before bill.
2. Four app buttons and QR have no `am` parameter.
3. Customer submission creates PENDING only.
4. Loan balance remains unchanged until verification.
5. Admin/supervisor corrections require reason and create audit event.
6. Unauthorized users and non-pending payments cannot be edited.
7. Verified payment allocates EMI exactly once.
