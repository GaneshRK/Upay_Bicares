from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from .models import Loan,Installment,PaymentAllocation,ActiveCollectorAssignment,AuditLog,Notification

def money(v): return Decimal(v).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)


def next_payment_amount(loan):
    """Return the amount the customer should see for the next payment.

    A short payment against the current installment carries its unpaid part
    into the next scheduled installment. An overpayment that spills from one
    installment into the next is already credited there, so only that
    installment's remaining balance is shown. Original scheduled amounts are
    never rewritten; the immutable allocation ledger determines the balance.
    """
    installments = list(loan.installments.order_by('due_date', 'number'))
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
        installment__number__lt=current.number,
        payment__status='VERIFIED',
    ).exists()

    if not spilled_from_previous:
        following = installments[first_open_index + 1]
        amount += following.outstanding

    return money(amount)
@transaction.atomic
def activate_loan(application,admin,collector=None):
 # Idempotency guard: an application can produce only one loan account.
 existing = Loan.objects.select_for_update().filter(application=application).first()
 if existing:
  return existing
 if application.status not in ('APPROVED', 'ACTIVE'):
  raise ValidationError('Only an approved application can be sanctioned.')
 p=application.product
 principal=money(application.proposed_amount or application.requested_amount)
 periods=application.proposed_duration or application.duration
 frequency=application.proposed_frequency or application.frequency
 annual_rate=application.proposed_interest_rate if application.proposed_interest_rate is not None else (p.annual_rate if p else Decimal('12'))
 periods_per_year=Decimal(52) if frequency=='WEEKLY' else Decimal(12)
 if p and p.interest_method=='REDUCING':
  periodic_rate=(annual_rate/Decimal(100))/periods_per_year
  emi=money(principal*periodic_rate/(1-(1+periodic_rate)**(-periods))) if periodic_rate else money(principal/periods)
  total=money(emi*periods); interest=total-principal
  interest_method=p.interest_method
 else:
  years=Decimal(periods)/periods_per_year
  interest=money(principal*annual_rate/100*years); total=principal+interest
  emi=money(total/periods)
  interest_method=p.interest_method if p else 'FLAT'
 loan=Loan.objects.create(customer=application.customer,application=application,principal=principal,annual_rate=annual_rate,interest_method=interest_method,total_interest=interest,total_payable=total,duration=periods,frequency=frequency,assigned_collector=collector or application.assigned_collector)
 remaining=total; start=loan.start_date
 for n in range(1,periods+1):
  amount=remaining if n==periods else emi; remaining-=amount
  due=start+timedelta(days=7*n if frequency=='WEEKLY' else 30*n)
  Installment.objects.create(loan=loan,number=n,due_date=due,scheduled_amount=amount)
 application.activated_at=timezone.now(); application.save(update_fields=['activated_at'])
 AuditLog.objects.create(actor=admin,action='LOAN_ACTIVATED',entity='Loan',entity_id=loan.pk,details={'application':application.pk,'total':str(total),'annual_rate':str(annual_rate)})
 return loan

@transaction.atomic
def allocate_payment(payment):
    """Allocate a verified payment oldest-installment-first or roll back completely."""
    if payment.status != 'VERIFIED':
        raise ValidationError('Only verified payments can be allocated.')
    if payment.allocations.exists():
        raise ValidationError('This payment has already been allocated.')
    remaining = payment.amount
    installments = payment.loan.installments.select_for_update().order_by('due_date', 'number')
    for installment in installments:
        due = installment.outstanding
        if due <= 0:
            continue
        take = min(due, remaining)
        if take > 0:
            PaymentAllocation.objects.create(payment=payment, installment=installment, amount=take)
            remaining -= take
        if remaining <= 0:
            break
    if remaining > 0:
        raise ValidationError(
            f'Payment allocation is incomplete by ₹{remaining:.2f}. '
            'The payment verification transaction has been rolled back.'
        )

def active_receiver():
 return ActiveCollectorAssignment.objects.filter(ended_at__isnull=True).select_related('collector').first()


def overdue_installments(loan_queryset=None, today=None):
    """Return unpaid installments whose contractual due date has passed."""
    today = today or timezone.localdate()
    queryset = Installment.objects.select_related('loan', 'loan__customer', 'loan__assigned_collector')
    if loan_queryset is not None:
        queryset = queryset.filter(loan__in=loan_queryset)
    result = []
    for installment in queryset.filter(due_date__lt=today).order_by('due_date', 'loan_id', 'number'):
        outstanding = installment.outstanding
        if outstanding > 0 and installment.loan.status == 'ACTIVE':
            result.append((installment, outstanding))
    return result


def send_overdue_reminder(installment, actor=None):
    """Create one in-app reminder per installment; never change the ledger."""
    from .models import AuditLog, Notification
    if installment.due_date >= timezone.localdate() or installment.outstanding <= 0:
        return False
    if installment.loan.status != 'ACTIVE':
        return False
    action = 'EMI_OVERDUE_REMINDER_SENT'
    if AuditLog.objects.filter(action=action, entity='Installment', entity_id=str(installment.pk)).exists():
        return False
    amount = installment.outstanding
    Notification.objects.create(
        user=installment.loan.customer,
        title='EMI payment overdue',
        message=(f'Installment #{installment.number} for loan LN{installment.loan_id:06d} '
                 f'was due on {installment.due_date:%d %b %Y}. Outstanding for this installment: ₹{amount:.2f}. '
                 'Please make a payment or contact your Collector.')
    )
    AuditLog.objects.create(
        actor=actor, action=action, entity='Installment', entity_id=str(installment.pk),
        details={'loan_id': installment.loan_id, 'customer_id': installment.loan.customer_id,
                 'installment_number': installment.number, 'due_date': installment.due_date.isoformat(),
                 'outstanding': str(amount), 'channel': 'IN_APP'}
    )
    return True
