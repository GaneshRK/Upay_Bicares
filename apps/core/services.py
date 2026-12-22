from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.core.exceptions import ValidationError
from .models import Loan,Installment,PaymentAllocation,AuditLog,Notification,User

def money(v): return Decimal(v).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)


def next_payment_amount(loan):
    """Return the amount the customer should see for the next payment.

    A short payment against the current installment carries its unpaid part
    into the next scheduled installment. An overpayment that spills from one
    installment into the next is already credited there, so only that
    installment's remaining balance is shown. Original scheduled amounts are
    never rewritten; the immutable allocation ledger determines the balance.
    """
    installments = list(loan.installments.filter(is_current=True).order_by('due_date', 'number'))
    first_open_index = None
    for index, installment in enumerate(installments):
        if installment.outstanding > 0:
            first_open_index = index
            break

    if first_open_index is None:
        return Decimal('0.00')

    current = installments[first_open_index]
    amount = current.outstanding
    if current.paid <= 0 or first_open_index + 1 >= len(installments):
        return money(amount)

    # If a verified payment cleared an earlier installment and spilled into
    # this one, the spill is an advance credit, not an unpaid shortfall.
    current_payment_ids = current.allocations.filter(
        payment__status='VERIFIED'
    ).values_list('payment_id', flat=True)
    spilled_from_previous = PaymentAllocation.objects.filter(
        payment_id__in=current_payment_ids,
        installment__loan=loan,
        installment__is_current=True,
        installment__number__lt=current.number,
        payment__status='VERIFIED',
    ).exists()

    if not spilled_from_previous:
        following = installments[first_open_index + 1]
        amount += following.outstanding

    return money(amount)
@transaction.atomic
def activate_loan(application, admin, collector=None):
 # Idempotency guard: an application can produce only one loan account.
 existing = Loan.objects.select_for_update().filter(application=application).first()
 if existing:
  return existing
 if application.status not in ('APPROVED', 'ACTIVE'):
  raise ValidationError('Only an approved application can be sanctioned.')
 principal = money(application.proposed_amount or application.requested_amount)
 periods = application.proposed_duration or application.duration
 frequency = application.proposed_frequency or application.frequency
 weekly_interest = money(application.proposed_interest_rate or Decimal('0.00'))
 if application.proposed_installment_amount is None or application.proposed_first_due_date is None:
  raise ValidationError('Weekly interest, duration and loan start date must be set by an authorized reviewer before approval.')
 if periods < 1:
  raise ValidationError('Loan duration must be at least one installment.')
 interest = money(weekly_interest * periods)
 total = money(principal + interest)
 emi = money(total / periods)
 annual_rate = Decimal('0.00')  # V12.9 contract stores a fixed per-week interest amount, not an annual rate.
 interest_method = 'FLAT'
 loan = Loan.objects.create(
  customer=application.customer, application=application, principal=principal,
  annual_rate=annual_rate, interest_method=interest_method,
  total_interest=interest, total_payable=total, duration=periods,
  frequency=frequency, start_date=application.proposed_first_due_date,
  assigned_collector=collector or application.assigned_collector
 )
 # Distribute paise exactly; each schedule row carries its own interest/principal
 # components for display and subsequent reconciliation.
 total_paise = int(total * 100)
 base, remainder = divmod(total_paise, int(periods))
 interest_paise = int(weekly_interest * 100)
 cursor = application.proposed_first_due_date
 for index in range(int(periods)):
  installment_paise = base + (1 if index < remainder else 0)
  amount = (Decimal(installment_paise) / 100).quantize(Decimal('0.01'))
  interest_component = min(amount, (Decimal(interest_paise) / 100).quantize(Decimal('0.01')))
  principal_component = money(amount - interest_component)
  Installment.objects.create(
   loan=loan, number=index + 1, due_date=cursor,
   scheduled_amount=amount, principal_component=principal_component,
   interest_component=interest_component
  )
  cursor += timedelta(days=7 if frequency == 'WEEKLY' else 30)
 application.activated_at = timezone.now()
 application.save(update_fields=['activated_at'])
 AuditLog.objects.create(
  actor=admin, action='LOAN_ACTIVATED', entity='Loan', entity_id=loan.pk,
  details={'application': application.pk, 'principal': str(principal),
           'weekly_interest_amount': str(weekly_interest), 'duration': periods,
           'total_interest': str(interest), 'total_payable': str(total)}
 )
 return loan

@transaction.atomic
def allocate_payment(payment):
    """Record an interest-first financial ledger and preserve legacy schedule rows.

    Payment and principal/interest split are sourced from immutable verified
    Payment rows plus bank-received date. Legacy PaymentAllocation rows are
    retained when they fit the old installment schedule, but are not the source
    of truth for principal outstanding.
    """
    if not getattr(payment, 'pk', None):
        raise ValidationError('Save the payment before allocating it.')
    locked_payment = type(payment).objects.select_for_update().select_related('loan').get(pk=payment.pk)
    if locked_payment.status != 'VERIFIED':
        raise ValidationError('Only verified payments can be allocated.')
    if not locked_payment.amount.is_finite() or locked_payment.amount <= 0:
        raise ValidationError('Payment amount must be greater than zero.')
    if locked_payment.allocations.filter(installment__is_current=True).exists():
        # Idempotent retry: the financial snapshot can still be refreshed.
        from .financial_ledger import record_loan_ledger_snapshot
        record_loan_ledger_snapshot(locked_payment.loan, actor=locked_payment.verified_by)
        return list(locked_payment.allocations.all())

    loan = Loan.objects.select_for_update().get(pk=locked_payment.loan_id)
    remaining = money(locked_payment.amount)
    allocation_rows = []
    installments = list(
        Installment.objects.select_for_update()
        .filter(loan_id=loan.pk, is_current=True)
        .order_by('due_date', 'number')
    )
    for installment in installments:
        already_paid = installment.allocations.filter(
            payment__status='VERIFIED', installment__is_current=True
        ).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
        due = money(installment.scheduled_amount - already_paid)
        if due <= 0:
            continue
        take = min(due, remaining)
        if take > 0:
            allocation_rows.append(PaymentAllocation(payment=locked_payment, installment=installment, amount=take))
            remaining = money(remaining - take)
        if remaining <= 0:
            break
    # Legacy schedule capacity can be lower than the dynamic payoff balance
    # (particularly after old partial/advance allocations). Never reject a real
    # verified bank payment just because that legacy schedule cannot represent it.
    if remaining > 0:
        allocation_rows = []
    else:
        for allocation in allocation_rows:
            allocation.save()

    AuditLog.objects.create(
        actor=locked_payment.verified_by, action='PAYMENT_ALLOCATED',
        entity='Payment', entity_id=str(locked_payment.pk),
        details={
            'loan_id': loan.pk, 'customer_id': locked_payment.customer_id,
            'payment_amount': str(locked_payment.amount),
            'legacy_schedule_allocations': [
                {'installment_id': row.installment_id, 'installment_number': row.installment.number, 'amount': str(row.amount)}
                for row in allocation_rows
            ],
            'legacy_schedule_allocated_total': str(money(locked_payment.amount - remaining)) if allocation_rows else '0.00',
            'financial_source_of_truth': 'interest-first then principal ledger',
        },
    )
    from .financial_ledger import record_loan_ledger_snapshot
    record_loan_ledger_snapshot(loan, actor=locked_payment.verified_by)
    return allocation_rows


def overdue_installments(loan_queryset=None, today=None):
    """List loans at contractual maturity with principal still unpaid."""
    today = today or timezone.localdate()
    from .financial_ledger import build_loan_ledger
    loans = Loan.objects.select_related('customer', 'assigned_collector').filter(status__in=['ACTIVE', 'COMPLETED'])
    if loan_queryset is not None:
        loans = loans.filter(pk__in=loan_queryset.values('pk'))
    result = []
    for loan in loans:
        final_installment = loan.installments.filter(is_current=True).order_by('-due_date', '-number').first()
        if not final_installment or final_installment.due_date > today:
            continue
        ledger = build_loan_ledger(loan, as_of=today)
        if ledger['principal_remaining'] > 0:
            result.append((final_installment, ledger['principal_remaining']))
    return result


def send_overdue_reminder(installment, actor=None):
    """Create one maturity-overdue reminder for a final-week loan with principal remaining."""
    from .models import AuditLog, Notification
    loan = installment.loan
    if loan.status not in ('ACTIVE', 'COMPLETED') or installment.due_date > timezone.localdate():
        return False
    rows = list(loan.installments.filter(is_current=True).order_by('due_date', 'number'))
    if not rows or rows[-1].pk != installment.pk:
        return False
    from .financial_ledger import build_loan_ledger
    ledger = build_loan_ledger(loan, as_of=timezone.localdate())
    principal_remaining = ledger['principal_remaining']
    if principal_remaining <= 0:
        return False
    action = 'LOAN_MATURITY_OVERDUE_REMINDER_SENT'
    if AuditLog.objects.filter(
        action__in=[action, 'LOAN_BECAME_OVERDUE'], entity='Loan', entity_id=str(loan.pk)
    ).exists():
        return False
    overdue_message = (
        f'Loan {loan.display_loan_id} has reached its final scheduled week. '
        f'Remaining principal: ₹{principal_remaining:.2f}.'
    )
    Notification.objects.create(
        user=loan.customer, title='Loan repayment overdue',
        message=overdue_message + ' Please contact your assigned Collector or UPAY BICARES.'
    )
    recipients = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
    if loan.assigned_collector_id:
        recipients.add(loan.assigned_collector_id)
    for recipient_id in recipients:
        Notification.objects.create(
            user_id=recipient_id, title='Assigned loan is overdue',
            message=overdue_message + f' Customer ID: {loan.customer.display_id}.'
        )
    AuditLog.objects.create(
        actor=actor, action=action, entity='Loan', entity_id=str(loan.pk),
        details={'loan_number': loan.display_loan_id, 'remaining_principal': str(principal_remaining),
                 'maturity_date': installment.due_date.isoformat(), 'channel': 'IN_APP'}
    )
    return True


@transaction.atomic
def sync_loan_repayment_status(loan):
    """Keep the persisted loan status aligned with its verified payment ledger.

    Pending/rejected payments do not reduce the balance. A loan is marked
    COMPLETED only when verified payments clear remaining principal and accrued interest.
    """
    locked = Loan.objects.select_for_update().get(pk=loan.pk)
    if locked.status in ('SUSPENDED', 'CLOSED'):
        return locked.status
    new_status = 'COMPLETED' if locked.balance <= 0 else 'ACTIVE'
    if locked.status != new_status:
        Loan.objects.filter(pk=locked.pk).update(status=new_status)
        locked.status = new_status
    return locked.status



def weekly_collection_status(loan, installment):
    """Return actual received-week totals without moving payments between weeks."""
    from .financial_ledger import payment_received_date
    from .models import Payment

    step_days = 7 if loan.frequency == 'WEEKLY' else 30
    paid = Decimal('0.00')
    for payment in Payment.objects.filter(loan=loan, status='VERIFIED').order_by('created_at', 'pk'):
        received = payment_received_date(payment)
        received_week = max(1, ((received - loan.start_date).days // step_days) + 1)
        installment_week = max(1, ((installment.due_date - loan.start_date).days // step_days) + 1)
        if received_week == installment_week:
            paid += money(payment.amount)
    due = money(installment.scheduled_amount)
    balance = max(Decimal('0.00'), money(due - paid))
    if balance <= 0:
        status = 'Paid'
    elif paid > 0:
        status = 'Partial Paid'
    else:
        status = 'Unpaid'
    return {'due': due, 'paid': money(paid), 'balance': balance, 'status': status}


def update_weekly_collection_notifications(loan, received_date=None):
    """Create or refresh Admin/Collector status notifications after verification."""
    from .models import Notification, User
    from .financial_ledger import payment_received_date
    if received_date is None:
        latest = loan.payments.filter(status='VERIFIED').order_by('-verified_at', '-pk').first()
        if not latest:
            return 0
        received_date = payment_received_date(latest)
    step_days = 7 if loan.frequency == 'WEEKLY' else 30
    week_number = max(1, ((received_date - loan.start_date).days // step_days) + 1)
    installment = next((
        row for row in loan.installments.all().order_by('-is_current', '-schedule_version', 'due_date')
        if max(1, ((row.due_date - loan.start_date).days // step_days) + 1) == week_number
    ), None)
    if not installment:
        return 0
    snapshot = weekly_collection_status(loan, installment)
    title = f"Week {week_number} · {loan.display_loan_id} · {snapshot['status']}"
    customer_name = loan.customer.get_full_name() or loan.customer.username
    message = (
        f"Payment status updated after verification.\nCustomer: {customer_name} ({loan.customer.display_id})\n"
        f"Loan: {loan.display_loan_id}\nWeek: {week_number}\n"
        f"Due: ₹{snapshot['due']:.2f} | Paid: ₹{snapshot['paid']:.2f} | "
        f"Balance: ₹{snapshot['balance']:.2f}."
    )
    recipients = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
    if loan.assigned_collector_id:
        recipients.add(loan.assigned_collector_id)
    updated = 0
    marker = f"Week {week_number} · {loan.display_loan_id} ·"
    for recipient_id in recipients:
        existing = Notification.objects.filter(user_id=recipient_id, title__contains=marker)
        if existing.exists():
            updated += existing.update(title=title, message=message)
        else:
            Notification.objects.create(user_id=recipient_id, title=title, message=message)
            updated += 1
    return updated


def send_weekly_collection_notifications(phase, today=None, actor=None):
    """Send due-day collection notifications at midnight, 5 PM and 10 PM.

    Invoke this command from the server scheduler at each exact local time.
    Each phase is idempotent for a loan and due date.
    """
    from .models import AuditLog, Loan, Notification, User

    if phase not in ('midnight', '17', '22'):
        raise ValidationError('phase must be midnight, 17 or 22.')
    today = today or timezone.localdate()
    due_rows = Installment.objects.select_related(
        'loan__customer', 'loan__assigned_collector'
    ).filter(
        is_current=True, due_date=today,
        loan__status__in=('ACTIVE', 'COMPLETED')
    ).order_by('loan_id', 'number')
    sent = 0
    checked = 0
    for installment in due_rows:
        loan = installment.loan
        snapshot = weekly_collection_status(loan, installment)
        checked += 1
        # 5 PM and 10 PM are reminders only for unpaid or partial accounts.
        if phase != 'midnight' and snapshot['status'] == 'Paid':
            continue
        audit_key = f'{loan.pk}:{today.isoformat()}:{phase}'
        action = f'WEEKLY_COLLECTION_NOTIFICATION_{phase.upper()}'
        if AuditLog.objects.filter(action=action, entity='WeeklyCollection', entity_id=audit_key).exists():
            continue
        recipients = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
        if loan.assigned_collector_id:
            recipients.add(loan.assigned_collector_id)
        customer_name = loan.customer.get_full_name() or loan.customer.username
        step_days = 7 if loan.frequency == 'WEEKLY' else 30
        week_number = max(1, ((installment.due_date - loan.start_date).days // step_days) + 1)
        title = f"Week {week_number} · {loan.display_loan_id} · {snapshot['status']}"
        phase_label = {'midnight': 'Due-day opening', '17': '5 PM collection reminder', '22': '10 PM final reminder'}[phase]
        message = (
            f"{phase_label}\nCustomer: {customer_name} ({loan.customer.display_id})\n"
            f"Loan: {loan.display_loan_id}\nDue date: {today.isoformat()}\n"
            f"Week: {week_number}\nDue: ₹{snapshot['due']:.2f}\n"
            f"Paid: ₹{snapshot['paid']:.2f}\nBalance: ₹{snapshot['balance']:.2f}\n"
            f"Status: {snapshot['status']}."
        )
        for recipient_id in recipients:
            Notification.objects.create(user_id=recipient_id, title=title, message=message)
            sent += 1
        AuditLog.objects.create(
            actor=actor, action=action, entity='WeeklyCollection', entity_id=audit_key,
            details={
                'loan_id': loan.pk, 'loan_number': loan.display_loan_id,
                'customer_id': loan.customer_id, 'week': week_number,
                'due_date': today.isoformat(), 'phase': phase,
                'status': snapshot['status'], 'due': str(snapshot['due']),
                'paid': str(snapshot['paid']), 'balance': str(snapshot['balance']),
                'recipient_ids': sorted(recipients),
            },
        )
    return {'checked': checked, 'sent': sent}
