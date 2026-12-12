"""Pure repayment schedule arithmetic shared by loan restructuring workflows."""
from decimal import Decimal, ROUND_HALF_UP


CENT = Decimal("0.01")


def build_installment_amounts(total_payable, duration):
    """Split a rupee amount into exactly `duration` paise-accurate installments."""
    total = Decimal(total_payable).quantize(CENT, rounding=ROUND_HALF_UP)
    if duration < 1:
        raise ValueError("duration must be at least one installment")
    total_paise = int(total * 100)
    base, remainder = divmod(total_paise, int(duration))
    return [
        (Decimal(base + (1 if index < remainder else 0)) / 100).quantize(CENT)
        for index in range(int(duration))
    ]


def fifo_payment_allocations(payments, installments):
    """Allocate chronological payment tuples (id, amount) to installment tuples (id, number, amount).

    Returns (allocation tuples, unallocated credits by payment id). A transaction
    can be split across installments; its original identity and amount are not changed.
    """
    ordered_payments = [(pid, Decimal(amount).quantize(CENT)) for pid, amount in payments]
    remaining = {pid: amount for pid, amount in ordered_payments}
    cursor = 0
    allocations = []
    for installment_id, number, scheduled in installments:
        due = Decimal(scheduled).quantize(CENT)
        while due > 0 and cursor < len(ordered_payments):
            payment_id, _ = ordered_payments[cursor]
            available = remaining[payment_id]
            if available <= 0:
                cursor += 1
                continue
            applied = min(due, available)
            allocations.append((payment_id, installment_id, number, applied))
            due -= applied
            remaining[payment_id] -= applied
            if remaining[payment_id] <= 0:
                cursor += 1
    return allocations, {pid: amount for pid, amount in remaining.items() if amount > 0}


def interest_first_payment_ledger(payments, due_dates, interest_values, principal,
                                   principal_components=None, as_of=None,
                                   starting_principal_remaining=None, starting_interest_paid=None,
                                   starting_paid_off_date=None, frozen_splits=None):
    """Pure interest-first ledger: accrued interest is paid before principal.

    `payments` contains (payment_id, amount, received_date) tuples. Each payment
    first clears interest for installments due on its received date, oldest week
    first; any remainder reduces principal. Future interest stops accruing once
    principal reaches zero.
    """
    from datetime import date

    due_dates = list(due_dates)
    interest_values = [Decimal(value).quantize(CENT) for value in interest_values]
    principal_components = [Decimal(value).quantize(CENT) for value in (principal_components or [])]
    principal_remaining = (Decimal(principal) if starting_principal_remaining is None else Decimal(starting_principal_remaining)).quantize(CENT)
    starting_interest_paid = list(starting_interest_paid or [])
    interest_paid = [(Decimal(starting_interest_paid[index]).quantize(CENT) if index < len(starting_interest_paid) else Decimal('0.00')) for index in range(len(interest_values))]
    paid_off_date = starting_paid_off_date
    splits = dict(frozen_splits or {})

    ordered = sorted(
        [(pid, Decimal(amount).quantize(CENT), received) for pid, amount, received in payments],
        key=lambda item: (item[2], str(item[0]))
    )
    for payment_id, amount, received_on in ordered:
        eligible_count = sum(1 for due in due_dates if due <= received_on)
        eligible_count = max(1, min(eligible_count, len(due_dates))) if due_dates else 0
        remaining = amount
        interest_applied = Decimal('0.00')
        interest_rows = []
        for index in range(eligible_count):
            unpaid = max(Decimal('0.00'), interest_values[index] - interest_paid[index])
            take = min(unpaid, remaining)
            if take > 0:
                interest_paid[index] += take
                remaining -= take
                interest_applied += take
                interest_rows.append({'week': index + 1, 'amount': str(take.quantize(CENT))})
            if remaining <= 0:
                break
        principal_applied = min(principal_remaining, remaining)
        principal_remaining = (principal_remaining - principal_applied).quantize(CENT)
        remaining = (remaining - principal_applied).quantize(CENT)
        if principal_remaining <= 0 and paid_off_date is None:
            paid_off_date = received_on
        splits[payment_id] = {
            'received_date': received_on.isoformat(),
            'amount': str(amount),
            'interest_paid': str(interest_applied.quantize(CENT)),
            'principal_reduction': str(principal_applied.quantize(CENT)),
            'principal_remaining_after': str(principal_remaining),
            'unapplied_credit': str(remaining),
            'interest_periods': interest_rows,
        }

    as_of = as_of or date.today()
    accrual_end = min(as_of, paid_off_date) if paid_off_date and paid_off_date < as_of else as_of
    current_period_count = sum(1 for due in due_dates if due <= accrual_end)
    if principal_remaining > 0 and due_dates:
        current_period_count = max(1, min(current_period_count, len(due_dates)))
    interest_due_total = sum(interest_values[:current_period_count], Decimal('0.00'))
    interest_paid_total = sum(interest_paid[:current_period_count], Decimal('0.00'))
    unpaid_interest = max(Decimal('0.00'), (interest_due_total - interest_paid_total).quantize(CENT))
    if current_period_count > 0 and principal_components:
        component_index = min(current_period_count - 1, len(principal_components) - 1)
        period_principal = principal_components[component_index]
    elif principal_components:
        period_principal = principal_components[0]
    else:
        period_principal = (Decimal(principal) / Decimal(max(len(due_dates), 1))).quantize(CENT)
    weekly_due = (unpaid_interest + min(principal_remaining, period_principal)).quantize(CENT)
    outstanding = (principal_remaining + unpaid_interest).quantize(CENT)
    return {
        'principal_paid': (Decimal(principal).quantize(CENT) - principal_remaining).quantize(CENT),
        'principal_remaining': principal_remaining,
        'interest_paid': sum(interest_paid, Decimal('0.00')).quantize(CENT),
        'interest_due': unpaid_interest,
        'current_outstanding': outstanding,
        'weekly_installment_amount': weekly_due,
        'current_period_count': current_period_count,
        'paid_off_date': paid_off_date,
        'payment_splits': splits,
    }
