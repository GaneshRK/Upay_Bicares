from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.core.exceptions import ValidationError
from .models import Loan,Installment,PaymentAllocation,AuditLog,Notification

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
 if application.proposed_installment_amount is None or application.proposed_first_due_date is None:
  raise ValidationError('Installment amount and first due date must be set by an authorized reviewer before approval.')
 emi=money(application.proposed_installment_amount)
 total=money(emi*periods)
 if emi <= 0 or total < principal:
  raise ValidationError('The installment amount multiplied by the duration must cover the approved purchase amount.')
 interest=money(total-principal)
 annual_rate=application.proposed_interest_rate if application.proposed_interest_rate is not None else Decimal('0')
 interest_method='FLAT'
 loan=Loan.objects.create(customer=application.customer,application=application,principal=principal,annual_rate=annual_rate,interest_method=interest_method,total_interest=interest,total_payable=total,duration=periods,frequency=frequency,assigned_collector=collector or application.assigned_collector)
 remaining=total; start=loan.start_date
 for n in range(1,periods+1):
  amount=remaining if n==periods else emi; remaining-=amount
  due=application.proposed_first_due_date+timedelta(days=7*(n-1) if frequency=='WEEKLY' else 30*(n-1))
  Installment.objects.create(loan=loan,number=n,due_date=due,scheduled_amount=amount)
 application.activated_at=timezone.now(); application.save(update_fields=['activated_at'])
 AuditLog.objects.create(actor=admin,action='LOAN_ACTIVATED',entity='Loan',entity_id=loan.pk,details={'application':application.pk,'total':str(total),'annual_rate':str(annual_rate)})
 return loan

@transaction.atomic
def allocate_payment(payment):
    """Allocate a verified payment oldest-due-first, exactly once.

    Lock the payment, loan, and installment rows before writing the ledger.
    Any amount that cannot be allocated rolls the entire transaction back.
    """
    if not getattr(payment, "pk", None):
        raise ValidationError("Save the payment before allocating it.")

    locked_payment = type(payment).objects.select_for_update().select_related("loan").get(pk=payment.pk)
    if locked_payment.status != "VERIFIED":
        raise ValidationError("Only verified payments can be allocated.")
    if not locked_payment.amount.is_finite() or locked_payment.amount <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    if locked_payment.allocations.filter(installment__is_current=True).exists():
        raise ValidationError("This payment has already been allocated.")

    loan = Loan.objects.select_for_update().get(pk=locked_payment.loan_id)
    remaining = money(locked_payment.amount)
    allocation_rows = []
    installments = list(
        Installment.objects.select_for_update()
        .filter(loan_id=loan.pk, is_current=True)
        .order_by("due_date", "number")
    )

    for installment in installments:
        already_paid = installment.allocations.filter(
            payment__status="VERIFIED", installment__is_current=True
        ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
        due = money(installment.scheduled_amount - already_paid)
        if due < 0:
            raise ValidationError(
                f"Installment #{installment.number} is already over-allocated. "
                "Reconcile the allocation ledger before continuing."
            )
        if due <= 0:
            continue
        take = min(due, remaining)
        if take > 0:
            allocation_rows.append(
                PaymentAllocation(payment=locked_payment, installment=installment, amount=take)
            )
            remaining = money(remaining - take)
        if remaining <= 0:
            break

    if remaining > 0:
        raise ValidationError(
            f"Payment allocation is incomplete by ₹{remaining:.2f}. "
            "The payment verification transaction has been rolled back."
        )
    if not allocation_rows:
        raise ValidationError("No outstanding installment balance is available for allocation.")

    for allocation in allocation_rows:
        allocation.save()

    AuditLog.objects.create(
        actor=locked_payment.verified_by,
        action="PAYMENT_ALLOCATED",
        entity="Payment",
        entity_id=str(locked_payment.pk),
        details={
            "loan_id": loan.pk,
            "customer_id": locked_payment.customer_id,
            "payment_amount": str(locked_payment.amount),
            "allocations": [
                {
                    "installment_id": row.installment_id,
                    "installment_number": row.installment.number,
                    "amount": str(row.amount),
                }
                for row in allocation_rows
            ],
            "allocated_total": str(money(locked_payment.amount)),
        },
    )
    return allocation_rows


def overdue_installments(loan_queryset=None, today=None):
    """Return unpaid installments whose contractual due date has passed."""
    today = today or timezone.localdate()
    queryset = Installment.objects.select_related('loan', 'loan__customer', 'loan__assigned_collector')
    if loan_queryset is not None:
        queryset = queryset.filter(loan__in=loan_queryset)
    result = []
    for installment in queryset.filter(is_current=True, due_date__lt=today).order_by('due_date', 'loan_id', 'number'):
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

@transaction.atomic
def sync_loan_repayment_status(loan):
    """Keep the persisted loan status aligned with its verified payment ledger.

    Pending/rejected payments do not reduce the balance. A loan is marked
    COMPLETED only when verified payments settle the full contract amount.
    """
    locked = Loan.objects.select_for_update().get(pk=loan.pk)
    if locked.status in ('SUSPENDED', 'CLOSED'):
        return locked.status
    new_status = 'COMPLETED' if locked.balance <= 0 else 'ACTIVE'
    if locked.status != new_status:
        Loan.objects.filter(pk=locked.pk).update(status=new_status)
        locked.status = new_status
    return locked.status

