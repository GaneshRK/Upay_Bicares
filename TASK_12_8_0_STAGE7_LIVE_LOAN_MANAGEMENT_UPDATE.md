# Stage 7 follow-up – Live loan management

- Application review now displays the activated loan contract separately from proposed application terms.
- Admin can edit live loan terms directly from the application review page; permission-granted Collectors can do so only within their assigned account/group scope.
- Saving terms updates the Loan contract, regenerates only unallocated future installments, preserves allocated installment/payment history, and synchronizes the application review's displayed proposed-term snapshot.
- Admin or a permission-granted in-scope Collector can close an active/suspended loan with a mandatory reason. Closure is audited and notifies the customer.
- Closing disables new customer payment submissions and removes the loan from active/overdue collection flows. Existing payment history and recorded remaining balance are preserved; closure does not imply debt forgiveness.
- No database schema change or migration is required.
