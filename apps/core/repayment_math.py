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
