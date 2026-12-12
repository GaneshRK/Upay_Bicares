"""Interest-first financial ledger built from immutable verified payment rows."""
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
from .repayment_math import interest_first_payment_ledger

CENT = Decimal('0.01')
ZERO = Decimal('0.00')


def money(value):
    return Decimal(value or ZERO).quantize(CENT, rounding=ROUND_HALF_UP)


def payment_received_date(payment):
    """Return staff-confirmed bank date; fall back for legacy transactions."""
    for prefix in ('BANK_RECEIVED_DATE:', 'CUSTOMER_PAYMENT_SUBMITTED_AT:'):
        for line in (payment.notes or '').splitlines():
            if line.startswith(prefix):
                try:
                    value = line.split(':', 1)[1].strip()
                    return datetime.fromisoformat(value).date() if 'T' in value else date.fromisoformat(value)
                except ValueError:
                    pass
    if payment.verified_at:
        return timezone.localtime(payment.verified_at).date()
    return timezone.localtime(payment.created_at).date()


def build_loan_ledger(loan, as_of=None):
    """Calculate accrued unpaid interest, principal balance and each payment split."""
    from .models import Payment

    as_of = as_of or timezone.localdate()
    rows = list(loan.installments.filter(is_current=True).order_by('due_date', 'number'))
    if rows:
        due_dates = [row.due_date for row in rows]
        interest_values = [money(row.interest_component) for row in rows]
        principal_components = [money(row.principal_component) for row in rows]
        if not any(interest_values) and loan.duration:
            each = money(loan.total_interest / Decimal(loan.duration))
            interest_values = [each for _ in rows]
    else:
        step_days = 7 if loan.frequency == 'WEEKLY' else 30
        due_dates = [loan.start_date + timedelta(days=step_days * index) for index in range(loan.duration)]
        each_interest = money(loan.total_interest / Decimal(loan.duration)) if loan.duration else ZERO
        each_principal = money(loan.principal / Decimal(max(loan.duration, 1)))
        interest_values = [each_interest for _ in due_dates]
        principal_components = [each_principal for _ in due_dates]

    if principal_components and not any(principal_components) and loan.duration:
        each_principal = money(loan.principal / Decimal(loan.duration))
        principal_components = [each_principal for _ in due_dates]

    verified_payments = list(
        Payment.objects.filter(loan=loan, status='VERIFIED')
        .select_related('recorded_by', 'verified_by')
        .order_by('verified_at', 'created_at', 'pk')
    )
    # Freeze already-audited splits. This prevents a later approved schedule
    # revision from silently rewriting how earlier payments were applied.
    from .models import AuditLog
    latest_snapshot = AuditLog.objects.filter(
        entity='Loan', entity_id=str(loan.pk), action='LOAN_FINANCIAL_LEDGER_SNAPSHOT'
    ).order_by('-created_at', '-pk').first()
    frozen_splits = {}
    if latest_snapshot and isinstance(latest_snapshot.details, dict):
        raw_splits = latest_snapshot.details.get('payments', {})
        if isinstance(raw_splits, dict):
            for key, value in raw_splits.items():
                try:
                    payment_id = int(key)
                    if value and date.fromisoformat(value.get('received_date', '1900-01-01')) <= as_of:
                        frozen_splits[payment_id] = value
                except (TypeError, ValueError):
                    continue

    historical_principal_paid = sum(
        (money(split.get('principal_reduction', '0.00')) for split in frozen_splits.values()), ZERO
    )
    starting_principal_remaining = max(ZERO, money(loan.principal - historical_principal_paid))
    historical_interest_paid = sum(
        (money(split.get('interest_paid', '0.00')) for split in frozen_splits.values()), ZERO
    )
    starting_interest_paid = []
    interest_credit = historical_interest_paid
    for component in interest_values:
        applied = min(money(component), interest_credit)
        starting_interest_paid.append(applied)
        interest_credit = money(interest_credit - applied)

    starting_paid_off_date = None
    if starting_principal_remaining <= 0 and historical_principal_paid > 0:
        running_principal = ZERO
        for split in sorted(frozen_splits.values(), key=lambda row: (row.get('received_date', ''), row.get('payment_id', ''))):
            running_principal = money(running_principal + money(split.get('principal_reduction', '0.00')))
            if running_principal >= money(loan.principal):
                try:
                    starting_paid_off_date = date.fromisoformat(split.get('received_date', ''))
                except ValueError:
                    starting_paid_off_date = as_of
                break

    new_payments = [
        p for p in verified_payments
        if p.pk not in frozen_splits and payment_received_date(p) <= as_of
    ]
    pure_payments = [(p.pk, money(p.amount), payment_received_date(p)) for p in new_payments]
    result = interest_first_payment_ledger(
        pure_payments, due_dates, interest_values, loan.principal,
        principal_components=principal_components, as_of=as_of,
        starting_principal_remaining=starting_principal_remaining,
        starting_interest_paid=starting_interest_paid,
        starting_paid_off_date=starting_paid_off_date,
        frozen_splits=frozen_splits,
    )
    result.update({
        'principal_original': money(loan.principal),
        'verified_paid_total': sum((money(p.amount) for p in verified_payments), ZERO),
        'payments': verified_payments,
        'weekly_interest_amount': result['interest_due'],
    })
    for payment in verified_payments:
        if payment.pk in result['payment_splits']:
            result['payment_splits'][payment.pk]['payment_id'] = payment.payment_id
            result['payment_splits'][payment.pk]['status'] = payment.status
    return result


def record_loan_ledger_snapshot(loan, actor=None):
    """Append a complete immutable ledger snapshot after a verified payment."""
    from .models import AuditLog
    ledger = build_loan_ledger(loan)
    AuditLog.objects.create(
        actor=actor, action='LOAN_FINANCIAL_LEDGER_SNAPSHOT',
        entity='Loan', entity_id=str(loan.pk),
        details={
            'loan_number': loan.display_loan_id,
            'principal_original': str(ledger['principal_original']),
            'principal_paid': str(ledger['principal_paid']),
            'principal_remaining': str(ledger['principal_remaining']),
            'interest_paid': str(ledger['interest_paid']),
            'interest_due': str(ledger['interest_due']),
            'outstanding': str(ledger['current_outstanding']),
            'payments': ledger['payment_splits'],
            'calculation': 'INTEREST_FIRST_THEN_PRINCIPAL_BY_BANK_RECEIVED_DATE',
        },
    )
    return ledger
