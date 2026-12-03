# UPAY BICARES – V12.8.1 Loan Edit & Persistence Fix

Base: V12.8.0 Stage 7

## Changes in this update

1. Removed **Annual interest rate (%)** from the live-loan edit form. The existing stored annual-rate value is retained unchanged for backward compatibility; it is no longer requested or overwritten by this form.
2. Removed **Next installment due date** as an editable field. The next existing unallocated installment date is retained automatically. If there is no unallocated installment, the schedule starts one frequency interval after the loan start date.
3. **Total payable** is now calculated as `Principal + Total interest`.
4. **Installment amount** is calculated from the remaining payable amount divided by remaining installments. The final installment absorbs any paise rounding remainder so the schedule totals exactly to the contract payout.
5. Added a browser-side preview for calculated total payable and average installment amount.
6. Kept the existing transaction, audit, notification and allocated-payment preservation workflow. The application summary is synchronized after saving.
7. Removed the next-installment date from the application-review summary card.

## Steps to use

1. Sign in as Admin (or a Collector who has been granted loan-modification permission).
2. Open Applications and select the customer application with an active loan.
3. In **Edit live loan details**, enter:
   - Principal amount
   - Total interest
   - Interest calculation method
   - Loan start date
   - Installment frequency
   - Total duration (number of installments)
4. Check the calculated total payable and installment amount.
5. Click **Save loan changes** and confirm.
6. Re-open or refresh the application page. Confirm that Principal, Total interest, Total payable, duration, frequency and installment schedule reflect the saved values.
7. Open **View full loan statement** and verify the revised schedule and outstanding balance.

## Calculation rules

- Total payable = Principal + Total interest.
- Future installment estimate = Remaining contract amount / remaining unallocated periods.
- The last generated installment is adjusted by the server to absorb rounding differences.
- Existing allocated installment rows and verified payment history are preserved.
- Existing next due date is kept automatically; the user does not enter it.

## Important validation

Python syntax compilation passed for all Python source files in this ZIP.

This is a source-code update, not a claim of a fully production-tested deployment. Run the Django system check and database-backed tests in the project's configured virtual environment before deployment. Test with a staging database and a loan that has both paid and unpaid installments. Do not run migrations from this release unless separately instructed; no schema changes were introduced by this patch.
