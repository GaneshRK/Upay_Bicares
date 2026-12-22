from decimal import Decimal
from datetime import timedelta
from io import BytesIO
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate,login,logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import ValidationError
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetCompleteView, PasswordResetDoneView
from django.db import transaction, IntegrityError, connection
from django.db.models import Sum, Count, Q, Prefetch
from django.db.models.functions import TruncDate
from django.http import JsonResponse,HttpResponse,HttpResponseForbidden,FileResponse,Http404,HttpResponseNotAllowed
from django.utils import timezone
from django.utils.text import get_valid_filename
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlencode, quote
import re
import mimetypes
import logging
from .models import *
from .forms import *
from .services import activate_loan,allocate_payment,next_payment_amount,overdue_installments,send_overdue_reminder,sync_loan_repayment_status
from .repayment_math import build_installment_amounts, fifo_payment_allocations

logger = logging.getLogger(__name__)


def _customer_loan_payment_summary(loan):
    """Return the current customer-facing interest-first repayment ledger."""
    from .financial_ledger import build_loan_ledger
    ledger = build_loan_ledger(loan, as_of=timezone.localdate())
    history = []
    from .financial_ledger import payment_received_date
    all_payments = list(loan.payments.all().order_by('-created_at', '-pk')[:8])
    for payment in all_payments:
        split = ledger['payment_splits'].get(payment.pk, {})
        history.append({
            'payment_id': payment.payment_id,
            'date': payment_received_date(payment),
            'amount': payment.amount,
            'interest_paid': Decimal(split.get('interest_paid', '0.00')) if split else None,
            'principal_reduction': Decimal(split.get('principal_reduction', '0.00')) if split else None,
            'principal_remaining': Decimal(split.get('principal_remaining_after', '0.00')) if split else None,
            'method': payment.get_method_display(),
            'status': payment.get_status_display(),
        })
    history.sort(key=lambda row: row['date'], reverse=True)
    return {
        'weekly_interest_amount': ledger['interest_due'],
        'principal_remaining': ledger['principal_remaining'],
        'principal_paid': ledger['principal_paid'],
        'current_outstanding': ledger['current_outstanding'],
        'weekly_installment_amount': ledger['weekly_installment_amount'],
        'payment_history': history,
    }


def _payment_checkout_enabled():
    config_data = SystemConfiguration.get_solo().data or {}
    merchant_upi_id = (config_data.get('merchant_upi_id') or '').strip()
    return bool(config_data.get('allow_upi_payments', True) and re.fullmatch(r'[A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64}', merchant_upi_id))


class UPAYPasswordResetConfirmView(PasswordResetConfirmView):
    """Clear the temporary-password requirement after a successful reset."""
    def form_valid(self, form):
        response = super().form_valid(form)
        self.user.must_change_password = False
        self.user.save(update_fields=['must_change_password'])
        AuditLog.objects.create(actor=self.user, action='PASSWORD_RESET_COMPLETED', entity='User', entity_id=self.user.pk)
        return response

def home(request):
 if request.user.is_authenticated:
  return redirect('dashboard')
 products=LoanProduct.objects.filter(active=True)
 return render(request,'public/home.html',{'products':products})
def signup(request):
 if request.user.is_authenticated:
  return redirect('dashboard')
 if request.method == 'POST':
  f = SignupForm(request.POST)
  if f.is_valid():
   u = f.save()
   login(request, u)
   AuditLog.objects.create(actor=u, action='CUSTOMER_REGISTERED', entity='User', entity_id=u.pk)
   messages.success(request, 'Your account is ready.')
   return redirect('dashboard')
 else:
  f = SignupForm()
 return render(request, 'auth/form.html', {'form': f, 'heading': 'Create your customer account'})

def _audit_request_context(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
    ip_address = forwarded or request.META.get('REMOTE_ADDR', '')
    return {'ip_address': ip_address[:64], 'user_agent': request.META.get('HTTP_USER_AGENT', '')[:500]}

def login_view(request):
 if request.user.is_authenticated:
  return redirect('dashboard')
 if request.method=='POST':
  f=LoginForm(request.POST)
  if f.is_valid():
   ident=f.cleaned_data['identity'].strip(); user_obj=User.objects.filter(public_id__iexact=ident).first() or User.objects.filter(email__iexact=ident).first()
   user=authenticate(request,username=user_obj.username if user_obj else ident,password=f.cleaned_data['password'])
   if user and user.is_active:
    login(request,user)
    AuditLog.objects.create(actor=user, action='LOGIN_SUCCESS', entity='User', entity_id=user.pk, details=_audit_request_context(request))
    return redirect('password_change' if user.must_change_password else 'dashboard')
   AuditLog.objects.create(actor=user_obj, action='LOGIN_FAILED', entity='User', entity_id=user_obj.pk if user_obj else '', details={**_audit_request_context(request), 'identifier_type': 'known_account' if user_obj else 'unknown_account'})
   messages.error(request,'Invalid credentials or inactive account.')
 else:f=LoginForm()
 return render(request,'auth/form.html',{'form':f,'heading':'Sign in to UPAY'})
@require_POST
def logout_view(request):
 if request.user.is_authenticated:
  AuditLog.objects.create(actor=request.user, action='LOGOUT', entity='User', entity_id=request.user.pk, details=_audit_request_context(request))
 logout(request)
 return redirect('home')

@login_required
def password_change(request):
 form = PasswordChangeForm(user=request.user, data=request.POST or None)
 for field in form.fields.values():
  field.widget.attrs.setdefault('class', 'form-control')
 if request.method == 'POST' and form.is_valid():
  user = form.save()
  if user.must_change_password:
   user.must_change_password = False
   user.save(update_fields=['must_change_password'])
  update_session_auth_hash(request, user)
  AuditLog.objects.create(actor=user, action='PASSWORD_CHANGED', entity='User', entity_id=user.pk)
  messages.success(request, 'Your password has been changed successfully.')
  return redirect('dashboard')
 return render(request, 'auth/password_change.html', {'form': form, 'heading': 'Change password', 'forced': request.user.must_change_password})
def role_required(*roles):
 def deco(fn):
  from functools import wraps
  @wraps(fn)
  def inner(request,*a,**kw):
   if not request.user.is_authenticated:return redirect('login')
   if request.user.role not in roles:return HttpResponseForbidden('You do not have permission to access this page.')
   return fn(request,*a,**kw)
  return inner
 return deco
@role_required('CUSTOMER')
def customer_profile(request):
 if request.method == 'POST':
  form = CustomerProfileForm(request.POST, instance=request.user)
  if form.is_valid():
   form.save()
   AuditLog.objects.create(
    actor=request.user,
    action='CUSTOMER_PROFILE_UPDATED',
    entity='User',
    entity_id=request.user.pk,
    details={'updated_fields': ['first_name', 'last_name', 'phone', 'address']},
   )
   messages.success(request, 'Your profile has been updated.')
   return redirect('customer_profile')
 else:
  form = CustomerProfileForm(instance=request.user)
 return render(request, 'customer/profile.html', {'form': form, 'customer': request.user})


def _collector_team_ids(user):
 """Own Collector ID plus members of the same groups for legacy team-manager accounts."""
 ids = {user.pk}
 if user.role == 'COLLECTOR' and user.is_supervisor:
  group_ids = user.collector_groups.values_list('pk', flat=True)
  ids.update(User.objects.filter(role='COLLECTOR', collector_groups__in=group_ids).values_list('pk', flat=True))
 return ids


COLLECTOR_PERMISSION_LABELS = {
 'can_view_customers': 'View customers', 'can_add_customers': 'Add customers',
 'can_edit_customers': 'Edit customers', 'can_view_applications': 'View applications',
 'can_review_applications': 'Review applications', 'can_edit_applications': 'Edit applications',
 'can_approve_applications': 'Approve applications', 'can_reject_applications': 'Reject applications',
 'can_view_assigned_accounts': 'View assigned accounts', 'can_view_payments': 'View payments',
 'can_verify_payments': 'Verify payments', 'can_record_collections': 'Record collections',
 'can_view_reports': 'View reports', 'can_send_notifications': 'Send notifications',
 'can_modify_terms': 'Modify application and loan terms', 'can_activate_loans': 'Activate agreements',
}


def _collector_permission_state(collector):
    """Read current expanded permissions from the append-only audit store.

    Existing deployments have no committed initial migration, so this release
    deliberately avoids changing the live schema. The latest permission audit
    entry is the durable source for the expanded per-user permission map.
    """
    state = {key: False for key in COLLECTOR_PERMISSION_LABELS}
    # Default deny: no Collector capability is enabled until Admin explicitly grants it.
    legacy = CollectorLoanPermission.objects.filter(collector=collector).first()
    # Editing loan terms is a privileged action and must be explicitly
    # granted by Admin in the permission audit history. Legacy model defaults
    # must never silently grant this capability.
    state['can_modify_terms'] = False
    latest = AuditLog.objects.filter(
        entity='CollectorLoanPermission', entity_id=str(legacy.pk if legacy else '')
    ).filter(action__in=['COLLECTOR_ACCESS_PERMISSIONS_UPDATED']).order_by('-created_at','-pk').first()
    if latest and isinstance(latest.details, dict):
        for key in state:
            if key == 'can_modify_terms':
                continue
            if key in latest.details:
                state[key] = bool(latest.details[key])
    elif legacy:
        # Older permission rows have no auditable Admin grant event; keep them read-only/hidden.
        for key in ('can_view_applications','can_review_applications','can_edit_applications',
                    'can_approve_applications','can_reject_applications',
                    'can_activate_loans','can_verify_payments'):
            state[key] = False
    # Only an Admin permission-save event may grant or revoke loan-term editing.
    admin_permission_event = AuditLog.objects.filter(
        entity='CollectorLoanPermission', entity_id=str(legacy.pk if legacy else ''),
        action='COLLECTOR_ACCESS_PERMISSIONS_UPDATED',
    ).order_by('-created_at', '-pk').first()
    if admin_permission_event and isinstance(admin_permission_event.details, dict):
        state['can_modify_terms'] = bool(admin_permission_event.details.get('can_modify_terms', False))
    return state


def _collector_can(user, permission):
    if user.role != 'COLLECTOR':
        return True
    if not user.is_active:
        return False
    return bool(_collector_permission_state(user).get(permission, False))


def _collector_loan_edit_scope_ids(user):
    """A Collector may edit only loans assigned directly to their own account."""
    return {user.pk}


def _collector_permission_required(permission):
    def decorator(view):
        from functools import wraps
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.user.role == 'COLLECTOR' and not _collector_can(request.user, permission):
                return HttpResponseForbidden('Your Collector account is not authorized to perform this action.')
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


def _collector_payment_queryset(user):
 """Payments recorded by this Collector or supervised group, plus legacy historical attribution records."""
 team_ids = _collector_team_ids(user)
 return Payment.objects.filter(Q(receiving_collector_id__in=team_ids) | Q(recorded_by_id__in=team_ids)).distinct()




def _dashboard_financial_analytics(loan_queryset, payment_queryset):
    """Return compact, role-scoped operational and financial dashboard metrics."""
    today = timezone.localdate()
    month_start = today.replace(day=1)
    active_loans = loan_queryset.filter(status='ACTIVE')
    completed_loans = loan_queryset.filter(status='COMPLETED')
    verified = payment_queryset.filter(status='VERIFIED')
    pending = payment_queryset.filter(status='PENDING')
    month_verified = verified.filter(verified_at__date__gte=month_start, verified_at__date__lte=today)
    today_verified = verified.filter(verified_at__date=today)
    daily_rows = list(
        verified.filter(verified_at__date__gte=today - timedelta(days=6), verified_at__date__lte=today)
        .annotate(day=TruncDate('verified_at')).values('day')
        .annotate(amount=Sum('amount'), count=Count('id')).order_by('day')
    )
    outstanding = sum((loan.balance for loan in active_loans), Decimal('0.00'))
    overdue_rows = overdue_installments(active_loans)
    return {
        'analytics_active_loans': active_loans.count(),
        'analytics_completed_loans': completed_loans.count(),
        'analytics_pending_amount': pending.aggregate(v=Sum('amount'))['v'] or Decimal('0.00'),
        'analytics_pending_count': pending.count(),
        'analytics_today_collection': today_verified.aggregate(v=Sum('amount'))['v'] or Decimal('0.00'),
        'analytics_month_collection': month_verified.aggregate(v=Sum('amount'))['v'] or Decimal('0.00'),
        'analytics_outstanding': outstanding,
        'analytics_daily_rows': daily_rows,
        'analytics_overdue_count': len(overdue_rows),
        'analytics_overdue_amount': sum((amount for _row, amount in overdue_rows), Decimal('0.00')),
    }

@login_required
def dashboard(request):
 u=request.user;ctx={'user':u}
 if u.role=='CUSTOMER':
  loans = Loan.objects.filter(customer=u).prefetch_related(
   'installments__allocations__payment',
   Prefetch('payments', queryset=Payment.objects.order_by('-created_at'), to_attr='customer_payment_history'),
  ).order_by('-start_date', '-id')
  customer_loan_cards = []
  for loan in loans:
   loan_rows = [row for row in loan.installments.filter(is_current=True) if row.scheduled_amount > 0]
   next_installment = next((row for row in loan_rows if row.outstanding > 0), None)
   latest_payment = loan.customer_payment_history[0] if loan.customer_payment_history else None
   summary = _customer_loan_payment_summary(loan)
   customer_loan_cards.append({
    'loan_id': loan.pk,
    'display_loan_id': loan.display_loan_id,
    'principal_amount': loan.principal,
    'weekly_installment_amount': summary['weekly_installment_amount'] if summary['weekly_installment_amount'] > 0 else None,
    'weekly_interest_amount': summary['weekly_interest_amount'],
    'current_outstanding': summary['current_outstanding'],
    'principal_remaining': summary['principal_remaining'],
    'is_active': loan.status in ('ACTIVE', 'COMPLETED') and summary['current_outstanding'] > 0,
    'is_closed': loan.status == 'CLOSED',
    'status_label': 'Closed' if loan.status == 'CLOSED' else ('Fully Repaid' if summary['principal_remaining'] <= 0 and summary['weekly_interest_amount'] <= 0 else ('Active' if loan.status == 'COMPLETED' else loan.get_status_display())),
    'is_weekly': loan.frequency == 'WEEKLY',
    'latest_payment_status': summary['payment_history'][0]['status'] if summary['payment_history'] else None,
    'latest_payment_date': summary['payment_history'][0]['date'] if summary['payment_history'] else None,
    'payment_history': summary['payment_history'],
   })
  ctx.update(
   customer_loan_cards=customer_loan_cards,
   applications=LoanApplication.objects.filter(customer=u).order_by('-created_at')[:5],
   notifications=u.notifications.order_by('-created_at')[:5],
   payment_checkout_enabled=_payment_checkout_enabled(),
  )
  return render(request,'customer/dashboard.html',ctx)
 if u.role=='COLLECTOR':
  team_ids = _collector_team_ids(u)
  scoped_payments = _collector_payment_queryset(u)
  customer_ids = User.objects.filter(role='CUSTOMER').filter(
   Q(loans__assigned_collector_id__in=team_ids) | Q(loan_applications__assigned_collector_id__in=team_ids)
  ).values_list('pk', flat=True).distinct()
  permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=u)
  access = _collector_permission_state(u)
  can_see_payments = access['can_view_payments']
  ctx.update(
   customers=User.objects.filter(pk__in=customer_ids).count() if access['can_view_customers'] else 0,
   loans=Loan.objects.filter(status='ACTIVE', assigned_collector_id__in=team_ids).count() if access['can_view_assigned_accounts'] else 0,
   today=(scoped_payments.filter(status='VERIFIED').aggregate(v=Sum('amount'))['v'] or 0) if can_see_payments else 0,
   pending=scoped_payments.filter(status='PENDING').count() if can_see_payments else 0,
   recent=scoped_payments.select_related('customer','loan').order_by('-created_at')[:8] if can_see_payments else [],
   permissions=access, is_supervisor=u.is_supervisor,
  )
  if access['can_view_payments'] and access['can_view_assigned_accounts']:
   ctx.update(_dashboard_financial_analytics(
    Loan.objects.filter(assigned_collector_id__in=team_ids),
    scoped_payments,
   ))
  return render(request,'collector/dashboard.html',ctx)
 all_loans = Loan.objects.all()
 all_payments = Payment.objects.all()
 ctx.update(
  customers=User.objects.filter(role='CUSTOMER').count(),
  collectors=User.objects.filter(role='COLLECTOR').count(),
  loans=Loan.objects.filter(status='ACTIVE').count(),
  applications=LoanApplication.objects.count(),
  pending_apps=LoanApplication.objects.filter(status__in=['SUBMITTED','REVIEW','DOCS']).count(),
  collected=Payment.objects.filter(status='VERIFIED').aggregate(v=Sum('amount'))['v'] or 0,
  outstanding=sum((l.balance for l in Loan.objects.filter(status='ACTIVE')),Decimal('0')),
  recent=Payment.objects.select_related('customer').order_by('-created_at')[:8],
 )
 ctx.update(_dashboard_financial_analytics(all_loans, all_payments))
 return render(request,'admin/dashboard.html',ctx)
@role_required('CUSTOMER')
def customer_loans(request):
 loans = Loan.objects.filter(customer=request.user).prefetch_related(
  'installments__allocations__payment',
  Prefetch('payments', queryset=Payment.objects.order_by('-created_at'), to_attr='customer_payment_history'),
 ).order_by('-start_date', '-id')
 loan_cards = []
 for loan in loans:
  rows = [row for row in loan.installments.filter(is_current=True) if row.scheduled_amount > 0]
  next_installment = next((row for row in rows if row.outstanding > 0), None)
  summary = _customer_loan_payment_summary(loan)
  fully_repaid = summary['principal_remaining'] <= 0 and summary['weekly_interest_amount'] <= 0
  effective_status = 'CLOSED' if loan.status == 'CLOSED' else ('COMPLETED' if fully_repaid else loan.status)
  latest_payment = loan.customer_payment_history[0] if loan.customer_payment_history else None
  loan_cards.append({
   'loan_id': loan.pk,
   'display_loan_id': loan.display_loan_id,
   'principal_amount': loan.principal,
   'total_payable': loan.total_payable,
   'paid_amount': loan.paid_amount,
   'weekly_installment_amount': summary['weekly_installment_amount'] if summary['weekly_installment_amount'] > 0 else None,
   'weekly_interest_amount': summary['weekly_interest_amount'],
   'principal_remaining': summary['principal_remaining'],
   'next_due_date': next_installment.due_date if next_installment else None,
   'next_installment_status': next_installment.status if next_installment else ('Paid' if fully_repaid else 'No pending installment'),
   'current_outstanding': summary['current_outstanding'],
   'is_active': loan.status in ('ACTIVE', 'COMPLETED') and not fully_repaid,
   'is_closed': loan.status == 'CLOSED',
   'is_fully_repaid': fully_repaid,
   'status_label': 'Closed' if loan.status == 'CLOSED' else ('Fully Repaid' if fully_repaid else ('Active' if loan.status == 'COMPLETED' else loan.get_status_display())),
   'is_weekly': loan.frequency == 'WEEKLY',
   'frequency_label': 'Weekly' if loan.frequency == 'WEEKLY' else 'Monthly',
   'latest_payment_status': summary['payment_history'][0]['status'] if summary['payment_history'] else None,
   'latest_payment_date': summary['payment_history'][0]['date'] if summary['payment_history'] else None,
   'payment_history': summary['payment_history'],
  })
 legacy_approved_applications = LoanApplication.objects.filter(
  customer=request.user, status='APPROVED'
 ).exclude(pk__in=Loan.objects.filter(application__isnull=False).values('application_id')).order_by('-approved_at')
 return render(request, 'customer/loans.html', {
  'loan_cards': loan_cards,
  'legacy_approved_applications': legacy_approved_applications,
  'payment_checkout_enabled': _payment_checkout_enabled(),
 })

@role_required('CUSTOMER')
def customer_loan_payment(request, pk):
    """Collect and confirm an amount, then create a pending direct-UPI intent."""
    loan = get_object_or_404(Loan, pk=pk, customer=request.user)
    if loan.status not in ('ACTIVE', 'COMPLETED') or loan.balance <= 0:
        messages.error(request, 'This loan has no outstanding balance.')
        return redirect('customer_loans')

    existing_pending = Payment.objects.filter(
        loan=loan, customer=request.user, method='UPI', status='PENDING',
        notes__contains='DIRECT_UPI_INTENT:',
    ).order_by('-created_at').first()
    if existing_pending:
        return redirect('customer_upi_intent_checkout', pk=existing_pending.pk)

    config_data = SystemConfiguration.get_solo().data or {}
    merchant_upi_id = (config_data.get('merchant_upi_id') or '').strip()
    upi_enabled = bool(config_data.get('allow_upi_payments', True))
    if not upi_enabled or not re.fullmatch(r'[A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64}', merchant_upi_id):
        messages.error(request, 'UPI payments are unavailable. Please contact support.')
        return redirect('customer_loans')

    payment_summary = _customer_loan_payment_summary(loan)
    weekly_interest = payment_summary['weekly_interest_amount']
    customer_outstanding = payment_summary['current_outstanding']
    minimum_payment = min(weekly_interest, customer_outstanding)
    if customer_outstanding <= 0:
        messages.info(request, 'There is no current principal or weekly interest balance to pay.')
        return redirect('dashboard')
    if request.method == 'GET':
        return render(request, 'customer/payment_amount.html', {
            'loan': loan,
            'outstanding_balance': customer_outstanding,
            'minimum_payment': minimum_payment,
            'weekly_interest_amount': weekly_interest,
            'checkout_token': uuid4().hex,
        })
    if request.method != 'POST':
        return HttpResponseNotAllowed(['GET', 'POST'])

    raw_token = (request.POST.get('checkout_token') or '').strip()
    if not re.fullmatch(r'[a-f0-9]{32}', raw_token):
        messages.error(request, 'Your payment session is invalid. Please try again.')
        return redirect('customer_loan_payment', pk=loan.pk)

    try:
        amount = Decimal((request.POST.get('amount') or '').strip()).quantize(Decimal('0.01'))
    except Exception:
        messages.error(request, 'Enter a valid payment amount.')
        return redirect('customer_loan_payment', pk=loan.pk)
    if not amount.is_finite() or amount <= 0:
        messages.error(request, 'Payment amount must be greater than ₹0.00.')
        return redirect('customer_loan_payment', pk=loan.pk)
    if amount > customer_outstanding:
        messages.error(request, 'Payment amount cannot exceed the current outstanding balance (remaining principal plus accrued unpaid interest).')
        return redirect('customer_loan_payment', pk=loan.pk)
    if amount < minimum_payment:
        messages.error(request, f'The minimum payment to clear accrued unpaid interest is ₹{minimum_payment:.2f}.')
        return redirect('customer_loan_payment', pk=loan.pk)

    if request.POST.get('confirm_payment') != 'yes':
        return render(request, 'customer/payment_confirm.html', {
            'loan': loan,
            'amount': amount,
            'outstanding_balance': customer_outstanding,
            'minimum_payment': minimum_payment,
            'weekly_interest_amount': weekly_interest,
            'interest_to_pay': min(amount, weekly_interest),
            'principal_reduction_preview': max(Decimal('0.00'), amount - min(amount, weekly_interest)),
            'checkout_token': raw_token,
        })

    token_marker = f'UPI_INTENT_TOKEN:{raw_token}'
    with transaction.atomic():
        locked_loan = get_object_or_404(
            Loan.objects.select_for_update(), pk=pk, customer=request.user
        )
        existing = Payment.objects.filter(customer=request.user, notes__contains=token_marker).first()
        if existing:
            return redirect('customer_upi_intent_checkout', pk=existing.pk)
        locked_summary = _customer_loan_payment_summary(locked_loan)
        locked_outstanding = locked_summary['current_outstanding']
        locked_minimum = min(locked_summary['weekly_interest_amount'], locked_outstanding)
        if locked_loan.status not in ('ACTIVE', 'COMPLETED') or amount > locked_outstanding:
            messages.error(request, 'The outstanding balance changed. Review the payment amount again.')
            return redirect('customer_loan_payment', pk=locked_loan.pk)
        if amount < locked_minimum:
            messages.error(request, f'The minimum payment has changed to ₹{locked_minimum:.2f}. Please review the amount again.')
            return redirect('customer_loan_payment', pk=locked_loan.pk)
        # Re-read routing settings immediately before creating the immutable payment snapshot.
        config_data = SystemConfiguration.get_solo().data or {}
        merchant_upi_id = (config_data.get('merchant_upi_id') or '').strip()
        payee_name = (config_data.get('merchant_payee_name') or 'UPAY BICARES').strip() or 'UPAY BICARES'
        if not config_data.get('allow_upi_payments', True) or not re.fullmatch(r'[A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64}', merchant_upi_id):
            messages.error(request, 'UPI payment routing is not configured. Please contact support.')
            return redirect('customer_loans')
        payment_reference = f'UPAY{locked_loan.pk:06d}{uuid4().hex[:12].upper()}'
        payment = Payment.objects.create(
            loan=locked_loan,
            customer=request.user,
            receiving_collector=locked_loan.assigned_collector,
            receiving_upi_id=merchant_upi_id,
            amount=amount,
            method='UPI',
            reference=payment_reference,
            status='PENDING',
            notes=(
                'DIRECT_UPI_INTENT: awaiting customer bank transfer and independent staff verification. '
                + f'\nUPI_PAYEE_NAME:{payee_name}\n' + token_marker
            ),
            recorded_by=request.user,
        )
        AuditLog.objects.create(
            actor=request.user,
            action='UPI_INTENT_PAYMENT_CREATED',
            entity='Payment',
            entity_id=payment.pk,
            details={
                'loan_id': locked_loan.pk,
                'amount': str(amount),
                'payment_reference': payment_reference,
                'receiving_upi_id': merchant_upi_id,
                'verification': 'MANUAL_BANK_CREDIT_CHECK_REQUIRED',
            },
        )
        Notification.objects.create(
            user=request.user,
            title='UPI payment initiated',
            message=f'UPI payment reference {payment_reference} for ₹{amount:.2f} is awaiting bank-credit verification.',
        )
    return redirect('customer_upi_intent_checkout', pk=payment.pk)


@role_required('CUSTOMER')
def customer_upi_intent_checkout(request, pk):
    """Show the UPI deep link and accept a customer-submitted UTR; never auto-verify."""
    payment = get_object_or_404(
        Payment.objects.select_related('loan'),
        pk=pk,
        customer=request.user,
        method='UPI',
        notes__contains='DIRECT_UPI_INTENT:',
    )
    if request.method == 'POST':
        if payment.status != 'PENDING':
            messages.info(request, 'This payment has already been processed.')
            return redirect('dashboard')
        utr = (request.POST.get('utr') or '').strip()
        if utr and not re.fullmatch(r'[A-Za-z0-9/-]{6,64}', utr):
            messages.error(request, 'Enter a valid UTR / bank reference (6–64 letters, numbers, / or -).')
            return redirect('customer_upi_intent_checkout', pk=payment.pk)
        with transaction.atomic():
            locked_payment = Payment.objects.select_for_update().get(
                pk=payment.pk, customer=request.user, method='UPI', status='PENDING'
            )
            if utr:
                marker = f'UPI_UTR:{utr}'
                if Payment.objects.filter(method='UPI', notes__contains=marker).exclude(pk=locked_payment.pk).exists():
                    messages.error(request, 'This UTR has already been submitted. Contact support if you believe this is an error.')
                    return redirect('customer_upi_intent_checkout', pk=locked_payment.pk)
                locked_payment.notes = (locked_payment.notes + '\n' + marker).strip()
            already_notified = 'CUSTOMER_RETURN_NOTIFIED:1' in locked_payment.notes
            if not already_notified:
                locked_payment.notes = (locked_payment.notes + '\nCUSTOMER_RETURN_NOTIFIED:1').strip()
            if 'CUSTOMER_PAYMENT_SUBMITTED_AT:' not in locked_payment.notes:
                locked_payment.notes = (locked_payment.notes + '\nCUSTOMER_PAYMENT_SUBMITTED_AT:' + timezone.localtime(timezone.now()).isoformat()).strip()
            locked_payment.notes = (locked_payment.notes + '\nCustomer returned from UPI intent and submitted payment details; bank credit still requires staff verification.').strip()
            locked_payment.save(update_fields=['notes'])
            AuditLog.objects.create(
                actor=request.user,
                action='UPI_INTENT_CUSTOMER_RETURNED',
                entity='Payment',
                entity_id=locked_payment.pk,
                details={'payment_reference': locked_payment.reference, 'utr_submitted': bool(utr), 'status': 'PENDING'},
            )
            if not already_notified:
                notification_message = (
                    f'Customer {request.user.display_id} submitted UPI payment {locked_payment.payment_id} '
                    f'for {locked_payment.loan.display_loan_id} (₹{locked_payment.amount:.2f}). '
                    'The payment remains pending until actual bank credit is verified.'
                )
                recipients = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
                if locked_payment.loan.assigned_collector_id:
                    recipients.add(locked_payment.loan.assigned_collector_id)
                for recipient_id in recipients:
                    Notification.objects.create(
                        user_id=recipient_id,
                        title='Customer submitted UPI payment',
                        message=notification_message,
                    )
                Notification.objects.create(
                    user=request.user,
                    title='UPI payment submitted for verification',
                    message=f'Payment {locked_payment.payment_id} remains pending until UPAY staff confirms the bank credit.',
                )
        messages.success(request, 'Payment details submitted. Your Dashboard has been updated; the payment remains pending until staff verifies bank credit.')
        return redirect('dashboard')

    config_data = SystemConfiguration.get_solo().data or {}
    configured_payee_name = (config_data.get('merchant_payee_name') or 'UPAY BICARES').strip() or 'UPAY BICARES'
    payee_name = next((line.split(':', 1)[1] for line in payment.notes.splitlines() if line.startswith('UPI_PAYEE_NAME:')), configured_payee_name)
    intent_params = urlencode({
        'pa': payment.receiving_upi_id,
        'pn': payee_name,
        'am': f'{payment.amount:.2f}',
        'cu': 'INR',
        'tn': f'Loan repayment {payment.loan.display_loan_id}',
        'tr': payment.reference,
    })
    upi_uri = 'upi://pay?' + intent_params
    # Navi's Android package identifier is com.naviapp. Android package targeting
    # is best-effort: the installed app must support the UPI pay intent.
    navi_fallback = 'https://play.google.com/store/apps/details?id=com.naviapp'
    navi_uri = (
        'intent://pay?' + intent_params +
        '#Intent;scheme=upi;package=com.naviapp;S.browser_fallback_url=' +
        quote(navi_fallback, safe='') + ';end'
    )
    return render(request, 'customer/upi_intent_checkout.html', {
        'payment': payment,
        'loan': payment.loan,
        'payee_name': payee_name,
        'upi_intent_uri': upi_uri,
        'navi_intent_uri': navi_uri,
    })


@role_required('CUSTOMER')
def dummy_checkout(request, pk):
    """Test-only payment simulator; simulated success is deliberately pending."""
    if not getattr(settings, 'DUMMY_CHECKOUT_ENABLED', False):
        messages.error(request, 'Online checkout is temporarily unavailable.')
        return redirect('customer_loans')
    payment = get_object_or_404(
        Payment.objects.select_related('loan'),
        pk=pk, customer=request.user, method='OTHER',
        notes__contains='DUMMY_CHECKOUT_TOKEN:',
    )
    result_marker = 'DUMMY_CHECKOUT_RESULT:'
    result = None
    for outcome in ('SIMULATED_SUCCESS', 'SIMULATED_PENDING', 'SIMULATED_FAILURE'):
        if result_marker + outcome in payment.notes:
            result = outcome
            break

    if request.method == 'POST':
        if result:
            messages.info(request, 'This test checkout has already been completed.')
            return redirect('dummy_checkout_result', pk=payment.pk)
        action = (request.POST.get('result') or '').strip().lower()
        outcomes = {
            'success': 'SIMULATED_SUCCESS',
            'pending': 'SIMULATED_PENDING',
            'failure': 'SIMULATED_FAILURE',
        }
        outcome = outcomes.get(action)
        if not outcome:
            messages.error(request, 'Choose a valid test checkout result.')
            return redirect('dummy_checkout', pk=payment.pk)
        with transaction.atomic():
            locked_payment = get_object_or_404(
                Payment.objects.select_for_update(), pk=pk, customer=request.user,
                method='OTHER', notes__contains='DUMMY_CHECKOUT_TOKEN:',
            )
            if result_marker in locked_payment.notes:
                return redirect('dummy_checkout_result', pk=locked_payment.pk)
            locked_payment.notes = (locked_payment.notes + '\n' + result_marker + outcome).strip()
            update_fields = ['notes']
            if outcome == 'SIMULATED_FAILURE':
                locked_payment.status = 'REJECTED'
                update_fields.append('status')
            # Simulated success and pending stay PENDING. Only the existing
            # authorized verification workflow can transition them to VERIFIED.
            locked_payment.save(update_fields=update_fields)
            AuditLog.objects.create(
                actor=request.user,
                action='DUMMY_CHECKOUT_' + outcome,
                entity='Payment',
                entity_id=locked_payment.pk,
                details={'loan_id': locked_payment.loan_id, 'amount': str(locked_payment.amount),
                         'payment_status': locked_payment.status, 'mode': 'TEST_ONLY'},
            )
            Notification.objects.create(
                user=request.user,
                title='Test payment result',
                message=(
                    f'Test payment {locked_payment.payment_id}: {outcome.replace("_", " ").title()}. '
                    + ('The payment remains Pending Verification.' if outcome != 'SIMULATED_FAILURE'
                       else 'The test payment failed and was not applied to your balance.')
                ),
            )
        return redirect('dummy_checkout_result', pk=payment.pk)

    if request.method != 'GET':
        return HttpResponseNotAllowed(['GET', 'POST'])
    if result:
        return redirect('dummy_checkout_result', pk=payment.pk)
    return render(request, 'customer/dummy_checkout.html', {'payment': payment})


@role_required('CUSTOMER')
def dummy_checkout_result(request, pk):
    if not getattr(settings, 'DUMMY_CHECKOUT_ENABLED', False):
        messages.error(request, 'Online checkout is temporarily unavailable.')
        return redirect('customer_loans')
    payment = get_object_or_404(
        Payment.objects.select_related('loan'),
        pk=pk, customer=request.user, method='OTHER',
        notes__contains='DUMMY_CHECKOUT_TOKEN:',
    )
    outcome = 'SIMULATED_PENDING'
    for candidate in ('SIMULATED_SUCCESS', 'SIMULATED_PENDING', 'SIMULATED_FAILURE'):
        if 'DUMMY_CHECKOUT_RESULT:' + candidate in payment.notes:
            outcome = candidate
            break
    return render(request, 'customer/dummy_checkout_result.html', {
        'payment': payment,
        'outcome': outcome,
    })

@role_required('CUSTOMER')
def apply_loan(request):
 customer = request.user
 previous_application = LoanApplication.objects.filter(customer=customer).exclude(
  status='CANCELLED'
 ).order_by('-created_at', '-pk').first()
 previous_initial = {}
 if previous_application:
  # Reuse applicant details and KYC files, but never copy the previous loan request.
  for field_name in (
   'address', 'date_of_birth', 'employment_type', 'occupation', 'monthly_income',
   'existing_loans', 'existing_loan_details',
  ):
   previous_initial[field_name] = getattr(previous_application, field_name)
 if request.method == 'POST':
  form = ApplicationForm(request.POST, request.FILES, customer=customer,
                         previous_application=previous_application)
  if form.is_valid():
   application = form.save(commit=False)
   if previous_application:
    if not request.FILES.get('identity_document') and previous_application.identity_document:
     application.identity_document.name = previous_application.identity_document.name
    if not request.FILES.get('address_document') and previous_application.address_document:
     application.address_document.name = previous_application.address_document.name
   application.customer = customer
   application.applicant_name = customer.get_full_name().strip() or customer.username
   application.applicant_email = customer.email
   application.applicant_phone = customer.phone
   application.save()
   AuditLog.objects.create(
    actor=customer, action='APPLICATION_SUBMITTED', entity='LoanApplication',
    entity_id=application.pk,
    details={'requested_amount': str(application.requested_amount), 'frequency': application.frequency,
             'duration': application.duration, 'documents_submitted': bool(
                 application.identity_document or application.address_document or application.income_document)}
   )
   Notification.objects.create(
    user=customer, title='Application submitted',
    message=f'Application {application.application_id} has been submitted and is awaiting review.'
   )
   messages.success(request, f'Loan application {application.application_id} submitted successfully.')
   return redirect('dashboard')
 else:
  initial = {'address': customer.address, 'occupation': ''}
  initial.update(previous_initial)
  form = ApplicationForm(customer=customer, previous_application=previous_application,
                         initial=initial)
 return render(request, 'customer/apply_loan.html', {
  'form': form, 'customer': customer, 'previous_application': previous_application,
  'heading': 'Loan application',
  'subtitle': 'Review your details and provide the information required for your loan request.'
 })
def _paginate_queryset(request, queryset, per_page=25, page_param='page'):
    """Paginate a queryset while preserving active GET filters in navigation."""
    from django.core.paginator import Paginator
    from django.http import QueryDict
    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(request.GET.get(page_param))
    query_params = request.GET.copy()
    query_params.pop('page', None)
    return page_obj, query_params.urlencode()


@role_required('COLLECTOR','ADMIN')
@_collector_permission_required('can_view_customers')
def customers(request):
 qs = User.objects.filter(role='CUSTOMER').order_by('-date_joined')
 if request.user.role == 'COLLECTOR':
  team_ids = _collector_team_ids(request.user)
  qs = qs.filter(
   Q(loans__assigned_collector_id__in=team_ids) |
   Q(loan_applications__assigned_collector_id__in=team_ids)
  ).distinct()
 q = request.GET.get('q', '').strip()[:120]
 if q:
  customer_search = (
   Q(first_name__icontains=q) | Q(last_name__icontains=q) |
   Q(email__icontains=q) | Q(public_id__icontains=q) |
   Q(phone__icontains=q) | Q(loan_applications__applicant_phone__icontains=q)
  )
  if q.isdigit():
   customer_search |= Q(pk=int(q)) | Q(loans__id=int(q)) | Q(loans__application_id=int(q)) | Q(loan_applications__id=int(q))
  qs = qs.filter(customer_search).distinct()
 qs = qs.order_by('-date_joined')
 if request.user.role == 'COLLECTOR':
  visible_loans = Loan.objects.filter(assigned_collector_id__in=_collector_team_ids(request.user)).order_by('-start_date')
 else:
  visible_loans = Loan.objects.all().order_by('-start_date')
 qs = qs.prefetch_related(Prefetch('loans', queryset=visible_loans, to_attr='statement_loans'))
 page_obj, querystring = _paginate_queryset(request, qs, 25)
 return render(request, 'collector/customers.html', {
  'customers': page_obj.object_list, 'page_obj': page_obj,
  'pagination_query': querystring, 'q': q,
 })


@role_required('COLLECTOR','ADMIN')
@_collector_permission_required('can_view_customers')
def customer_detail(request, pk):
 customer = get_object_or_404(User, pk=pk, role='CUSTOMER')
 loans = Loan.objects.filter(customer=customer).prefetch_related(
  'installments__allocations__payment'
 ).order_by('-start_date','-id')
 applications = LoanApplication.objects.filter(customer=customer).select_related(
  'product','assigned_collector','approved_by'
 ).order_by('-created_at')
 if request.user.role == 'COLLECTOR':
  team_ids = _collector_team_ids(request.user)
  has_scoped_loan = loans.filter(assigned_collector_id__in=team_ids).exists()
  has_scoped_application = applications.filter(assigned_collector_id__in=team_ids).exists()
  if not (has_scoped_loan or has_scoped_application):
   return HttpResponseForbidden('This customer is outside your assigned group.')
  loans = loans.filter(assigned_collector_id__in=team_ids)
  applications = applications.filter(
   Q(assigned_collector_id__in=team_ids) |
   Q(assigned_collector__isnull=True, customer__loans__assigned_collector_id__in=team_ids)
  ).distinct()
 loan_rows = []
 for loan in loans:
  fully_repaid = loan.balance <= 0
  next_row = next((row for row in loan.installments.filter(is_current=True) if row.scheduled_amount > 0 and row.outstanding > 0), None)
  loan_rows.append({
   'loan': loan,
   'effective_status': 'Closed' if loan.status == 'CLOSED' else ('Fully Repaid' if fully_repaid else loan.get_status_display()),
   'next_due': next_row.due_date if next_row else None,
   'next_amount': next_row.outstanding if next_row else None,
  })
 return render(request, 'collector/customer_detail.html', {
  'customer': customer, 'loan_rows': loan_rows, 'applications': applications,
  'loan_count': len(loan_rows),
  'active_loan_count': sum(1 for row in loan_rows if row['loan'].status == 'ACTIVE' and row['loan'].balance > 0),
  'total_outstanding': sum((row['loan'].balance for row in loan_rows), Decimal('0.00')),
 })

@role_required('COLLECTOR','ADMIN')
@_collector_permission_required('can_record_collections')
def cash_collection(request):
 """Record a cash collection against a customer loan; verification allocates it."""
 if request.method == 'POST':
  form = CashCollectionForm(request.POST, user=request.user)
  if form.is_valid():
   with transaction.atomic():
    loan = Loan.objects.select_for_update().select_related('customer').get(pk=form.cleaned_data['loan'].pk)
    amount = form.cleaned_data['amount']
    if loan.customer_id != form.cleaned_data['customer'].pk:
     form.add_error('loan', 'Selected loan does not belong to this customer.')
    elif request.user.role == 'COLLECTOR' and loan.assigned_collector_id not in _collector_team_ids(request.user):
     form.add_error('loan', 'This loan is outside your assigned collection scope.')
    elif loan.status not in ('ACTIVE', 'COMPLETED') or amount > loan.balance:
     form.add_error('amount', 'The loan balance changed. Refresh and enter an amount within the current balance.')
    else:
     payment = Payment.objects.create(
      loan=loan, customer=loan.customer, amount=amount, method='CASH',
      status='PENDING', notes=form.cleaned_data.get('notes', '').strip(),
      recorded_by=request.user,
      receiving_collector=request.user if request.user.role == 'COLLECTOR' else None,
     )
     AuditLog.objects.create(actor=request.user, action='CASH_COLLECTION_RECORDED', entity='Payment', entity_id=payment.pk,
      details={'customer_id': loan.customer_id, 'loan_id': loan.pk, 'amount': str(amount), 'status': 'PENDING'})
     Notification.objects.create(user=loan.customer, title='Cash payment recorded',
      message=f'Cash collection of ₹{amount:.2f} for loan {loan.display_loan_id} was recorded and is awaiting verification.')
     messages.success(request, f'Cash collection PAY{payment.pk:07d} recorded. It will update the EMI ledger after verification.')
     return redirect('payments')
 else:
  selected_customer = request.GET.get('customer')
  form = CashCollectionForm(user=request.user, initial={'customer': selected_customer} if selected_customer else None)
 return render(request, 'collector/cash_collection.html', {'form': form, 'heading': 'Cash collection', 'selected_customer': request.GET.get('customer') if request.method == 'GET' else request.POST.get('customer')})


@role_required('COLLECTOR','ADMIN')
@_collector_permission_required('can_record_collections')
def record_payment(request):
 if request.method == 'POST':
  form = PaymentForm(request.POST, user=request.user)
  if form.is_valid():
   with transaction.atomic():
    loan = Loan.objects.select_for_update().get(pk=form.cleaned_data['loan'].pk)
    # Recheck both ownership scope and balance after acquiring the loan lock.
    amount = form.cleaned_data['amount']
    if request.user.role == 'COLLECTOR' and loan.assigned_collector_id != request.user.pk:
     form.add_error('loan', 'This loan is no longer assigned to your account.')
    elif loan.status not in ('ACTIVE', 'COMPLETED') or amount > loan.balance:
     form.add_error('amount', 'The loan balance changed. Refresh and enter an amount within the current outstanding balance.')
    else:
     payment = form.save(commit=False)
     payment.loan = loan
     payment.customer = loan.customer
     payment.recorded_by = request.user
     if payment.method == 'UPI':
      config_data = SystemConfiguration.get_solo().data or {}
      merchant_upi_id = (config_data.get('merchant_upi_id') or '').strip()
      if not config_data.get('allow_upi_payments', True) or not re.fullmatch(r'[A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64}', merchant_upi_id):
       form.add_error('method', 'UPI collection is unavailable because the company Merchant UPI ID is not configured.')
      else:
       payment.receiving_collector = loan.assigned_collector or (request.user if request.user.role == 'COLLECTOR' else None)
       payment.receiving_upi_id = merchant_upi_id
     else:
      # Cash/bank collections are attributed to the staff member who recorded them,
      # not to the currently selected UPI destination.
       payment.receiving_upi_id = ''
     if not form.errors:
      payment.status = 'PENDING'
      payment.save()
      AuditLog.objects.create(actor=request.user, action='PAYMENT_RECORDED', entity='Payment', entity_id=payment.pk,
                              details={'loan_id': loan.pk, 'amount': str(payment.amount), 'method': payment.method})
      messages.success(request, 'Payment recorded and awaiting independent verification.')
      return redirect('dashboard')
 else:
  form = PaymentForm(user=request.user)
 return render(request, 'shared/form_page.html', {'form': form, 'heading': 'Record collection',
                'subtitle': 'Only assigned loans are available to Collectors. Collections remain pending until independently verified.'})
@role_required('ADMIN','COLLECTOR')
def applications(request):
 permissions = None
 if request.user.role == 'COLLECTOR':
  if not _collector_can(request.user, 'can_view_applications'):
   return HttpResponseForbidden('Admin has not granted application-view permission.')
  qs = LoanApplication.objects.filter(assigned_collector_id=request.user.pk)
 else:
  qs = LoanApplication.objects.all()
 qs = qs.select_related('customer','product','assigned_collector').order_by('-created_at')
 q = request.GET.get('q', '').strip()[:120]
 status_filter = request.GET.get('status', '').strip().upper()
 frequency_filter = request.GET.get('frequency', '').strip().upper()
 valid_statuses = {choice[0] for choice in LoanApplication.STATUS}
 if q:
  application_search = (
   Q(applicant_name__icontains=q) | Q(applicant_phone__icontains=q) |
   Q(customer__public_id__icontains=q) | Q(customer__email__icontains=q) |
   Q(assigned_collector__first_name__icontains=q) |
   Q(assigned_collector__last_name__icontains=q)
  )
  app_number = q.upper()[3:] if q.upper().startswith('APP') else q
  if app_number.isdigit():
   application_search |= Q(pk=int(app_number))
  qs = qs.filter(application_search)
 if status_filter in valid_statuses:
  qs = qs.filter(status=status_filter)
 if frequency_filter in ('WEEKLY','MONTHLY'):
  qs = qs.filter(frequency=frequency_filter)
 page_obj, querystring = _paginate_queryset(request, qs, 25)
 return render(request,'admin/applications.html',{
  'applications':page_obj.object_list, 'page_obj':page_obj,
  'pagination_query':querystring, 'q':q, 'status_filter':status_filter,
  'frequency_filter':frequency_filter,
  'status_choices':LoanApplication.STATUS,
  'is_collector':request.user.role == 'COLLECTOR', 'permissions':permissions,
 })


def _application_access(request, application):
 if request.user.role == 'ADMIN':
  return None
 if application.assigned_collector_id != request.user.pk:
  return HttpResponseForbidden('This application is not assigned directly to your account.')
 permission_state = _collector_permission_state(request.user)
 if not permission_state.get('can_view_applications', False):
  return HttpResponseForbidden('Admin has not granted application-view permission.')
 return permission_state


def _application_snapshot(application):
 return {
  'requested_amount': str(application.requested_amount),
  'duration': application.duration,
  'frequency': application.frequency,
  'proposed_amount': str(application.proposed_amount) if application.proposed_amount is not None else None,
  'proposed_interest_rate': str(application.proposed_interest_rate) if application.proposed_interest_rate is not None else None,
  'proposed_duration': application.proposed_duration,
  'proposed_frequency': application.proposed_frequency,
  'status': application.status,
  'assigned_collector_id': application.assigned_collector_id,
 }


@role_required('ADMIN','COLLECTOR')
def application_detail(request, pk):
 application = get_object_or_404(
  LoanApplication.objects.select_related('customer','product','assigned_collector','approved_by','rejected_by','last_reviewed_by'), pk=pk
 )
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden):
  return permissions
 review_form = ApplicationReviewForm(instance=application)
 note_form = ApplicationReviewNoteForm()
 if request.user.role == 'COLLECTOR':
  note_form.fields['note_type'].choices = [('ENQUIRY', 'Enquiry'), ('INTERNAL', 'Internal note')]
 collectors_qs = User.objects.filter(role='COLLECTOR', is_active=True).order_by('first_name','id') if request.user.role == 'ADMIN' else User.objects.none()
 live_loan = Loan.objects.select_related('customer', 'assigned_collector').filter(application=application).first()
 can_manage_live_loan = bool(live_loan and live_loan.status != 'CLOSED' and live_loan.balance > 0 and (
  request.user.role == 'ADMIN' or
  (request.user.role == 'COLLECTOR' and _collector_can(request.user, 'can_modify_terms')
   and live_loan.assigned_collector_id in _collector_loan_edit_scope_ids(request.user))
 ))
 return render(request, 'admin/application_detail.html', {
  'application': application, 'permissions': permissions, 'is_collector': request.user.role == 'COLLECTOR',
  'review_form': review_form, 'note_form': note_form, 'collectors': collectors_qs,
  'can_modify_terms': request.user.role == 'ADMIN' or (request.user.role == 'COLLECTOR' and _collector_can(request.user, 'can_edit_applications') and _collector_can(request.user, 'can_modify_terms')),
  'live_loan': live_loan, 'can_manage_live_loan': can_manage_live_loan,
  'live_loan_next_installment': (next((row for row in live_loan.installments.filter(is_current=True, scheduled_amount__gt=0).order_by('due_date','number') if row.outstanding > 0), None) if live_loan else None),
  'live_loan_form': LoanModificationForm(loan=live_loan) if can_manage_live_loan else None,
  'revisions': application.revisions.select_related('actor')[:20],
  'review_notes': application.review_notes.select_related('author')[:30],
 })


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def application_edit_terms(request, pk):
 if request.method != 'POST':
  return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
 if application.status == 'CLOSED':
  return HttpResponseForbidden('Closed loan applications are read-only.')
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 if request.user.role == 'COLLECTOR' and not (_collector_can(request.user, 'can_edit_applications') and _collector_can(request.user, 'can_modify_terms')):
  return HttpResponseForbidden('Admin has not granted application-term edit permission.')
 if application.status in ('APPROVED', 'ACTIVE', 'REJECTED') or application.activated_at:
  messages.error(request, 'Application terms are locked after approval, rejection or activation. Reopen through an authorized Admin workflow if a correction is required.')
  return redirect('application_detail', pk=pk)
 before = _application_snapshot(application)
 form = ApplicationReviewForm(request.POST, instance=application)
 if form.is_valid():
  changed = []
  for field in form.changed_data:
   changed.append(field)
  form.save()
  application.last_reviewed_by = request.user
  if not application.review_started_at: application.review_started_at = timezone.now()
  if application.status == 'SUBMITTED': application.status = 'REVIEW'
  application.save()
  after = _application_snapshot(application)
  ApplicationRevision.objects.create(application=application, actor=request.user, changed_fields=changed, snapshot={'before':before,'after':after})
  AuditLog.objects.create(actor=request.user, action='APPLICATION_TERMS_UPDATED', entity='LoanApplication', entity_id=application.pk, details={'changed_fields':changed, 'actor_role': request.user.role, 'is_supervisor': bool(request.user.role == 'COLLECTOR' and request.user.is_supervisor), 'scope': 'supervised_group' if request.user.role == 'COLLECTOR' and request.user.is_supervisor else 'admin_or_collector_permission'})
  messages.success(request, "Proposed installment terms saved. The customer's original request remains unchanged.")
 else:
  for field, errors in form.errors.items():
   for error in errors: messages.error(request, f'{field}: {error}')
 return redirect('application_detail', pk=pk)


@role_required('ADMIN','COLLECTOR')
@_collector_permission_required('can_review_applications')
@transaction.atomic
def application_add_note(request, pk):
 if request.method != 'POST': return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
 if application.status == 'CLOSED':
  return HttpResponseForbidden('Closed loan applications are read-only.')
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 form = ApplicationReviewNoteForm(request.POST)
 if form.is_valid():
  note_type = form.cleaned_data['note_type']
  # Only Admin may write a customer-facing note; staff notes remain internal/enquiry notes.
  if note_type == 'CUSTOMER' and request.user.role != 'ADMIN':
   return HttpResponseForbidden('Only Admin can add customer-facing application updates.')
  note = ApplicationReviewNote.objects.create(application=application, author=request.user, note_type=note_type, note=form.cleaned_data['note'])
  AuditLog.objects.create(actor=request.user, action='APPLICATION_NOTE_ADDED', entity='LoanApplication', entity_id=application.pk, details={'note_id':note.pk,'note_type':note_type})
  if note_type == 'CUSTOMER':
   Notification.objects.create(user=application.customer, title='Loan application update', message=f'Application {application.application_id}: {note.note}')
  messages.success(request, 'Application note added.')
 else:
  messages.error(request, 'Please enter a valid note.')
 return redirect('application_detail', pk=pk)


@role_required('ADMIN')
@transaction.atomic
def application_assign(request, pk):
 if request.method != 'POST': return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
 collector = get_object_or_404(User, pk=request.POST.get('collector_id'), role='COLLECTOR', is_active=True)
 previous_id = application.assigned_collector_id
 application.assigned_collector = collector
 application.save(update_fields=['assigned_collector'])
 AuditLog.objects.create(actor=request.user, action='APPLICATION_ASSIGNED', entity='LoanApplication', entity_id=application.pk, details={'previous_collector_id':previous_id,'new_collector_id':collector.pk})
 Notification.objects.create(user=collector, title='Application assigned', message=f'Application {application.application_id} has been assigned to you for review.')
 messages.success(request, f'{application.application_id} assigned to {collector.get_full_name() or collector.username}.')
 return redirect('application_detail', pk=pk)


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def application_decision(request,pk):
 if request.method != 'POST': return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
 if application.status == 'CLOSED':
  return HttpResponseForbidden('Closed loan applications are read-only.')
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 decision = request.POST.get('decision','').strip().lower()
 note = request.POST.get('note','').strip()
 if request.user.role == 'COLLECTOR':
  allowed = ((decision == 'review' and _collector_can(request.user, 'can_review_applications')) or
             (decision == 'request_documents' and _collector_can(request.user, 'can_review_applications')) or
             (decision == 'approve' and _collector_can(request.user, 'can_approve_applications')) or
             (decision == 'reject' and _collector_can(request.user, 'can_reject_applications')) or
             (decision == 'activate' and _collector_can(request.user, 'can_activate_loans')))
  if not allowed: return HttpResponseForbidden('You do not have permission to perform this application action.')
 if decision in ('reject','request_documents') and len(note) < 3:
  messages.error(request, 'Provide a reason or clear document request before continuing.')
  return redirect('application_detail', pk=pk)
 if decision in ('review','request_documents','approve','reject') and application.status in ('APPROVED','ACTIVE','REJECTED'):
  messages.error(request, 'This application has already reached a final decision.')
  return redirect('application_detail', pk=pk)
 if decision == 'review':
  application.status = 'REVIEW'; application.last_reviewed_by = request.user
  if not application.review_started_at: application.review_started_at = timezone.now()
 elif decision == 'request_documents':
  application.status = 'DOCS'; application.last_reviewed_by = request.user
 elif decision == 'approve':
  # Require an authorized reviewer to set the complete installment plan before sanction.
  if (application.proposed_installment_amount is None or application.proposed_first_due_date is None
      or application.proposed_duration is None or not application.proposed_frequency):
   messages.error(request, 'Set installment frequency, amount, duration and first due date in Proposed Terms before approving.')
   return redirect('application_detail', pk=pk)
  # Approval and sanction are one atomic business action: create the loan
  # contract and immutable EMI schedule before exposing ACTIVE to the customer.
  application.status = 'APPROVED'
  application.approved_by = request.user
  application.approved_at = timezone.now()
  application.decision_note = note
  loan = activate_loan(
   application, request.user,
   collector=request.user if request.user.role == 'COLLECTOR' else application.assigned_collector,
  )
  application.status = 'ACTIVE'
  application.save(update_fields=['status', 'approved_by', 'approved_at', 'activated_at', 'decision_note'])
  if note:
   application.decision_note = note
   ApplicationReviewNote.objects.create(application=application, author=request.user, note_type='INTERNAL', note=note)
  AuditLog.objects.create(
   actor=request.user, action='APPLICATION_APPROVED_AND_SANCTIONED',
   entity='LoanApplication', entity_id=application.pk,
   details={'loan_id': loan.pk, 'actor_role': request.user.role},
  )
  Notification.objects.create(
   user=application.customer, title='Loan approved and sanctioned',
   message=(f'Your application {application.application_id} has been approved. '
            f'Loan {loan.display_loan_id} is now active. Your repayment schedule is available in My Loans.'),
  )
  messages.success(request, f'Application approved and loan {loan.display_loan_id} sanctioned successfully.')
  return redirect('application_detail', pk=pk)
 elif decision == 'reject':
  application.status = 'REJECTED'; application.rejected_by = request.user; application.rejected_at = timezone.now()
 elif decision == 'activate':
  if (application.proposed_installment_amount is None or application.proposed_first_due_date is None
      or application.proposed_duration is None or not application.proposed_frequency):
   messages.error(request, 'Set the complete installment plan before activation.')
   return redirect('application_detail', pk=pk)
  if application.status != 'APPROVED':
   messages.error(request, 'Only an approved application can be activated.')
   return redirect('application_detail', pk=pk)
  if hasattr(application, 'loan'):
   messages.info(request, 'A loan has already been activated for this application.')
   return redirect('application_detail', pk=pk)
  loan = activate_loan(application, request.user, collector=request.user if request.user.role == 'COLLECTOR' else application.assigned_collector)
  application.status = 'ACTIVE'
  application.activated_at = timezone.now()
  application.save(update_fields=['status','activated_at'])
  AuditLog.objects.create(actor=request.user, action='APPLICATION_LOAN_ACTIVATED', entity='LoanApplication', entity_id=application.pk, details={'loan_id':loan.pk})
  Notification.objects.create(user=application.customer, title='Loan activated', message=f'Your approved application {application.application_id} has been activated as loan {loan.display_loan_id}.')
  messages.success(request, f'Loan {loan.display_loan_id} activated successfully.')
  return redirect('application_detail', pk=pk)
 else:
  messages.error(request, 'Unknown application action.')
  return redirect('application_detail', pk=pk)
 if note:
  application.decision_note = note
  ApplicationReviewNote.objects.create(application=application, author=request.user, note_type='ENQUIRY' if decision in ('review','request_documents') else 'INTERNAL', note=note)
 application.save()
 AuditLog.objects.create(actor=request.user, action=f'APPLICATION_{decision.upper()}', entity='LoanApplication', entity_id=application.pk, details={'note':note,'actor_role':request.user.role})
 customer_message = f'Your application {application.application_id} status is now {application.get_status_display()}.'
 if decision == 'request_documents': customer_message += f' Requested update: {note}'
 Notification.objects.create(user=application.customer, title='Loan application updated', message=customer_message)
 messages.success(request, 'Application status updated.')
 return redirect('application_detail', pk=pk)


@role_required('ADMIN','COLLECTOR')
def application_document(request, pk, document_type):
 application = get_object_or_404(LoanApplication, pk=pk)
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 fields = {'identity':'identity_document','address':'address_document','income':'income_document'}
 if document_type not in fields: raise Http404('Document not found.')
 uploaded = getattr(application, fields[document_type])
 if not uploaded: raise Http404('Document not found.')
 try:
  uploaded.open('rb')
 except (FileNotFoundError, OSError): raise Http404('Document file is unavailable.')
 suffix = Path(uploaded.name).suffix.lower()
 content_types = {'.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}
 content_type = content_types.get(suffix, 'application/octet-stream')
 response = FileResponse(uploaded, content_type=content_type)
 disposition = 'attachment' if suffix == '.pdf' else 'inline'
 response['Content-Disposition'] = f'{disposition}; filename="{get_valid_filename(Path(uploaded.name).name)}"'
 response['X-Content-Type-Options'] = 'nosniff'
 response['Content-Security-Policy'] = "default-src 'none'; sandbox"
 response['Cache-Control'] = 'private, no-store'
 AuditLog.objects.create(actor=request.user, action='APPLICATION_DOCUMENT_VIEWED', entity='LoanApplication', entity_id=application.pk, details={'document_type':document_type})
 return response


@role_required('ADMIN')
def collectors(request):
 form = CollectorCreationForm(request.POST or None)
 if request.method == 'POST' and form.is_valid():
  data = form.cleaned_data
  name_parts = data['full_name'].strip().split()
  first_name = name_parts[0]
  last_name = ' '.join(name_parts[1:])
  with transaction.atomic():
   collector = User.objects.create_user(
    username=data['email'], email=data['email'], password=data['password'],
    first_name=first_name, last_name=last_name, role='COLLECTOR',
    phone=data['phone'],
    is_supervisor=False, is_active=data['is_active'],
    must_change_password=True,
   )
   CollectorLoanPermission.objects.get_or_create(collector=collector, defaults={
    'can_view_applications': False, 'can_review_applications': False, 'can_edit_applications': False,
    'can_approve_applications': False, 'can_reject_applications': False, 'can_modify_terms': False,
    'can_activate_loans': False, 'can_verify_payments': False,
   })
   AuditLog.objects.create(actor=request.user, action='COLLECTOR_ACCESS_PERMISSIONS_UPDATED',
    entity='CollectorLoanPermission', entity_id=str(CollectorLoanPermission.objects.get(collector=collector).pk),
    details={'collector_id': collector.pk, **{key: False for key in COLLECTOR_PERMISSION_LABELS}})
   AuditLog.objects.create(
    actor=request.user, action='COLLECTOR_CREATED', entity='User', entity_id=collector.pk,
    details={'public_id': collector.public_id, 'email': collector.email,
             'group_id': None,
             'is_active': collector.is_active},
   )
  messages.success(request, f'Collector account created successfully. Collector ID: {collector.public_id}.')
  return redirect('collectors')
 collectors_qs = User.objects.filter(role='COLLECTOR').prefetch_related('collector_groups').order_by('id')
 for collector in collectors_qs:
  CollectorLoanPermission.objects.get_or_create(collector=collector)
  state = _collector_permission_state(collector)
  collector.permission_items = [{'key': key, 'label': label, 'enabled': state[key]} for key, label in COLLECTOR_PERMISSION_LABELS.items()]
 return render(request, 'admin/collectors.html', {
  'collectors': collectors_qs, 'collector_form': form,
  'groups': CollectorGroup.objects.all().order_by('name'),
  'permission_labels': COLLECTOR_PERMISSION_LABELS,
  'permission_states': {c.pk: _collector_permission_state(c) for c in collectors_qs},
 })

@role_required('COLLECTOR')
def super_collector_management(request):
 if not request.user.is_supervisor:
  return HttpResponseForbidden('Team management access is required.')
 groups = request.user.collector_groups.all().prefetch_related('members').order_by('name')
 if request.method == 'POST':
  action = request.POST.get('action', '').strip()
  group = get_object_or_404(groups, pk=request.POST.get('group_id'))
  collector = get_object_or_404(User, pk=request.POST.get('collector_id'), role='COLLECTOR')
  if collector.pk == request.user.pk or collector.is_supervisor:
   return HttpResponseForbidden('Team managers cannot manage their own account or another team manager account.')
  if action == 'add_member':
   group.members.add(collector)
   AuditLog.objects.create(actor=request.user, action='SUPER_COLLECTOR_MEMBER_ADDED', entity='User', entity_id=collector.pk, details={'group_id': group.pk, 'group_name': group.name})
   messages.success(request, f'{collector.public_id} added to {group.name}.')
  elif action == 'remove_member':
   if not group.members.filter(pk=collector.pk).exists():
    return HttpResponseForbidden('This Collector is not in your managed group.')
   group.members.remove(collector)
   AuditLog.objects.create(actor=request.user, action='SUPER_COLLECTOR_MEMBER_REMOVED', entity='User', entity_id=collector.pk, details={'group_id': group.pk, 'group_name': group.name})
   messages.success(request, f'{collector.public_id} removed from {group.name}.')
  else:
   return HttpResponseForbidden('Invalid group management action.')
  return redirect('super_collector_management')
 managed_ids = _collector_team_ids(request.user) - {request.user.pk}
 collectors_qs = User.objects.filter(role='COLLECTOR', pk__in=managed_ids).prefetch_related('collector_groups').order_by('first_name','last_name','id')
 for collector in collectors_qs:
  state = _collector_permission_state(collector)
  collector.permission_items = [{'key': key, 'label': label, 'enabled': state[key]} for key, label in COLLECTOR_PERMISSION_LABELS.items()]
 activity = AuditLog.objects.filter(entity='User', entity_id__in=[str(x) for x in managed_ids]).select_related('actor')[:30]
 available_collectors = User.objects.filter(role='COLLECTOR', is_supervisor=False, is_active=True).exclude(pk=request.user.pk).order_by('first_name','last_name')
 return render(request, 'super_collector/management.html', {
  'groups': groups, 'collectors': collectors_qs, 'available_collectors': available_collectors,
  'activity': activity,
 })


@role_required('COLLECTOR')
def super_collector_member_status(request, pk):
 if not request.user.is_supervisor:
  return HttpResponseForbidden('Team management access is required.')
 if request.method != 'POST':
  return HttpResponseNotAllowed(['POST'])
 collector = get_object_or_404(User, pk=pk, role='COLLECTOR', is_supervisor=False)
 if collector.pk not in (_collector_team_ids(request.user) - {request.user.pk}):
  return HttpResponseForbidden('This Collector is outside your managed groups.')
 activate = request.POST.get('active') == 'yes'
 collector.is_active = activate
 collector.save(update_fields=['is_active'])
 AuditLog.objects.create(actor=request.user, action='SUPER_COLLECTOR_ACCOUNT_STATUS_CHANGED', entity='User', entity_id=collector.pk, details={'is_active': activate})
 messages.success(request, f'{collector.public_id} account ' + ('activated.' if activate else 'deactivated.'))
 return redirect('super_collector_management')


@role_required('ADMIN')
def super_collector_member_permissions(request, pk):
    # Compatibility endpoint: all permission changes are now Admin-controlled.
    return collector_permissions(request, pk)


@role_required('ADMIN')
def collector_account_status(request, pk):
 if request.method != 'POST':
  return HttpResponseForbidden('POST required.')
 collector = get_object_or_404(User, pk=pk, role='COLLECTOR')
 activate = request.POST.get('active') == 'yes'
 collector.is_active = activate
 collector.save(update_fields=['is_active'])
 AuditLog.objects.create(actor=request.user, action='COLLECTOR_ACCOUNT_STATUS_CHANGED', entity='User', entity_id=collector.pk, details={'is_active': activate})
 messages.success(request, f'{collector.public_id} account ' + ('activated.' if activate else 'deactivated.'))
 return redirect('collectors')
@role_required('ADMIN')
def collector_permissions(request, pk):
 if request.method != 'POST':
  return HttpResponseNotAllowed(['POST'])
 collector = get_object_or_404(User, pk=pk, role='COLLECTOR')
 permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=collector, defaults={
  'can_view_applications': False, 'can_review_applications': False, 'can_edit_applications': False,
  'can_approve_applications': False, 'can_reject_applications': False, 'can_modify_terms': False,
  'can_activate_loans': False, 'can_verify_payments': False,
 })
 fields = list(COLLECTOR_PERMISSION_LABELS)
 state = {field: request.POST.get(field) == 'on' for field in fields}
 for field in ('can_view_applications','can_review_applications','can_edit_applications',
               'can_approve_applications','can_reject_applications','can_modify_terms',
               'can_activate_loans','can_verify_payments'):
  setattr(permissions, field, state[field])
 permissions.updated_by = request.user
 permissions.save()
 AuditLog.objects.create(actor=request.user, action='COLLECTOR_ACCESS_PERMISSIONS_UPDATED',
  entity='CollectorLoanPermission', entity_id=permissions.pk,
  details={'collector_id': collector.pk, 'collector_public_id': collector.public_id, **state})
 messages.success(request, f'Permissions updated for {collector.get_full_name() or collector.username}.')
 return redirect('collectors')

@role_required('ADMIN')
def payment_audit(request, pk):
    """Admin-only immutable event timeline for one payment transaction."""
    payment = get_object_or_404(
        Payment.objects.select_related('customer', 'loan', 'recorded_by', 'verified_by')
        .prefetch_related('allocations__installment'), pk=pk
    )
    events = AuditLog.objects.filter(entity='Payment', entity_id=str(payment.pk)).select_related('actor').order_by('created_at', 'pk')
    allocated_total = payment.allocations.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    from .financial_ledger import build_loan_ledger
    current_split = build_loan_ledger(payment.loan)['payment_splits'].get(payment.pk, {})
    return render(request, 'admin/payment_audit.html', {
        'payment': payment,
        'events': events,
        'allocations': payment.allocations.select_related('installment').order_by('installment__number'),
        'allocated_total': allocated_total,
        'financial_split': current_split,
        'unallocated_amount': max(Decimal('0.00'), payment.amount - allocated_total),
    })


@role_required('ADMIN','COLLECTOR')
@_collector_permission_required('can_view_payments')
def payments(request):
 if request.user.role == 'ADMIN':
  qs = Payment.objects.all()
  can_verify = True
 else:
  if not _collector_can(request.user, 'can_view_payments'):
   return HttpResponseForbidden('Admin has not granted payment-view permission.')
  qs = _collector_payment_queryset(request.user)
  can_verify = _collector_can(request.user, 'can_verify_payments')

 q = request.GET.get('q', '').strip()[:120]
 status_filter = request.GET.get('status', '').strip().upper()
 method_filter = request.GET.get('method', '').strip().upper()
 date_from = parse_date(request.GET.get('date_from', ''))
 date_to = parse_date(request.GET.get('date_to', ''))
 if q:
  search_filter = (
   Q(customer__first_name__icontains=q) | Q(customer__last_name__icontains=q) |
   Q(customer__email__icontains=q) | Q(customer__public_id__icontains=q) |
   Q(reference__icontains=q)
  )
  if q.upper().startswith('LN') and q[2:].isdigit():
   search_filter |= Q(loan_id=int(q[2:])) | Q(loan__application_id=int(q[2:]))
  if q.upper().startswith('PAY') and q[3:].isdigit():
   search_filter |= Q(pk=int(q[3:]))
  elif q.isdigit():
   search_filter |= Q(pk=int(q))
  qs = qs.filter(search_filter)
 if status_filter in {choice[0] for choice in Payment.STATUS}:
  qs = qs.filter(status=status_filter)
 if method_filter in {'CASH','UPI','BANK','OTHER'}:
  qs = qs.filter(method=method_filter)
 if date_from:
  qs = qs.filter(created_at__date__gte=date_from)
 if date_to:
  qs = qs.filter(created_at__date__lte=date_to)
 qs = qs.select_related('customer','loan','receiving_collector','recorded_by','verified_by').order_by('-created_at','-pk')
 can_adjust_amount = request.user.role == 'ADMIN'
 page_obj, querystring = _paginate_queryset(request, qs, 30)
 return render(request,'admin/payments.html',{
  'payments':page_obj.object_list, 'page_obj':page_obj, 'pagination_query':querystring,
  'q':q, 'status_filter':status_filter, 'method_filter':method_filter,
  'date_from':request.GET.get('date_from',''), 'date_to':request.GET.get('date_to',''),
  'status_choices':Payment.STATUS,
  'can_verify_payments':can_verify,'can_adjust_payment_amount':can_adjust_amount,
  'is_collector':request.user.role == 'COLLECTOR',
  'today': timezone.localdate(),
})



@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def change_payment_amount(request, pk):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if request.user.role == 'ADMIN':
        allowed = True
        payment_qs = Payment.objects.select_for_update().select_related('loan')
    else:
        allowed = False
        payment_qs = Payment.objects.none()
    if not allowed:
        return HttpResponseForbidden('Payment amount corrections are restricted to Admin.')
    payment = get_object_or_404(payment_qs, pk=pk)
    if payment.status != 'PENDING':
        messages.error(request, 'Only Verification Pending payments can have their amount corrected.')
        return redirect('payments')
    reason = (request.POST.get('reason') or '').strip()
    if len(reason) < 5:
        messages.error(request, 'Enter a correction reason of at least 5 characters.')
        return redirect('payments')
    try:
        new_amount = Decimal(request.POST.get('new_amount', '').strip()).quantize(Decimal('0.01'))
    except Exception:
        messages.error(request, 'Enter a valid corrected amount.')
        return redirect('payments')
    if not new_amount.is_finite() or new_amount <= 0 or new_amount > payment.loan.balance:
        messages.error(request, f'Corrected amount must be greater than ₹0 and not exceed current outstanding balance ₹{payment.loan.balance:.2f}.')
        return redirect('payments')
    old_amount = payment.amount
    if new_amount == old_amount:
        messages.info(request, 'The corrected amount is the same as the existing amount; no change was made.')
        return redirect('payments')
    Payment.objects.filter(pk=payment.pk, status='PENDING').update(amount=new_amount)
    AuditLog.objects.create(actor=request.user, action='PAYMENT_AMOUNT_CORRECTED', entity='Payment', entity_id=payment.pk,
        details={'payment_id': payment.payment_id, 'old_amount': str(old_amount), 'new_amount': str(new_amount), 'reason': reason,
                 'loan_id': payment.loan_id, 'customer_id': payment.customer_id, 'status': 'PENDING',
                 'actor_role': request.user.role, 'corrected_at': timezone.now().isoformat()})
    Notification.objects.create(user=payment.customer, title='Payment amount corrected',
        message=f'Payment {payment.payment_id} amount was corrected from ₹{old_amount:.2f} to ₹{new_amount:.2f}. Reason: {reason}')
    messages.success(request, f'Payment {payment.payment_id} amount corrected and audit logged.')
    return redirect('payments')


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def verify_payment(request, pk):
 if request.method != 'POST':
  return HttpResponseNotAllowed(['POST'])
 payment_qs = Payment.objects.select_for_update().select_related('loan')
 if request.user.role == 'COLLECTOR':
  if not _collector_can(request.user, 'can_verify_payments'):
   return HttpResponseForbidden('Your account is not authorized to verify payments.')
  payment_qs = payment_qs.filter(pk__in=_collector_payment_queryset(request.user).values('pk'))
 payment = get_object_or_404(payment_qs, pk=pk)
 loan = Loan.objects.select_for_update().get(pk=payment.loan_id)
 if payment.status != 'PENDING':
  messages.info(request, 'This payment has already been processed.')
  return redirect('payments')
 decision = request.POST.get('decision', '').strip().lower()
 note = (request.POST.get('note') or '').strip()
 if decision == 'verify':
  received_date = parse_date((request.POST.get('received_date') or '').strip()) or timezone.localdate()
  if received_date > timezone.localdate() or received_date < loan.start_date:
   messages.error(request, 'Enter a valid received date between the loan start date and today.')
   return redirect('payments')
  latest_ledger_snapshot = AuditLog.objects.filter(
   entity='Loan', entity_id=str(loan.pk), action='LOAN_FINANCIAL_LEDGER_SNAPSHOT'
  ).order_by('-created_at', '-pk').first()
  if latest_ledger_snapshot and isinstance(latest_ledger_snapshot.details, dict):
   prior_dates = [parse_date(row.get('received_date', '')) for row in (latest_ledger_snapshot.details.get('payments', {}) or {}).values() if isinstance(row, dict)]
   prior_dates = [value for value in prior_dates if value]
   if prior_dates and received_date < max(prior_dates):
    messages.error(request, 'Verify this loan’s payments in actual received-date order. This date is earlier than a previously reconciled payment; contact Admin for a ledger reconciliation.')
    return redirect('payments')
  from .financial_ledger import build_loan_ledger
  bank_date_balance = build_loan_ledger(loan, as_of=received_date)['current_outstanding']
  if payment.amount > bank_date_balance:
   messages.error(request, f'This payment exceeds the outstanding balance on the bank-received date (₹{bank_date_balance:.2f}). Resolve the discrepancy before verification.')
   return redirect('payments')
  payment.status = 'VERIFIED'
  payment.verified_by = request.user
  payment.verified_at = timezone.now()
  payment.notes = (payment.notes + f'\nBANK_RECEIVED_DATE:{received_date.isoformat()}').strip()
  payment.save(update_fields=['status', 'verified_by', 'verified_at', 'notes'])
  try:
   allocate_payment(payment)
   from .services import update_weekly_collection_notifications
   from .financial_ledger import payment_received_date
   update_weekly_collection_notifications(loan, payment_received_date(payment))
  except ValidationError as exc:
   transaction.set_rollback(True)
   messages.error(request, 'Payment could not be allocated: ' + '; '.join(exc.messages))
   return redirect('payments')
 elif decision == 'reject':
  if len(note) < 3:
   messages.error(request, 'Enter a rejection reason of at least 3 characters.')
   return redirect('payments')
  payment.status = 'REJECTED'
  payment.verified_by = request.user
  payment.verified_at = timezone.now()
  payment.notes = (payment.notes + '\nRejection reason: ' + note).strip()
  payment.save(update_fields=['status', 'verified_by', 'verified_at', 'notes'])
 else:
  messages.error(request, 'Choose a valid payment decision.')
  return redirect('payments')
 AuditLog.objects.create(actor=request.user, action=f'PAYMENT_{payment.status}', entity='Payment', entity_id=payment.pk,
                         details={'payment_id': payment.payment_id, 'previous_status': 'PENDING', 'new_status': payment.status,
                                  'amount': str(payment.amount), 'loan_id': loan.pk, 'customer_id': payment.customer_id,
                                  'reason': note if decision == 'reject' else '', 'verified_by_role': request.user.role,
                                  'verified_at': payment.verified_at.isoformat() if payment.verified_at else '',
                                  'allocation_total': str(payment.allocations.aggregate(v=Sum('amount'))['v'] or Decimal('0.00'))})
 if payment.status == 'VERIFIED':
  repayment_status = sync_loan_repayment_status(loan)
  final_installment = loan.installments.filter(is_current=True).order_by('-due_date', '-number').first()
  if final_installment and final_installment.due_date <= timezone.localdate() and loan.status == 'ACTIVE':
   remaining_principal = _customer_loan_payment_summary(loan)['principal_remaining']
   if remaining_principal > 0 and not AuditLog.objects.filter(
    entity='Loan', entity_id=str(loan.pk), action='LOAN_BECAME_OVERDUE'
   ).exists():
    overdue_message = (
     f'Loan {loan.display_loan_id} reached its final scheduled week after verified payment '
     f'{payment.payment_id}; remaining principal is ₹{remaining_principal:.2f}.'
    )
    recipients = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
    if loan.assigned_collector_id:
     recipients.add(loan.assigned_collector_id)
    for recipient_id in recipients:
     Notification.objects.create(user_id=recipient_id, title='Loan became overdue', message=overdue_message)
    AuditLog.objects.create(
     actor=request.user, action='LOAN_BECAME_OVERDUE', entity='Loan', entity_id=str(loan.pk),
     details={'loan_number': loan.display_loan_id, 'remaining_principal': str(remaining_principal),
              'trigger_payment': payment.payment_id, 'maturity_date': final_installment.due_date.isoformat()}
    )
  if repayment_status == 'COMPLETED':
   close_review_message = f'Loan {loan.display_loan_id} has reached zero contract balance after verified payment {payment.payment_id}. Please review and close the loan account.'
   admin_ids = set(User.objects.filter(role='ADMIN', is_active=True).values_list('pk', flat=True))
   if loan.assigned_collector_id:
    admin_ids.add(loan.assigned_collector_id)
   for recipient_id in admin_ids:
    Notification.objects.create(user_id=recipient_id, title='Loan ready for closure review', message=close_review_message)
 Notification.objects.create(user=payment.customer, title='Payment ' + payment.get_status_display(),
                             message=f'Payment {payment.payment_id} for ₹{payment.amount:.2f} was {payment.get_status_display().lower()}.' + (f' Reason: {note}' if decision == 'reject' else ''))
 for recipient_id in {payment.recorded_by_id, payment.receiving_collector_id}:
  if recipient_id and recipient_id != request.user.pk:
   Notification.objects.create(user_id=recipient_id, title='Payment ' + payment.get_status_display(),
    message=f'Payment {payment.payment_id} for ₹{payment.amount:.2f} was {payment.get_status_display().lower()} by {request.user.get_full_name() or request.user.username}.')
 messages.success(request, 'Payment decision saved.')
 return redirect('payments')




@login_required


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def modify_active_loan(request, pk):
    """Change contract terms while preserving all allocated payment/installment history."""
    return_to_application = request.POST.get('return_to') == 'application_detail'
    def return_after_edit():
        if return_to_application:
            linked = Loan.objects.filter(pk=pk).values_list('application_id', flat=True).first()
            if linked:
                return redirect('application_detail', pk=linked)
        return redirect('loan_statement', pk=pk)
    if request.method != 'POST':
        return return_after_edit()
    loan = get_object_or_404(Loan.objects.select_for_update().select_related('customer','assigned_collector'), pk=pk)
    if loan.status == 'CLOSED' or loan.balance <= 0:
        messages.error(request, 'Fully repaid or closed loans are read-only. Their contract terms cannot be changed.')
        return return_after_edit()
    if request.user.role == 'COLLECTOR':
        if not _collector_can(request.user, 'can_modify_terms'):
            return HttpResponseForbidden('Admin has not granted you permission to modify loan terms.')
        # Admin-granted permission applies to the Collector's own accounts and
        # any Collector accounts sharing one of their assigned groups.
        allowed_ids = _collector_loan_edit_scope_ids(request.user)
        if loan.assigned_collector_id not in allowed_ids:
            return HttpResponseForbidden('This loan is outside your assigned accounts.')
    form = LoanModificationForm(request.POST, loan=loan)
    if not form.is_valid():
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, f'{field}: {error}')
        return return_after_edit()

    data = form.cleaned_data
    old_version = loan.current_schedule_version
    new_version = old_version + 1
    old_rows = list(Installment.objects.select_for_update().filter(
        loan=loan, is_current=True
    ).prefetch_related('allocations__payment').order_by('due_date', 'number'))
    before_schedule = [{
        'installment_id': row.pk, 'number': row.number, 'due_date': str(row.due_date),
        'scheduled_amount': str(row.scheduled_amount),
        'principal_component': str(row.principal_component),
        'interest_component': str(row.interest_component),
        'paid': str(row.paid), 'outstanding': str(row.outstanding),
        'allocations': [{
            'payment_id': a.payment_id, 'amount': str(a.amount)
        } for a in row.allocations.all()]
    } for row in old_rows]

    verified_payments = list(loan.payments.select_for_update().filter(
        status='VERIFIED'
    ).order_by('created_at', 'pk'))
    verified_total = sum((payment.amount for payment in verified_payments), Decimal('0.00'))
    # Determine the effective week before retiring the schedule. The principal
    # balance is taken from the reconciled ledger, not reset to the original loan.
    interval = 7 if data['frequency'] == 'WEEKLY' else 30
    cursor = form.first_due_date or (data['start_date'] + timedelta(days=interval))
    # Do not revise a week that has already passed or has a verified receipt.
    # The new rate begins at the next still-future, not-yet-paid installment.
    from .financial_ledger import payment_received_date
    today = timezone.localdate()
    received_week_numbers = {
        max(1, ((payment_received_date(payment) - loan.start_date).days // interval) + 1)
        for payment in verified_payments
    }
    while cursor < today or max(1, ((cursor - loan.start_date).days // interval) + 1) in received_week_numbers:
        cursor += timedelta(days=interval)
    first_new_week_number = max(1, ((cursor - loan.start_date).days // interval) + 1)
    remaining_periods = int(data['duration']) - first_new_week_number + 1
    if remaining_periods < 1:
        messages.error(request, 'The revised duration must include the next unpaid week.')
        return return_after_edit()

    from .financial_ledger import build_loan_ledger, record_loan_ledger_snapshot
    ledger_before_revision = build_loan_ledger(loan, as_of=timezone.localdate())
    principal_remaining_at_revision = ledger_before_revision['principal_remaining']
    # Keep the original interest charged for all weeks before the effective
    # revision date. Only the remaining weeks receive the newly entered rate.
    historical_rows = loan.installments.filter(due_date__lt=cursor).order_by('due_date', 'schedule_version', 'pk')
    historical_interest_by_date = {}
    for historical_row in historical_rows:
        historical_interest_by_date.setdefault(historical_row.due_date, historical_row.interest_component)
    historical_interest_total = sum(historical_interest_by_date.values(), Decimal('0.00'))
    revised_weekly_interest = data['weekly_interest_amount'].quantize(Decimal('0.01'))
    revised_future_interest = (revised_weekly_interest * remaining_periods).quantize(Decimal('0.01'))
    revised_total_interest = (historical_interest_total + revised_future_interest).quantize(Decimal('0.01'))
    contract_principal = loan.principal if verified_payments else data['principal']
    revised_total_payable = (contract_principal + revised_total_interest).quantize(Decimal('0.01'))
    if revised_total_payable < verified_total:
        messages.error(request, 'Revised total payable cannot be lower than the total verified payments received.')
        return return_after_edit()

    # Freeze the old contract's verified payment splits before switching the
    # active schedule version; earlier transactions must not be reinterpreted.
    record_loan_ledger_snapshot(loan, actor=request.user)
    Installment.objects.filter(loan=loan, is_current=True).update(is_current=False)

    # Rebuild only the remaining weeks. Principal already repaid is not added
    # back: the remaining principal is spread over the remaining contract weeks.
    principal_parts = build_installment_amounts(principal_remaining_at_revision, remaining_periods)
    new_rows = []
    for index, principal_component in enumerate(principal_parts):
        interest_component = revised_weekly_interest
        amount = (principal_component + interest_component).quantize(Decimal('0.01'))
        row = Installment.objects.create(
            loan=loan, number=first_new_week_number + index, schedule_version=new_version,
            is_current=True, due_date=cursor, scheduled_amount=amount,
            principal_component=principal_component,
            interest_component=interest_component
        )
        new_rows.append(row)
        cursor += timedelta(days=interval)

    # Do not reallocate historical verified payments to the revised schedule.
    # Old PaymentAllocation rows remain attached to their original immutable
    # installment versions; new payments allocate only against the new version.
    allocation_audit = []

    before = {
        'principal': str(loan.principal), 'total_interest': str(loan.total_interest),
        'total_payable': str(loan.total_payable), 'annual_rate': str(loan.annual_rate),
        'interest_method': loan.interest_method, 'start_date': str(loan.start_date),
        'duration': loan.duration, 'frequency': loan.frequency,
        'schedule_version': old_version, 'schedule': before_schedule,
    }
    revised_status = loan.status
    if revised_total_payable > verified_total and loan.status in ('COMPLETED', 'CLOSED'):
        revised_status = 'ACTIVE'
    elif revised_total_payable <= verified_total:
        revised_status = 'COMPLETED'
    Loan.objects.filter(pk=loan.pk).update(
        principal=contract_principal, total_interest=revised_total_interest,
        total_payable=revised_total_payable,
        interest_method=data['interest_method'],
        # Keep the original loan start date as the permanent week-number anchor.
        # Revised terms take effect from the separately selected first_due_date.
        duration=data['duration'], frequency=data['frequency'],
        current_schedule_version=new_version, status=revised_status
    )
    loan.refresh_from_db()
    record_loan_ledger_snapshot(loan, actor=request.user)
    after_schedule = [{
        'installment_id': row.pk, 'number': row.number, 'due_date': str(row.due_date),
        'scheduled_amount': str(row.scheduled_amount),
        'principal_component': str(row.principal_component),
        'interest_component': str(row.interest_component),
        'paid': str(row.paid), 'outstanding': str(row.outstanding)
    } for row in new_rows]
    if loan.application_id:
        next_live = next((row for row in new_rows if row.outstanding > 0), None)
        LoanApplication.objects.filter(pk=loan.application_id).update(
            proposed_amount=loan.principal, proposed_duration=loan.duration,
            proposed_frequency=loan.frequency,
            proposed_installment_amount=(next_live.scheduled_amount if next_live else data['installment_amount']),
            proposed_interest_rate=revised_weekly_interest,
        )
    after = {
        'principal': str(loan.principal), 'total_interest': str(loan.total_interest),
        'total_payable': str(loan.total_payable), 'annual_rate': str(loan.annual_rate),
        'interest_method': loan.interest_method, 'start_date': str(loan.start_date),
        'duration': loan.duration, 'frequency': loan.frequency,
        'schedule_version': new_version, 'schedule': after_schedule,
    }
    AuditLog.objects.create(
        actor=request.user, action='ACTIVE_LOAN_TERMS_MODIFIED',
        entity='Loan', entity_id=loan.pk,
        details={
            'before': before, 'after': after, 'payment_reallocations': allocation_audit,
            'verified_payment_total': str(verified_total),
            'historical_allocations_reassigned': False,
            'old_schedule_retained': True, 'payment_transactions_unchanged': True,
            'actor_role': request.user.role, 'application_id': loan.application_id,
            'scope': ('assigned_groups' if request.user.role == 'COLLECTOR' and request.user.is_supervisor else 'assigned_collector' if request.user.role == 'COLLECTOR' else 'admin'),
        }
    )
    Notification.objects.create(
        user=loan.customer, title='Loan repayment plan updated',
        message=f'Your loan {loan.display_loan_id} repayment terms have been updated. Previous payment transactions remain unchanged and verified payments have been reallocated to schedule version {new_version}.'
    )
    messages.success(request, f'Loan terms updated. New schedule version {new_version} created; previous schedule and payment transaction history retained.')
    return return_after_edit()


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
@require_POST
def close_active_loan(request, pk):
    """Close collections on a loan without deleting or rewriting its ledger."""
    loan = get_object_or_404(
        Loan.objects.select_for_update().select_related('customer', 'assigned_collector'), pk=pk
    )
    if request.user.role == 'COLLECTOR':
        if not _collector_can(request.user, 'can_modify_terms'):
            return HttpResponseForbidden('Admin has not granted you permission to close loans.')
        if loan.assigned_collector_id not in _collector_loan_edit_scope_ids(request.user):
            return HttpResponseForbidden('This loan is outside your assigned accounts.')
    reason = (request.POST.get('reason') or '').strip()
    if len(reason) < 5:
        messages.error(request, 'Enter a closure reason of at least 5 characters.')
        return redirect('loan_statement', pk=pk)
    if loan.status == 'CLOSED':
        messages.info(request, 'This loan is already closed.')
        return redirect('loan_statement', pk=pk)
    if loan.status not in ('ACTIVE', 'SUSPENDED', 'COMPLETED'):
        messages.error(request, 'This loan cannot be closed from its current status.')
        return redirect('loan_statement', pk=pk)
    if loan.balance > 0:
        messages.error(request, 'A loan can be closed only after remaining principal and accrued interest are fully paid.')
        return redirect('loan_statement', pk=pk)

    before_status = loan.status
    outstanding = loan.balance
    loan.status = 'CLOSED'
    loan.save(update_fields=['status'])
    if loan.application_id:
        LoanApplication.objects.filter(pk=loan.application_id).update(status='CLOSED')
    AuditLog.objects.create(
        actor=request.user, action='LOAN_CLOSED', entity='Loan', entity_id=str(loan.pk),
        details={
            'previous_status': before_status, 'new_status': 'CLOSED',
            'reason': reason, 'principal': str(loan.principal),
            'total_payable': str(loan.total_payable),
            'verified_paid': str(loan.paid_amount),
            'remaining_balance_at_closure': str(outstanding),
            'ledger_preserved': True,
        },
    )
    Notification.objects.create(
        user=loan.customer, title='Loan account closed',
        message=(f'Loan {loan.display_loan_id} has been closed by UPAY BICARES. '
                 'No further installment collection requests will be accepted for this loan. '
                 + (f'The recorded balance at closure is ₹{outstanding:.2f}. ' if outstanding > 0 else '')
                 + 'Contact the administration team if you need clarification.'),
    )
    messages.success(request, f'Loan {loan.display_loan_id} closed. Its payment and installment history has been preserved.')
    if loan.application_id and request.POST.get('return_to') == 'application_detail':
        return redirect('application_detail', pk=loan.application_id)
    return redirect('loan_statement', pk=pk)


def loan_statement(request, pk):
    """Display a loan statement to its owner or authorized management staff."""
    loan = get_object_or_404(Loan.objects.select_related('customer', 'assigned_collector').prefetch_related(
        'installments__allocations__payment', 'payments__allocations__installment'
    ), pk=pk)
    if request.user.role == 'CUSTOMER':
        allowed = False  # V12.9: customer portal exposes Pay Now, not the internal loan statement.
    elif request.user.role == 'COLLECTOR':
        allowed = loan.assigned_collector_id in (_collector_loan_edit_scope_ids(request.user) if _collector_can(request.user, 'can_modify_terms') else _collector_team_ids(request.user))
    else:
        allowed = request.user.role == 'ADMIN'
    if not allowed:
        return HttpResponseForbidden('You do not have access to this loan statement.')
    payments_qs = loan.payments.select_related('recorded_by', 'verified_by', 'receiving_collector').prefetch_related('allocations__installment').order_by('-created_at')
    payments_list = list(payments_qs)
    from .financial_ledger import build_loan_ledger, payment_received_date
    from types import SimpleNamespace
    statement_ledger = build_loan_ledger(loan, as_of=timezone.localdate())
    # The statement's week status follows the actual received week, not legacy FIFO
    # installment allocations. A catch-up payment is recorded in its receipt week.
    received_by_week = {}
    for verified_payment in statement_ledger['payments']:
        received = payment_received_date(verified_payment)
        step_days = 7 if loan.frequency == 'WEEKLY' else 30
        week_number = max(1, ((received - loan.start_date).days // step_days) + 1)
        received_by_week[week_number] = received_by_week.get(week_number, Decimal('0.00')) + verified_payment.amount
    current_schedule_rows = list(loan.installments.filter(is_current=True, scheduled_amount__gt=0).order_by('due_date', 'number'))
    schedule_rows = list(current_schedule_rows)
    if current_schedule_rows:
        effective_date = current_schedule_rows[0].due_date
        historical_rows = loan.installments.filter(
            is_current=False, due_date__lt=effective_date, scheduled_amount__gt=0
        ).order_by('due_date', 'schedule_version', 'pk')
        first_version_by_date = {}
        for historical_row in historical_rows:
            first_version_by_date.setdefault(historical_row.due_date, historical_row)
        schedule_rows = sorted(
            list(first_version_by_date.values()) + current_schedule_rows,
            key=lambda row: (row.due_date, row.number)
        )
    installments = []
    for schedule_row in schedule_rows:
        schedule_week_number = max(1, ((schedule_row.due_date - loan.start_date).days // (7 if loan.frequency == 'WEEKLY' else 30)) + 1)
        actual_paid = received_by_week.get(schedule_week_number, Decimal('0.00'))
        outstanding = max(Decimal('0.00'), schedule_row.scheduled_amount - actual_paid)
        if actual_paid >= schedule_row.scheduled_amount:
            state = 'Paid'
        elif actual_paid > 0:
            state = 'Partial Paid'
        elif schedule_row.due_date < timezone.localdate():
            state = 'Overdue'
        elif schedule_row.due_date == timezone.localdate():
            state = 'Due'
        else:
            state = 'Upcoming'
        installments.append(SimpleNamespace(number=schedule_week_number, due_date=schedule_row.due_date,
            scheduled_amount=schedule_row.scheduled_amount, paid=actual_paid, outstanding=outstanding, status=state))
    for payment in payments_list:
        payment.financial_split = statement_ledger['payment_splits'].get(payment.pk, {})
        payment.bank_received_date = payment.financial_split.get('received_date') or (payment.verified_at.date().isoformat() if payment.verified_at else payment.created_at.date().isoformat())
        received_day = parse_date(payment.bank_received_date) or timezone.localdate()
        step_days = 7 if loan.frequency == 'WEEKLY' else 30
        payment.received_week = max(1, ((received_day - loan.start_date).days // step_days) + 1)
    context = {
        'loan': loan, 'installments': installments,
        'can_modify_loan': (loan.status != 'CLOSED' and loan.balance > 0 and (request.user.role == 'ADMIN' or (request.user.role == 'COLLECTOR' and _collector_can(request.user, 'can_modify_terms') and loan.assigned_collector_id in _collector_loan_edit_scope_ids(request.user)))),
        'loan_edit_form': LoanModificationForm(loan=loan) if (loan.status != 'CLOSED' and (request.user.role == 'ADMIN' or (request.user.role == 'COLLECTOR' and _collector_can(request.user, 'can_modify_terms') and loan.assigned_collector_id in _collector_loan_edit_scope_ids(request.user)))) else None,
        'can_close_loan': (loan.status in ('ACTIVE','SUSPENDED','COMPLETED') and loan.balance <= 0 and (request.user.role == 'ADMIN' or (request.user.role == 'COLLECTOR' and _collector_can(request.user, 'can_modify_terms') and loan.assigned_collector_id in _collector_loan_edit_scope_ids(request.user)))),
        'effective_loan_status': 'Closed' if loan.status == 'CLOSED' else ('Fully Repaid' if loan.balance <= 0 else loan.get_status_display()), 'statement_payments': payments_list,
        'pending_total': sum((p.amount for p in payments_list if p.status == 'PENDING'), Decimal('0.00')) ,
        'verified_total': loan.paid_amount, 'outstanding_total': loan.balance,
        'principal_remaining': statement_ledger['principal_remaining'], 'interest_due': statement_ledger['interest_due'],
        'schedule_revision_history': AuditLog.objects.filter(
            entity='Loan', entity_id=str(loan.pk), action='ACTIVE_LOAN_TERMS_MODIFIED'
        ).select_related('actor').order_by('-created_at')[:20],
        'generated_at': timezone.localtime(timezone.now()),
    }
    if request.GET.get('format') == 'pdf':
        return _loan_statement_pdf(request, context)
    return render(request, 'customer/loan_statement.html', context)


def _loan_statement_pdf(request, context):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
        from xml.sax.saxutils import escape
    except ImportError:
        return HttpResponse('PDF statement support is not installed. Install reportlab.', status=503)
    loan = context['loan']
    company = CompanySettings.objects.first()
    company_name = company.company_name if company else 'UPAY BICARES PVT LTD'
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=15*mm, leftMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='UPAYTitle', parent=styles['Title'], textColor=colors.HexColor('#0C2E59'), spaceAfter=5*mm))
    customer_name = loan.customer.get_full_name().strip() or loan.customer.username
    story = [Paragraph(escape(company_name), styles['Heading2']), Paragraph('LOAN ACCOUNT STATEMENT', styles['UPAYTitle']),
        Paragraph(f'Customer: {escape(customer_name)} &nbsp;&nbsp; Customer ID: {escape(loan.customer.public_id or "—")}', styles['BodyText']),
        Paragraph(f'Loan: {loan.display_loan_id} &nbsp;&nbsp; Generated: {context["generated_at"].strftime("%d %b %Y %I:%M %p")}', styles['BodyText']), Spacer(1, 5*mm)]
    summary = [['Principal', 'Total interest', 'Total payable', 'Verified paid', 'Outstanding'],
        [f'INR {loan.principal:,.2f}', f'INR {loan.total_interest:,.2f}', f'INR {loan.total_payable:,.2f}', f'INR {context["verified_total"]:,.2f}', f'INR {context["outstanding_total"]:,.2f}']]
    table = Table(summary, colWidths=[34*mm]*5, repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),7),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#dbe3ec')),('PADDING',(0,0),(-1,-1),6)]))
    story += [table, Spacer(1, 6*mm), Paragraph('Repayment schedule', styles['Heading2'])]
    rows = [['EMI', 'Due date', 'Scheduled', 'Paid', 'Outstanding', 'Status']]
    for inst in context['installments']:
        rows.append([str(inst.number), inst.due_date.strftime('%d %b %Y'), f'{inst.scheduled_amount:,.2f}', f'{inst.paid:,.2f}', f'{inst.outstanding:,.2f}', inst.status])
    if len(rows) == 1: rows.append(['—','—','—','—','—','No schedule'])
    sched = Table(rows, colWidths=[12*mm, 28*mm, 28*mm, 25*mm, 28*mm, 35*mm], repeatRows=1)
    sched.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),7),('GRID',(0,0),(-1,-1),.3,colors.HexColor('#dbe3ec')),('PADDING',(0,0),(-1,-1),5)]))
    story += [sched, Spacer(1, 6*mm), Paragraph('Payment transaction history', styles['Heading2'])]
    rows = [['Payment ID','Date','Method','Amount','Status','Reference']]
    for payment in reversed(context['statement_payments']):
        rows.append([payment.payment_id, timezone.localtime(payment.created_at).strftime('%d-%b-%Y'), payment.get_method_display(), f'{payment.amount:,.2f}', payment.status, (payment.reference or '—')[:24]])
    if len(rows) == 1: rows.append(['—','—','—','—','—','No transactions'])
    tx = Table(rows, colWidths=[27*mm,25*mm,25*mm,25*mm,25*mm,29*mm], repeatRows=1)
    tx.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),7),('GRID',(0,0),(-1,-1),.3,colors.HexColor('#dbe3ec')),('PADDING',(0,0),(-1,-1),5)]))
    story += [tx, Spacer(1, 5*mm), Paragraph(f'Pending verification: INR {context["pending_total"]:,.2f}. Pending transactions are not included in verified paid amount or outstanding balance.', styles['BodyText']), Spacer(1, 3*mm), Paragraph('This statement is system-generated. Only verified payments reduce the loan balance. Please contact UPAY BICARES for any discrepancy.', styles['Italic'])]
    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{loan.display_loan_id}_statement.pdf"'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@never_cache
@_collector_permission_required('can_view_payments')
def payment_receipt(request, pk):
    """Generate a downloadable receipt only for a verified payment in the caller's scope."""
    payment = get_object_or_404(
        Payment.objects.select_related('customer', 'loan', 'receiving_collector', 'recorded_by', 'verified_by')
        .prefetch_related('allocations__installment'), pk=pk
    )
    if request.user.role == 'CUSTOMER':
        if payment.customer_id != request.user.pk:
            return HttpResponseForbidden("You cannot access another customer's receipt.")
    elif request.user.role == 'COLLECTOR':
        if not _collector_payment_queryset(request.user).filter(pk=payment.pk).exists():
            return HttpResponseForbidden('This payment is outside your collection scope.')
    elif request.user.role != 'ADMIN':
        return HttpResponseForbidden('You do not have permission to access payment receipts.')

    if payment.status != 'VERIFIED':
        return HttpResponseForbidden('A receipt is available only after payment verification.')

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from xml.sax.saxutils import escape
    except ImportError:
        return HttpResponse('PDF receipt support is not installed. Install the reportlab dependency.', status=503)

    company = CompanySettings.objects.first()
    company_name = company.company_name if company else 'UPAY BICARES PVT LTD'
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='ReceiptTitle', parent=styles['Title'], textColor=colors.HexColor('#0C2E59'), spaceAfter=4*mm))
    styles.add(ParagraphStyle(name='MutedSmall', parent=styles['BodyText'], textColor=colors.HexColor('#64748b'), fontSize=8))
    story = [Paragraph(escape(company_name), styles['Heading2']), Paragraph('PAYMENT RECEIPT', styles['ReceiptTitle']),
             Paragraph('This receipt confirms that the payment below has been verified in the UPAY BICARES ledger.', styles['BodyText']), Spacer(1, 7*mm)]
    customer_name = escape(payment.customer.get_full_name().strip() or payment.customer.username)
    recorder_name = payment.recorded_by.get_full_name().strip() if payment.recorded_by else 'Customer'
    verifier_name = payment.verified_by.get_full_name().strip() if payment.verified_by else '—'
    from .financial_ledger import build_loan_ledger, payment_received_date
    receipt_split = build_loan_ledger(payment.loan)['payment_splits'].get(payment.pk, {})
    rows = [
        ['Receipt / Payment ID', payment.payment_id], ['Received date', payment_received_date(payment).strftime('%d %b %Y')],
        ['Customer', customer_name], ['Customer ID', payment.customer.public_id or '—'],
        ['Loan ID', payment.loan.display_loan_id], ['Payment method', payment.get_method_display()],
        ['Amount received', f'INR {payment.amount:,.2f}'],
        ['Interest applied', f'INR {Decimal(receipt_split.get("interest_paid", "0.00")):,.2f}'],
        ['Principal reduced', f'INR {Decimal(receipt_split.get("principal_reduction", "0.00")):,.2f}'],
        ['Principal remaining', f'INR {Decimal(receipt_split.get("principal_remaining_after", "0.00")):,.2f}'],
        ['Transaction reference', payment.reference or '—'],
        ['Recorded by', recorder_name], ['Verified by', verifier_name], ['Status', 'VERIFIED'],
    ]
    table = Table(rows, colWidths=[52*mm, 112*mm], hAlign='LEFT')
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),colors.HexColor('#F3F6F9')),('TEXTCOLOR',(0,0),(0,-1),colors.HexColor('#0C2E59')),('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#dbe3ec')),('VALIGN',(0,0),(-1,-1),'TOP'),('PADDING',(0,0),(-1,-1),8)]))
    story.extend([table, Spacer(1, 7*mm), Paragraph('Legacy installment mapping (reference only)', styles['Heading3'])])
    allocations = [['Installment', 'Due date', 'Allocated amount']]
    for allocation in payment.allocations.all():
        inst = allocation.installment
        allocations.append([f'#{inst.number}', inst.due_date.strftime('%d %b %Y'), f'INR {allocation.amount:,.2f}'])
    if len(allocations) == 1:
        allocations.append(['—', '—', 'No allocation details'])
    alloc_table = Table(allocations, colWidths=[45*mm, 55*mm, 64*mm], repeatRows=1)
    alloc_table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#dbe3ec')),('PADDING',(0,0),(-1,-1),7)]))
    story.extend([alloc_table, Spacer(1, 10*mm), Paragraph('Computer-generated receipt. No physical signature is required.', styles['MutedSmall'])])
    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{payment.payment_id}_receipt.pdf"'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def _financial_report_data(request):
    """Build date-filtered, role-scoped financial reporting data."""
    today = timezone.localdate()
    default_start = today.replace(day=1)
    start = parse_date(request.GET.get('start_date', '')) or default_start
    end = parse_date(request.GET.get('end_date', '')) or today
    if start > end:
        start, end = end, start

    payments = Payment.objects.select_related(
        'customer', 'loan', 'receiving_collector', 'recorded_by', 'verified_by'
    )
    loans = Loan.objects.select_related('customer', 'assigned_collector')
    if request.user.role == 'COLLECTOR':
        team_ids = _collector_team_ids(request.user)
        payments = payments.filter(
            Q(receiving_collector_id__in=team_ids) | Q(recorded_by_id__in=team_ids)
        ).distinct()
        loans = loans.filter(assigned_collector_id__in=team_ids)

    transaction_rows = payments.filter(created_at__date__gte=start, created_at__date__lte=end).order_by('-created_at')
    verified = payments.filter(status='VERIFIED', verified_at__date__gte=start, verified_at__date__lte=end)
    pending = transaction_rows.filter(status='PENDING')
    rejected = transaction_rows.filter(status='REJECTED')
    total_verified = verified.aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
    cash_total = verified.filter(method='CASH').aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
    upi_total = verified.filter(method='UPI').aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
    other_total = verified.exclude(method__in=['CASH', 'UPI']).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
    pending_total = pending.aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
    rejected_total = rejected.aggregate(v=Sum('amount'))['v'] or Decimal('0.00')

    daily = list(verified.annotate(day=TruncDate('verified_at')).values('day').annotate(
        count=Count('id'), amount=Sum('amount')
    ).order_by('day'))
    collector_rows = list(verified.values(
        'receiving_collector__first_name', 'receiving_collector__last_name',
        'receiving_collector__public_id'
    ).annotate(count=Count('id'), amount=Sum('amount')).order_by('-amount'))
    method_rows = list(verified.values('method').annotate(
        count=Count('id'), amount=Sum('amount')
    ).order_by('method'))

    loan_rows = []
    for loan in loans.order_by('-id'):
        paid = loan.paid_amount
        loan_rows.append({
            'loan': loan, 'paid': paid,
            'balance': max(Decimal('0.00'), loan.total_payable - paid),
            'repayment_percent': (paid / loan.total_payable * 100) if loan.total_payable else Decimal('0.00'),
        })

    return {
        'start_date': start, 'end_date': end, 'payments': transaction_rows,
        'verified': verified, 'pending': pending, 'rejected': rejected,
        'total': total_verified, 'cash_total': cash_total, 'upi_total': upi_total,
        'other_total': other_total, 'pending_total': pending_total,
        'rejected_total': rejected_total, 'daily_rows': daily,
        'collector_rows': collector_rows, 'method_rows': method_rows,
        'loan_rows': loan_rows,
    }


@role_required('ADMIN')
def reports(request):
    data = _financial_report_data(request)
    export = request.GET.get('export', '').lower()
    if export == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Payment Reconciliation'
        sheet.append(['UPAY BICARES - Payment Reconciliation'])
        sheet.append(['Period', data['start_date'].isoformat(), 'to', data['end_date'].isoformat()])
        sheet.append(['Verified collections', float(data['total'])])
        sheet.append(['Cash', float(data['cash_total']), 'UPI', float(data['upi_total']), 'Other', float(data['other_total'])])
        sheet.append(['Pending amount', float(data['pending_total']), 'Rejected amount', float(data['rejected_total'])])
        sheet.append([])
        sheet.append(['Payment ID', 'Created', 'Verified', 'Customer', 'Loan', 'Collector', 'Amount', 'Method', 'Status', 'Reference'])
        for payment in data['payments']:
            collector = payment.receiving_collector
            sheet.append([
                payment.payment_id, payment.created_at.strftime('%Y-%m-%d %H:%M'),
                payment.verified_at.strftime('%Y-%m-%d %H:%M') if payment.verified_at else '',
                payment.customer.get_full_name() or payment.customer.username,
                payment.loan.display_loan_id,
                (collector.get_full_name() or collector.public_id) if collector else '',
                float(payment.amount), payment.get_method_display(), payment.get_status_display(), payment.reference,
            ])
        header_row = 8
        for cell in sheet[header_row]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='0C2E59')
            cell.alignment = Alignment(wrap_text=True)
        for column, width in {'A':18,'B':20,'C':20,'D':24,'E':16,'F':24,'G':16,'H':18,'I':22,'J':22}.items():
            sheet.column_dimensions[column].width = width
        sheet.freeze_panes = 'A9'
        sheet.auto_filter.ref = f'A{header_row}:J{sheet.max_row}'
        output = BytesIO()
        workbook.save(output)
        response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="UPAY_payment_reconciliation_{data["start_date"]}_{data["end_date"]}.xlsx"'
        response['Cache-Control'] = 'private, no-store'
        return response
    if export == 'pdf':
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.styles import getSampleStyleSheet
        output = BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
        styles = getSampleStyleSheet()
        story = [Paragraph('UPAY BICARES – Payment Reconciliation', styles['Title']),
                 Paragraph(f'Period: {data["start_date"]:%d %b %Y} to {data["end_date"]:%d %b %Y}', styles['Normal']), Spacer(1, 5*mm)]
        summary = [['Verified collections', 'Cash', 'UPI', 'Other', 'Pending', 'Rejected'],
                   *[[f'INR {data["total"]:,.2f}', f'INR {data["cash_total"]:,.2f}', f'INR {data["upi_total"]:,.2f}', f'INR {data["other_total"]:,.2f}', f'INR {data["pending_total"]:,.2f}', f'INR {data["rejected_total"]:,.2f}']]]
        table = Table(summary, repeatRows=1)
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#dbe3ec')),('PADDING',(0,0),(-1,-1),7)]))
        story.extend([table, Spacer(1, 6*mm), Paragraph('Payment transactions', styles['Heading2'])])
        rows = [['Payment', 'Date', 'Customer', 'Loan', 'Collector', 'Amount', 'Method', 'Status']]
        for payment in data['payments']:
            collector = payment.receiving_collector
            rows.append([payment.payment_id, payment.created_at.strftime('%d-%m-%Y'), payment.customer.get_full_name() or payment.customer.username,
                         payment.loan.display_loan_id, (collector.get_full_name() or collector.public_id) if collector else '—',
                         f'INR {payment.amount:,.2f}', payment.get_method_display(), payment.get_status_display()])
        if len(rows) == 1:
            rows.append(['—','—','No transactions in selected period','','','','',''])
        table = Table(rows, repeatRows=1, colWidths=[25*mm,24*mm,42*mm,25*mm,40*mm,28*mm,27*mm,32*mm])
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#dbe3ec')),('FONTSIZE',(0,0),(-1,-1),7),('PADDING',(0,0),(-1,-1),5),('VALIGN',(0,0),(-1,-1),'TOP')]))
        story.append(table)
        doc.build(story)
        response = HttpResponse(output.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="UPAY_payment_reconciliation_{data["start_date"]}_{data["end_date"]}.pdf"'
        response['Cache-Control'] = 'private, no-store'
        return response
    all_payment_rows = data['payments']
    all_loan_rows = data['loan_rows']
    payment_page, querystring = _paginate_queryset(request, all_payment_rows, 30)
    loan_page, _ = _paginate_queryset(request, all_loan_rows, 30, page_param='loan_page')
    data.update({
        'payments': payment_page.object_list, 'payment_page':payment_page,
        'loan_rows':loan_page.object_list, 'loan_page':loan_page,
        'pagination_query':querystring,
    })
    return render(request, 'shared/reports.html', data)


@role_required('ADMIN')
@require_POST
def assign_account_collector(request, pk):
    loan = get_object_or_404(Loan.objects.select_related('customer'), pk=pk)
    collector = get_object_or_404(User, pk=request.POST.get('collector'), role='COLLECTOR', is_active=True)
    previous_id = loan.assigned_collector_id
    loan.assigned_collector = collector
    loan.save(update_fields=['assigned_collector'])
    Notification.objects.create(user=collector, title='Overdue account assigned', message=f'Admin assigned {loan.display_loan_id} for {loan.customer.get_full_name() or loan.customer.username} ({loan.customer.display_id}) to your collection follow-up.')
    AuditLog.objects.create(actor=request.user, action='OVERDUE_ACCOUNT_ASSIGNED', entity='Loan', entity_id=str(loan.pk), details={'collector_id':collector.pk,'previous_collector_id':previous_id})
    messages.success(request, f'{loan.display_loan_id} assigned to {collector.get_full_name() or collector.username}.')
    return redirect('account_sheet')


@role_required('ADMIN','COLLECTOR')
@_collector_permission_required('can_view_assigned_accounts')
def account_sheet(request):
    """Customer-wise weekly collection register; payment is shown only in its actual received week."""
    from .financial_ledger import build_loan_ledger, payment_received_date
    loans = Loan.objects.select_related('customer','assigned_collector').all().order_by('customer__first_name','customer__last_name','pk')
    if request.user.role == 'COLLECTOR':
        loans = loans.filter(assigned_collector_id__in=_collector_team_ids(request.user))
    q = (request.GET.get('q') or '').strip()[:120]
    status_filter = (request.GET.get('payment_status') or 'all').lower()
    month_filter = (request.GET.get('month') or '').strip()
    if q:
        loans = loans.filter(Q(customer__first_name__icontains=q)|Q(customer__last_name__icontains=q)|Q(customer__public_id__icontains=q)|Q(customer__phone__icontains=q))
    rows = []
    paid_count = unpaid_count = partial_count = 0
    total_paid = total_interest = total_principal = Decimal('0.00')
    for loan in loans.prefetch_related('payments'):
        ledger = build_loan_ledger(loan, as_of=timezone.localdate())
        weeks = {}
        for payment in ledger['payments']:
            split = ledger['payment_splits'].get(payment.pk, {})
            received = payment_received_date(payment)
            if month_filter and received.strftime('%Y-%m') != month_filter:
                continue
            step = 7 if loan.frequency == 'WEEKLY' else 30
            week_no = max(1, ((received - loan.start_date).days // step) + 1)
            bucket = weeks.setdefault(week_no, {'amount':Decimal('0.00'),'interest':Decimal('0.00'),'principal':Decimal('0.00'),'count':0,'dates':[]})
            bucket['amount'] += payment.amount
            bucket['interest'] += Decimal(split.get('interest_paid','0.00'))
            bucket['principal'] += Decimal(split.get('principal_reduction','0.00'))
            bucket['count'] += 1
            bucket['dates'].append(received)
        current_rows = list(loan.installments.filter(is_current=True).order_by('number'))
        week_rows = []
        for installment in current_rows:
            bucket = weeks.get(installment.number, {})
            amount = bucket.get('amount', Decimal('0.00'))
            if amount >= installment.scheduled_amount:
                state='PAID'; paid_count += 1
            elif amount > 0:
                state='PARTIAL'; partial_count += 1
            else:
                state='UNPAID'; unpaid_count += 1
            week_rows.append({'number':installment.number,'due_date':installment.due_date,'scheduled':installment.scheduled_amount,'amount':amount,'interest':bucket.get('interest',Decimal('0.00')),'principal':bucket.get('principal',Decimal('0.00')),'status':state})
        if status_filter in ('paid','unpaid','partial') and not any(w['status']==status_filter.upper() for w in week_rows):
            continue
        total_paid += sum((w['amount'] for w in week_rows),Decimal('0.00'))
        total_interest += sum((w['interest'] for w in week_rows),Decimal('0.00'))
        total_principal += sum((w['principal'] for w in week_rows),Decimal('0.00'))
        rows.append({'loan':loan,'weeks':week_rows,'ledger':ledger})
    return render(request,'admin/account_sheet.html',{'account_rows':rows,'q':q,'payment_status':status_filter,'month_filter':month_filter,'paid_count':paid_count,'unpaid_count':unpaid_count,'partial_count':partial_count,'total_paid':total_paid,'total_interest':total_interest,'total_principal':total_principal,'week_columns':range(1,max((len(r['weeks']) for r in rows),default=0)+1),'collectors':User.objects.filter(role='COLLECTOR',is_active=True).order_by('first_name','last_name') if request.user.role == 'ADMIN' else []})


@role_required('ADMIN','COLLECTOR')
@_collector_permission_required('can_view_assigned_accounts')
def overdue_emis(request):
    loans = Loan.objects.filter(status='ACTIVE')
    if request.user.role == 'COLLECTOR':
        loans = loans.filter(assigned_collector_id__in=_collector_team_ids(request.user))
    rows = overdue_installments(loans)
    q = request.GET.get('q', '').strip()[:120]
    if q:
        rows = [
            (installment, amount) for installment, amount in rows
            if q.lower() in (installment.loan.customer.get_full_name() or '').lower()
            or q.lower() in installment.loan.customer.public_id.lower()
            or q.lower() in installment.loan.display_loan_id.lower()
            or q.lower() in installment.loan.customer.phone.lower()
        ]
    total = sum((amount for _installment, amount in rows), Decimal('0.00'))
    page_obj, querystring = _paginate_queryset(request, rows, 30)
    return render(request, 'shared/overdue_emis.html', {
        'overdue_rows': page_obj.object_list, 'page_obj':page_obj,
        'pagination_query':querystring, 'q':q,
        'overdue_total': total, 'overdue_count': len(rows), 'today': timezone.localdate(),
    })


@role_required('ADMIN','COLLECTOR')
@_collector_permission_required('can_send_notifications')
@require_POST
def send_emi_reminder_view(request, pk):
    installment = get_object_or_404(Installment.objects.select_related('loan', 'loan__customer'), pk=pk)
    if request.user.role == 'COLLECTOR' and installment.loan.assigned_collector_id not in _collector_team_ids(request.user):
        return HttpResponseForbidden('This loan is outside your assigned collection scope.')
    if send_overdue_reminder(installment, actor=request.user):
        messages.success(request, 'An in-app overdue reminder was created for the customer.')
    else:
        messages.info(request, 'No reminder was created. The installment may be paid, not overdue, or already reminded.')
    return redirect('overdue_emis')


@login_required
def notifications(request):
    """Personal notification inbox; Admin can also review the global delivery history."""
    own_qs = Notification.objects.filter(user=request.user).select_related('user').order_by('-created_at')
    status_filter = request.GET.get('status', 'all').lower()
    if status_filter == 'unread':
        own_qs = own_qs.filter(read=False)
    elif status_filter == 'read':
        own_qs = own_qs.filter(read=True)
    elif status_filter != 'all':
        status_filter = 'all'
    payment_filter = request.GET.get('payment', 'all').lower()
    if payment_filter == 'paid':
        own_qs = own_qs.filter(Q(title__icontains='payment verified') | Q(title__icontains='· paid'))
    elif payment_filter == 'partial':
        own_qs = own_qs.filter(title__icontains='· partial paid')
    elif payment_filter == 'unpaid':
        own_qs = own_qs.filter(
            Q(title__icontains='payment due') | Q(title__icontains='payment overdue') |
            Q(title__icontains='· unpaid')
        )
    elif payment_filter != 'all':
        payment_filter = 'all'
    global_history = None
    if request.user.role == 'ADMIN':
        global_history = Notification.objects.select_related('user').order_by('-created_at')[:300]
    return render(request, 'shared/notifications.html', {
        'notifications': own_qs[:200], 'global_history': global_history,
        'status_filter': status_filter, 'payment_filter': payment_filter,
        'paid_notification_count': Notification.objects.filter(user=request.user).filter(Q(title__icontains='payment verified') | Q(title__icontains='· paid')).values('message').distinct().count(),
        'partial_notification_count': Notification.objects.filter(user=request.user, title__icontains='· partial paid').values('message').distinct().count(),
        'unpaid_notification_count': Notification.objects.filter(user=request.user).filter(Q(title__icontains='payment due') | Q(title__icontains='payment overdue') | Q(title__icontains='· unpaid')).values('message').distinct().count(),
        'unread_count': Notification.objects.filter(user=request.user, read=False).count(),
    })


@login_required
@require_POST
def mark_notification_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    if not notification.read:
        notification.read = True
        notification.save(update_fields=['read'])
    return redirect('notifications')


@login_required
@require_POST
def mark_all_notifications_read(request):
    Notification.objects.filter(user=request.user, read=False).update(read=True)
    return redirect('notifications')


@role_required('ADMIN')
@require_POST
def send_broadcast_notification(request):
    target = request.POST.get('target', 'ALL').upper()
    title = (request.POST.get('title') or '').strip()
    message = (request.POST.get('message') or '').strip()
    if target not in ('ALL', 'CUSTOMER', 'COLLECTOR'):
        messages.error(request, 'Choose a valid recipient group.')
        return redirect('notifications')
    if not title or len(title) > 150 or len(message) < 5 or len(message) > 3000:
        messages.error(request, 'Enter a title (up to 150 characters) and a message between 5 and 3000 characters.')
        return redirect('notifications')
    recipients = User.objects.filter(is_active=True)
    if target != 'ALL':
        recipients = recipients.filter(role=target)
    created = 0
    batch = [Notification(user_id=user_id, title=title, message=message)
             for user_id in recipients.values_list('pk', flat=True).iterator()]
    if batch:
        Notification.objects.bulk_create(batch, batch_size=500)
        created = len(batch)
    AuditLog.objects.create(actor=request.user, action='NOTIFICATION_BROADCAST_SENT',
        entity='Notification', entity_id='',
        details={'target': target, 'recipient_count': created, 'title': title})
    messages.success(request, f'Notification delivered to {created} active {target.lower()} account(s).')
    return redirect('notifications')


@role_required('ADMIN')
def audit_logs(request):
    from django.core.paginator import Paginator
    from django.utils.dateparse import parse_date
    from django.http import HttpResponse
    from django.utils.timezone import localtime

    logs = AuditLog.objects.select_related('actor').all()
    action = (request.GET.get('action') or '').strip()[:100]
    entity = (request.GET.get('entity') or '').strip()[:80]
    actor_id = (request.GET.get('actor') or '').strip()
    date_from = parse_date(request.GET.get('date_from', ''))
    date_to = parse_date(request.GET.get('date_to', ''))
    if action:
        logs = logs.filter(action__icontains=action)
    if entity:
        logs = logs.filter(entity__icontains=entity)
    if actor_id.isdigit():
        logs = logs.filter(actor_id=int(actor_id))
    if date_from:
        logs = logs.filter(created_at__date__gte=date_from)
    if date_to:
        logs = logs.filter(created_at__date__lte=date_to)

    export = request.GET.get('export')
    if export == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Audit Logs'
        sheet.append(['Timestamp', 'Actor', 'Actor ID', 'Action', 'Entity', 'Entity ID', 'Details'])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='0C2E59')
        for entry in logs.iterator():
            sheet.append([localtime(entry.created_at).strftime('%Y-%m-%d %H:%M:%S'), str(entry.actor or 'System'), entry.actor_id or '', entry.action, entry.entity, entry.entity_id, str(entry.details)])
        for column, width in {'A':21,'B':26,'C':12,'D':32,'E':22,'F':14,'G':70}.items():
            sheet.column_dimensions[column].width = width
        output = BytesIO(); workbook.save(output); output.seek(0)
        response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="upay_audit_logs.xlsx"'
        return response
    if export == 'pdf':
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape, A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.units import mm
        output = BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=10*mm, leftMargin=10*mm, topMargin=10*mm, bottomMargin=10*mm)
        styles = getSampleStyleSheet()
        data = [['Timestamp', 'Actor', 'Action', 'Entity', 'Details']]
        for entry in logs[:1000]:
            detail_text = str(entry.details).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')[:220]
            data.append([localtime(entry.created_at).strftime('%d-%m-%Y %H:%M'), str(entry.actor or 'System')[:24], entry.action[:30], f'{entry.entity} #{entry.entity_id}'[:28], Paragraph(detail_text, styles['BodyText'])])
        table = Table(data, colWidths=[34*mm, 34*mm, 42*mm, 42*mm, 100*mm], repeatRows=1)
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0C2E59')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),7),('GRID',(0,0),(-1,-1),0.25,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F3F6F9')])]))
        doc.build([Paragraph('UPAY BICARES – Audit Log Report', styles['Title']), Spacer(1, 5*mm), table])
        response = HttpResponse(output.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="upay_audit_logs.pdf"'
        return response

    paginator = Paginator(logs, 50)
    page_obj = paginator.get_page(request.GET.get(page_param))
    filters = {'action': action, 'entity': entity, 'actor': actor_id, 'date_from': request.GET.get('date_from', ''), 'date_to': request.GET.get('date_to', '')}
    return render(request, 'admin/audit.html', {'page_obj': page_obj, 'logs': page_obj.object_list, 'filters': filters, 'total_count': logs.count()})

@role_required('ADMIN')
def company_settings(request):
    """Update the shared company name, tagline and validated logo."""
    settings_obj = CompanySettings.get_solo()
    if request.method == 'POST':
        form = CompanySettingsForm(request.POST, request.FILES, instance=settings_obj)
        if form.is_valid():
            saved = form.save()
            AuditLog.objects.create(
                actor=request.user,
                action='COMPANY_BRANDING_UPDATED',
                entity='CompanySettings',
                entity_id=saved.pk,
                details={
                    'company_name': saved.company_name,
                    'logo_configured': bool(saved.logo),
                },
            )
            messages.success(request, 'Company branding settings have been updated.')
            return redirect('company_settings')
        messages.error(request, 'Please correct the highlighted fields.')
    else:
        form = CompanySettingsForm(instance=settings_obj)
    return render(request, 'admin/company_settings.html', {
        'form': form,
        'branding': settings_obj,
        'heading': 'Company Branding Settings',
    })


def health(request):
    """Readiness probe that verifies the application can reach its database."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
    except Exception:
        return JsonResponse({'status': 'unavailable', 'application': 'UPAY BICARES', 'database': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok', 'application': 'UPAY BICARES', 'database': 'connected'})


@role_required('ADMIN')
def backup_management(request):
    """Admin-only backup dashboard. Restore remains a guarded CLI operation."""
    from .backup_utils.service import backup_directory, create_database_backup
    from django.core.paginator import Paginator
    from datetime import datetime
    if request.method == 'POST':
        try:
            backup_path = create_database_backup()
            AuditLog.objects.create(actor=request.user, action='DATABASE_BACKUP_CREATED', entity='DatabaseBackup', entity_id=backup_path.name,
                details={'filename': backup_path.name, 'size_bytes': backup_path.stat().st_size, 'source': 'admin_dashboard'})
            messages.success(request, f'Backup created successfully: {backup_path.name}')
        except Exception as exc:
            AuditLog.objects.create(actor=request.user, action='DATABASE_BACKUP_FAILED', entity='DatabaseBackup', details={'error': str(exc)[:1000], 'source': 'admin_dashboard'})
            messages.error(request, f'Backup failed: {str(exc)[:300]}')
        return redirect('backup_management')

    directory = backup_directory()
    backup_files = []
    for path in sorted(directory.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if path.is_file() and path.name.startswith('upay_') and path.suffix.lower() in ('.sqlite3', '.db', '.dump'):
            stat = path.stat()
            backup_files.append({'name': path.name, 'size': stat.st_size, 'modified': datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone())})
    history = AuditLog.objects.filter(entity='DatabaseBackup', action__in=['DATABASE_BACKUP_CREATED', 'DATABASE_BACKUP_FAILED', 'DATABASE_RESTORE_STARTED']).select_related('actor')[:50]
    return render(request, 'admin/backups.html', {'backup_files': backup_files, 'history': history, 'backup_count': len(backup_files)})


@role_required('ADMIN')
def download_database_backup(request, filename):
    from .backup_utils.service import backup_directory
    from django.utils._os import safe_join
    try:
        full_path = Path(safe_join(str(backup_directory()), filename))
    except (ValueError, TypeError):
        raise Http404('Backup not found.')
    if not full_path.is_file() or not full_path.name.startswith('upay_') or full_path.suffix.lower() not in ('.sqlite3', '.db', '.dump'):
        raise Http404('Backup not found.')
    AuditLog.objects.create(actor=request.user, action='DATABASE_BACKUP_DOWNLOADED', entity='DatabaseBackup', entity_id=full_path.name)
    response = FileResponse(full_path.open('rb'), as_attachment=True, filename=full_path.name)
    response['Cache-Control'] = 'private, no-store'
    return response


@role_required('ADMIN')
def system_settings(request):
    """Manage operational configuration with strict allow-listed fields."""
    from decimal import Decimal, InvalidOperation
    from zoneinfo import available_timezones
    config = SystemConfiguration.get_solo()
    branding_obj = CompanySettings.get_solo()
    branding_form = CompanySettingsForm(instance=branding_obj)
    if request.method == 'POST' and request.POST.get('branding_submit') == 'yes':
        branding_form = CompanySettingsForm(request.POST, request.FILES, instance=branding_obj)
        if branding_form.is_valid():
            saved_branding = branding_form.save()
            AuditLog.objects.create(actor=request.user, action='COMPANY_BRANDING_UPDATED',
                entity='CompanySettings', entity_id=saved_branding.pk,
                details={'company_name': saved_branding.company_name, 'logo_configured': bool(saved_branding.logo)})
            messages.success(request, 'Company branding and logo have been updated.')
            return redirect('system_settings')
        messages.error(request, 'Please correct the branding fields.')
        config_values = {
            'currency': 'INR', 'timezone': 'Asia/Kolkata',
            'minimum_loan_amount': '1000.00', 'maximum_loan_amount': '100000.00',
            'default_annual_rate': '12.00', 'default_loan_frequency': 'WEEKLY',
            'allow_cash_payments': True, 'allow_upi_payments': True,
            'merchant_upi_id': '', 'merchant_payee_name': 'UPAY BICARES',
            'in_app_notifications': True, 'email_notifications': False,
            'maintenance_mode': False, 'maintenance_message': 'We are performing scheduled maintenance. Please try again shortly.',
            'session_timeout_minutes': 43200, 'max_document_upload_mb': 5,
        }
        config_values.update(config.data or {})
        return render(request, 'admin/system_settings.html', {
            'settings_values': config_values, 'errors': [], 'heading': 'System Settings',
            'branding_form': branding_form, 'branding': branding_obj,
        })
    defaults = {
        'currency': 'INR', 'timezone': 'Asia/Kolkata',
        'minimum_loan_amount': '1000.00', 'maximum_loan_amount': '100000.00',
        'default_annual_rate': '12.00', 'default_loan_frequency': 'WEEKLY',
        'allow_cash_payments': True, 'allow_upi_payments': True,
        'merchant_upi_id': '', 'merchant_payee_name': 'UPAY BICARES',
        'in_app_notifications': True, 'email_notifications': False,
        'maintenance_mode': False, 'maintenance_message': 'We are performing scheduled maintenance. Please try again shortly.',
        'session_timeout_minutes': 43200, 'max_document_upload_mb': 5,
    }
    values = {**defaults, **(config.data or {})}
    errors = []
    if request.method == 'POST':
        posted = request.POST
        currency = posted.get('currency', '').strip().upper()
        tz = posted.get('timezone', '').strip()
        frequency = posted.get('default_loan_frequency', '').strip().upper()
        message = posted.get('maintenance_message', '').strip()
        merchant_upi_id = posted.get('merchant_upi_id', '').strip()
        merchant_payee_name = posted.get('merchant_payee_name', 'UPAY BICARES').strip() or 'UPAY BICARES'
        if merchant_upi_id and not re.fullmatch(r'[A-Za-z0-9._-]{2,256}@[A-Za-z0-9.-]{2,64}', merchant_upi_id):
            errors = ['Enter a valid company Merchant UPI ID / VPA.']
        else:
            errors = []
        if len(merchant_payee_name) > 80:
            errors.append('Merchant display name must be 80 characters or fewer.')
        try:
            minimum = Decimal(posted.get('minimum_loan_amount', ''))
            maximum = Decimal(posted.get('maximum_loan_amount', ''))
            rate = Decimal(posted.get('default_annual_rate', ''))
            session_timeout = int(posted.get('session_timeout_minutes', '30'))
            upload_mb = int(posted.get('max_document_upload_mb', '5'))
            if minimum <= 0 or maximum < minimum: errors.append('Loan amount limits must be positive, and maximum must be at least minimum.')
            if rate < 0 or rate > 100: errors.append('Default annual interest rate must be between 0 and 100.')
            if not 5 <= session_timeout <= 43200: errors.append('Session lifetime must be between 5 minutes and 30 days.')
            if upload_mb != 5: errors.append('The per-file document upload limit is fixed at 5 MB.')
        except (InvalidOperation, ValueError):
            errors.append('Enter valid numeric values for loan, interest, session and upload settings.')
        if len(currency) != 3 or not currency.isalpha(): errors.append('Currency must be a three-letter code, such as INR.')
        if tz not in available_timezones(): errors.append('Select a valid IANA time zone.')
        if frequency not in ('WEEKLY', 'MONTHLY'): errors.append('Select a valid default loan frequency.')
        if not message or len(message) > 500: errors.append('Maintenance message is required and must be 500 characters or fewer.')
        if not errors:
            new_data = {
                'currency': currency, 'timezone': tz,
                'minimum_loan_amount': str(minimum.quantize(Decimal('0.01'))),
                'maximum_loan_amount': str(maximum.quantize(Decimal('0.01'))),
                'default_annual_rate': str(rate.quantize(Decimal('0.01'))),
                'default_loan_frequency': frequency,
                'allow_cash_payments': posted.get('allow_cash_payments') == 'on',
                'allow_upi_payments': posted.get('allow_upi_payments') == 'on',
                'merchant_upi_id': merchant_upi_id,
                'merchant_payee_name': merchant_payee_name,
                'in_app_notifications': posted.get('in_app_notifications') == 'on',
                'email_notifications': posted.get('email_notifications') == 'on',
                'maintenance_mode': posted.get('maintenance_mode') == 'on',
                'maintenance_message': message, 'session_timeout_minutes': session_timeout,
                'max_document_upload_mb': upload_mb,
            }
            config.data = new_data
            config.updated_by = request.user
            config.save(update_fields=['data', 'updated_by', 'updated_at'])
            AuditLog.objects.create(actor=request.user, action='SYSTEM_SETTINGS_UPDATED', entity='SystemConfiguration', entity_id=config.pk, details={'changed_keys': sorted(new_data.keys()), 'maintenance_mode': new_data['maintenance_mode']})
            messages.success(request, 'System configuration has been saved.')
            return redirect('system_settings')
        values = {**values, **request.POST.dict()}
        messages.error(request, 'Please correct the highlighted configuration values: ' + ' '.join(errors))
    return render(request, 'admin/system_settings.html', {
        'settings_values': values, 'errors': errors, 'heading': 'System Settings',
        'branding_form': branding_form, 'branding': branding_obj,
    })
