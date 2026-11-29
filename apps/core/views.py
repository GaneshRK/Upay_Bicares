from decimal import Decimal
from io import BytesIO
from django.shortcuts import render,redirect,get_object_or_404
from django.contrib import messages
from django.contrib.auth import authenticate,login,logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import ValidationError
from django.core import signing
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
from urllib.parse import urlencode
from uuid import uuid4
import mimetypes
from .models import *
from .forms import *
from .services import activate_loan,allocate_payment,active_receiver,next_payment_amount,overdue_installments,send_overdue_reminder


class UPAYPasswordResetConfirmView(PasswordResetConfirmView):
    """Clear the temporary-password requirement after a successful reset."""
    def form_valid(self, form):
        response = super().form_valid(form)
        self.user.must_change_password = False
        self.user.save(update_fields=['must_change_password'])
        AuditLog.objects.create(actor=self.user, action='PASSWORD_RESET_COMPLETED', entity='User', entity_id=self.user.pk)
        return response

def home(request):
 products=LoanProduct.objects.filter(active=True)
 return render(request,'public/home.html',{'products':products})
def signup(request):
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
 """Own Collector ID plus members of the same groups for Supervisors."""
 ids = {user.pk}
 if user.role == 'COLLECTOR' and user.is_supervisor:
  group_ids = user.collector_groups.values_list('pk', flat=True)
  ids.update(User.objects.filter(role='COLLECTOR', collector_groups__in=group_ids).values_list('pk', flat=True))
 return ids


def _collector_payment_queryset(user):
 """Payments received or recorded by this Collector or supervised group."""
 team_ids = _collector_team_ids(user)
 return Payment.objects.filter(Q(receiving_collector_id__in=team_ids) | Q(recorded_by_id__in=team_ids)).distinct()


@login_required
def dashboard(request):
 u=request.user;ctx={'user':u}
 if u.role=='CUSTOMER':
  loans=Loan.objects.filter(customer=u);ctx.update(loans=loans,total_loan=loans.aggregate(v=Sum('principal'))['v'] or 0,paid=sum((l.paid_amount for l in loans),Decimal('0')),balance=sum((l.balance for l in loans),Decimal('0')),applications=LoanApplication.objects.filter(customer=u).order_by('-created_at')[:5],notifications=u.notifications.order_by('-created_at')[:5])
  return render(request,'customer/dashboard.html',ctx)
 if u.role=='COLLECTOR':
  team_ids = _collector_team_ids(u)
  scoped_payments = _collector_payment_queryset(u)
  customer_ids = User.objects.filter(role='CUSTOMER').filter(
   Q(loans__assigned_collector_id__in=team_ids) | Q(loan_applications__assigned_collector_id__in=team_ids)
  ).values_list('pk', flat=True).distinct()
  permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=u)
  ctx.update(
   customers=User.objects.filter(pk__in=customer_ids).count(),
   loans=Loan.objects.filter(status='ACTIVE', assigned_collector_id__in=team_ids).count(),
   today=scoped_payments.filter(status='VERIFIED', verified_at__date=timezone.localdate()).aggregate(v=Sum('amount'))['v'] or 0,
   pending=scoped_payments.filter(status='PENDING').count(),
   recent=scoped_payments.select_related('customer','loan').order_by('-created_at')[:8],
   permissions=permissions, is_supervisor=u.is_supervisor,
  )
  return render(request,'collector/dashboard.html',ctx)
 ctx.update(customers=User.objects.filter(role='CUSTOMER').count(),collectors=User.objects.filter(role='COLLECTOR').count(),loans=Loan.objects.filter(status='ACTIVE').count(),applications=LoanApplication.objects.count(),pending_apps=LoanApplication.objects.filter(status__in=['SUBMITTED','REVIEW','DOCS']).count(),collected=Payment.objects.filter(status='VERIFIED').aggregate(v=Sum('amount'))['v'] or 0,outstanding=sum((l.balance for l in Loan.objects.filter(status='ACTIVE')),Decimal('0')),recent=Payment.objects.order_by('-created_at')[:8],receiver=active_receiver())
 return render(request,'admin/dashboard.html',ctx)
@role_required('CUSTOMER')
def customer_loans(request):
 loans=Loan.objects.filter(customer=request.user).prefetch_related('installments','payments').order_by('-start_date','-id')
 loan_cards=[]
 for loan in loans:
  next_installment=next((item for item in loan.installments.all() if item.outstanding>0),None)
  overdue = [(inst, amount) for inst, amount in overdue_installments(Loan.objects.filter(pk=loan.pk))]
  loan_cards.append({'loan':loan,'next_installment':next_installment,'next_payment_amount':next_payment_amount(loan),'payments':loan.payments.order_by('-created_at')[:5],'overdue_items':overdue,'overdue_total':sum((amount for _inst, amount in overdue), Decimal('0.00'))})
 receiver=active_receiver()
 # Legacy approvals created before automatic sanction was enabled remain visible
 # so the customer is not left with an unexplained empty My Loans page.
 legacy_approved_applications = LoanApplication.objects.filter(
  customer=request.user, status='APPROVED'
 ).exclude(pk__in=Loan.objects.filter(application__isnull=False).values('application_id')).order_by('-approved_at')
 return render(request,'customer/loans.html',{
  'loan_cards':loan_cards, 'receiver':receiver,
  'legacy_approved_applications':legacy_approved_applications,
 })

@role_required('CUSTOMER')
@transaction.atomic
def customer_loan_payment(request, pk):
    """Two-step customer UPI flow: create a signed intent, then submit after returning.

    Opening a UPI app is not proof of settlement. The resulting Payment remains
    PENDING until a Collector/Admin independently verifies receipt.
    """
    if request.method != 'POST':
        return redirect('customer_loans')

    loan = get_object_or_404(Loan.objects.select_for_update(), pk=pk, customer=request.user)
    if loan.status != 'ACTIVE' or loan.balance <= 0:
        messages.error(request, 'This loan does not have an outstanding balance.')
        return redirect('customer_loans')

    # Step 2: customer has returned from the UPI app and submits the amount paid.
    signed_intent = request.POST.get('intent_token', '').strip()
    if signed_intent:
        try:
            intent = signing.loads(signed_intent, salt='upay.customer.upi.payment', max_age=1800)
        except signing.BadSignature:
            messages.error(request, 'This payment session has expired or is invalid. Please start again.')
            return redirect('customer_loans')

        if intent.get('customer_id') != request.user.pk or intent.get('loan_id') != loan.pk:
            return HttpResponseForbidden('Invalid payment session.')
        try:
            amount = Decimal(request.POST.get('amount_paid', '').strip()).quantize(Decimal('0.01'))
        except Exception:
            messages.error(request, 'Enter the amount you actually paid.')
            return redirect('customer_loans')
        if not amount.is_finite() or amount <= 0 or amount > loan.balance:
            messages.error(request, f'Amount must be greater than ₹0 and not exceed ₹{loan.balance:.2f}.')
            return redirect('customer_loans')

        intent_marker = f"UPI_INTENT:{intent.get('intent_id')}"
        if Payment.objects.filter(notes__contains=intent_marker).exists():
            messages.info(request, 'This payment submission has already been received.')
            return redirect('customer_loans')

        reference = request.POST.get('reference', '').strip()[:120]
        if reference and Payment.objects.filter(method='UPI', reference__iexact=reference).exists():
            messages.error(request, 'This UPI transaction reference has already been submitted.')
            return redirect('customer_loans')

        receiver = get_object_or_404(User, pk=intent.get('collector_id'), role='COLLECTOR')
        payment = Payment.objects.create(
            loan=loan,
            customer=request.user,
            receiving_collector=receiver,
            receiving_upi_id=intent.get('upi_id', ''),
            amount=amount,
            method='UPI',
            reference=reference,
            status='PENDING',
            notes=f"Customer-submitted UPI payment. Awaiting independent verification. {intent_marker}",
            recorded_by=request.user,
        )
        AuditLog.objects.create(
            actor=request.user, action='CUSTOMER_PAYMENT_SUBMITTED', entity='Payment',
            entity_id=payment.pk,
            details={'loan_id': loan.pk, 'amount': str(amount), 'receiving_collector_id': receiver.pk,
                     'reference_provided': bool(reference)},
        )
        Notification.objects.create(
            user=request.user, title='Payment submitted',
            message=f'Payment {payment.payment_id} for ₹{amount:.2f} is pending verification. Your loan balance will update after verification.',
        )
        if receiver.pk != request.user.pk:
            Notification.objects.create(
                user=receiver, title='UPI payment awaiting verification',
                message=f'Payment {payment.payment_id} of ₹{amount:.2f} for loan LN{loan.pk:06d} was submitted by {request.user.get_full_name() or request.user.username}. Verify it after independently confirming receipt.'
            )
        messages.success(request, 'Payment details submitted. Your payment will be reflected after verification.')
        return redirect('customer_loans')

    # Step 1: validate the proposed amount and create a signed, short-lived intent.
    try:
        amount = Decimal(request.POST.get('amount', '').strip()).quantize(Decimal('0.01'))
    except Exception:
        messages.error(request, 'Enter a valid payment amount.')
        return redirect('customer_loans')
    if not amount.is_finite() or amount <= 0 or amount > loan.balance:
        messages.error(request, f'Payment amount must be greater than ₹0 and not exceed the outstanding balance of ₹{loan.balance:.2f}.')
        return redirect('customer_loans')

    receiver_assignment = active_receiver()
    if (not receiver_assignment or not receiver_assignment.collector.is_active
            or not receiver_assignment.collector.upi_id or not receiver_assignment.collector.upi_approved):
        messages.error(request, 'Online payment is currently unavailable. Please contact UPAY support.')
        return redirect('customer_loans')

    upi_id = receiver_assignment.upi_id_snapshot or receiver_assignment.collector.upi_id
    payee_name = receiver_assignment.collector.get_full_name().strip() or receiver_assignment.collector.public_id or 'UPAY BICARES'
    intent = {
        'intent_id': uuid4().hex,
        'customer_id': request.user.pk,
        'loan_id': loan.pk,
        'amount': str(amount),
        'collector_id': receiver_assignment.collector_id,
        'assignment_id': receiver_assignment.pk,
        'upi_id': upi_id,
        'payee_name': payee_name,
    }
    intent_token = signing.dumps(intent, salt='upay.customer.upi.payment')
    # UPI intent parsers in some Android payment apps mishandle '+' as a
    # literal plus instead of a space. Keep standard query escaping for special
    # characters, but encode spaces explicitly as %20 for broader app support.
    # Build diagnostic variants so we can isolate whether a bank app rejects
    # an optional UPI parameter. These links are diagnostic only; they do not
    # mark a payment as successful or alter the pending-verification workflow.
    def make_upi_uri(params):
        return 'upi://pay?' + urlencode(params).replace('+', '%20')

    basic_upi_uri = make_upi_uri({'pa': upi_id, 'pn': payee_name})
    amount_upi_uri = make_upi_uri({
        'pa': upi_id, 'pn': payee_name, 'am': f'{amount:.2f}', 'cu': 'INR',
    })
    upi_uri = make_upi_uri({
        'pa': upi_id,
        'pn': payee_name,
        'am': f'{amount:.2f}',
        'cu': 'INR',
        'tn': f'UPAY loan LN{loan.pk:06d} payment',
    })
    return render(request, 'customer/upi_payment.html', {
        'loan': loan,
        'amount': amount,
        'receiver_name': payee_name,
        'receiver_upi_id': upi_id,
        'upi_uri': upi_uri,
        'basic_upi_uri': basic_upi_uri,
        'amount_upi_uri': amount_upi_uri,
        'intent_token': intent_token,
    })

@role_required('CUSTOMER')
def apply_loan(request):
 customer = request.user
 if request.method == 'POST':
  form = ApplicationForm(request.POST, request.FILES, customer=customer)
  if form.is_valid():
   application = form.save(commit=False)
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
  form = ApplicationForm(customer=customer, initial={
   'address': customer.address,
   'occupation': '',
  })
 return render(request, 'customer/apply_loan.html', {
  'form': form, 'customer': customer,
  'heading': 'Loan application',
  'subtitle': 'Review your details and provide the information required for your loan request.'
 })
@role_required('COLLECTOR','ADMIN')
def customers(request):
 qs = User.objects.filter(role='CUSTOMER').order_by('-date_joined')
 if request.user.role == 'COLLECTOR':
  team_ids = _collector_team_ids(request.user)
  qs = qs.filter(
   Q(loans__assigned_collector_id__in=team_ids) |
   Q(loan_applications__assigned_collector_id__in=team_ids)
  ).distinct()
 q = request.GET.get('q', '').strip()
 if q:
  qs = qs.filter(
   Q(first_name__icontains=q) | Q(last_name__icontains=q) |
   Q(email__icontains=q) | Q(public_id__icontains=q)
  )
 qs = qs.order_by('-date_joined')
 if request.user.role == 'COLLECTOR':
  visible_loans = Loan.objects.filter(assigned_collector_id__in=_collector_team_ids(request.user)).order_by('-start_date')
 else:
  visible_loans = Loan.objects.all().order_by('-start_date')
 qs = qs.prefetch_related(Prefetch('loans', queryset=visible_loans, to_attr='statement_loans'))
 return render(request, 'collector/customers.html', {'customers': qs, 'q': q})
@role_required('COLLECTOR','ADMIN')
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
    elif loan.status != 'ACTIVE' or amount > loan.balance:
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
      message=f'Cash collection of ₹{amount:.2f} for loan LN{loan.pk:06d} was recorded and is awaiting verification.')
     messages.success(request, f'Cash collection PAY{payment.pk:07d} recorded. It will update the EMI ledger after verification.')
     return redirect('payments')
 else:
  selected_customer = request.GET.get('customer')
  form = CashCollectionForm(user=request.user, initial={'customer': selected_customer} if selected_customer else None)
 return render(request, 'collector/cash_collection.html', {'form': form, 'heading': 'Cash collection', 'selected_customer': request.GET.get('customer') if request.method == 'GET' else request.POST.get('customer')})


@role_required('COLLECTOR','ADMIN')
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
    elif loan.status != 'ACTIVE' or amount > loan.balance:
     form.add_error('amount', 'The loan balance changed. Refresh and enter an amount within the current outstanding balance.')
    else:
     payment = form.save(commit=False)
     payment.loan = loan
     payment.customer = loan.customer
     payment.recorded_by = request.user
     if payment.method == 'UPI':
      receiver = active_receiver()
      if not receiver or not receiver.collector.is_active or not receiver.collector.upi_approved or not (receiver.upi_id_snapshot or receiver.collector.upi_id):
       form.add_error('method', 'UPI collection is unavailable because no approved receiving Collector is active.')
      else:
       payment.receiving_collector = receiver.collector
       payment.receiving_upi_id = receiver.upi_id_snapshot or receiver.collector.upi_id
     else:
      # Cash/bank collections are attributed to the staff member who recorded them,
      # not to the currently selected UPI destination.
      payment.receiving_collector = request.user if request.user.role == 'COLLECTOR' else None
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
  permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=request.user)
  if not permissions.can_view_applications:
   return HttpResponseForbidden('Your account is not permitted to view loan applications.')
  team_ids = _collector_team_ids(request.user)
  if request.user.is_supervisor:
   qs = LoanApplication.objects.filter(Q(assigned_collector_id__in=team_ids) | Q(assigned_collector__isnull=True))
  else:
   qs = LoanApplication.objects.filter(assigned_collector_id__in=team_ids)
 else:
  qs = LoanApplication.objects.all()
 qs = qs.select_related('customer','product','assigned_collector').order_by('-created_at')
 return render(request,'admin/applications.html',{
  'applications':qs, 'is_collector':request.user.role == 'COLLECTOR', 'permissions':permissions,
 })


def _application_access(request, application):
 if request.user.role == 'ADMIN':
  return None
 permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=request.user)
 team_ids = _collector_team_ids(request.user)
 if application.assigned_collector_id not in team_ids and not (request.user.is_supervisor and application.assigned_collector_id is None):
  return HttpResponseForbidden('This application is outside your assigned or supervised application scope.')
 if not permissions.can_view_applications:
  return HttpResponseForbidden('You are not permitted to view applications.')
 return permissions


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
 return render(request, 'admin/application_detail.html', {
  'application': application, 'permissions': permissions, 'is_collector': request.user.role == 'COLLECTOR',
  'review_form': review_form, 'note_form': note_form, 'collectors': collectors_qs,
  'revisions': application.revisions.select_related('actor')[:20],
  'review_notes': application.review_notes.select_related('author')[:30],
 })


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def application_edit_terms(request, pk):
 if request.method != 'POST':
  return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 if request.user.role == 'COLLECTOR' and not (permissions.can_edit_applications and permissions.can_modify_terms):
  return HttpResponseForbidden('You are not permitted to edit application terms.')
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
  AuditLog.objects.create(actor=request.user, action='APPLICATION_TERMS_UPDATED', entity='LoanApplication', entity_id=application.pk, details={'changed_fields':changed})
  messages.success(request, "Proposed loan terms saved. The customer's original request remains unchanged.")
 else:
  for field, errors in form.errors.items():
   for error in errors: messages.error(request, f'{field}: {error}')
 return redirect('application_detail', pk=pk)


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def application_add_note(request, pk):
 if request.method != 'POST': return redirect('application_detail', pk=pk)
 application = get_object_or_404(LoanApplication.objects.select_for_update(), pk=pk)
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
 permissions = _application_access(request, application)
 if isinstance(permissions, HttpResponseForbidden): return permissions
 decision = request.POST.get('decision','').strip().lower()
 note = request.POST.get('note','').strip()
 if request.user.role == 'COLLECTOR':
  allowed = ((decision == 'review' and permissions.can_review_applications) or
             (decision == 'request_documents' and permissions.can_review_applications) or
             (decision == 'approve' and permissions.can_approve_applications) or
             (decision == 'reject' and permissions.can_reject_applications) or
             (decision == 'activate' and permissions.can_activate_loans))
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
            f'Loan LN{loan.pk:06d} is now active. Your repayment schedule is available in My Loans.'),
  )
  messages.success(request, f'Application approved and loan LN{loan.pk:06d} sanctioned successfully.')
  return redirect('application_detail', pk=pk)
 elif decision == 'reject':
  application.status = 'REJECTED'; application.rejected_by = request.user; application.rejected_at = timezone.now()
 elif decision == 'activate':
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
  Notification.objects.create(user=application.customer, title='Loan activated', message=f'Your approved application {application.application_id} has been activated as loan LN{loan.pk:06d}.')
  messages.success(request, f'Loan LN{loan.pk:06d} activated successfully.')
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
    phone=data['phone'], upi_id=data['upi_id'], upi_approved=False,
    is_supervisor=data['is_supervisor'], can_switch_receiver=data['can_switch_receiver'], is_active=data['is_active'],
    must_change_password=True,
   )
   if data['group']:
    data['group'].members.add(collector)
   CollectorLoanPermission.objects.get_or_create(collector=collector)
   AuditLog.objects.create(
    actor=request.user, action='COLLECTOR_CREATED', entity='User', entity_id=collector.pk,
    details={'public_id': collector.public_id, 'email': collector.email,
             'group_id': data['group'].pk if data['group'] else None,
             'is_supervisor': collector.is_supervisor, 'is_active': collector.is_active,
             'upi_approved': False},
   )
  messages.success(request, f'Collector created successfully. Collector ID: {collector.public_id}. UPI destination is awaiting Admin verification.')
  return redirect('collectors')
 collectors_qs = User.objects.filter(role='COLLECTOR').prefetch_related('collector_groups').order_by('id')
 for collector in collectors_qs:
  CollectorLoanPermission.objects.get_or_create(collector=collector)
 return render(request, 'admin/collectors.html', {
  'collectors': collectors_qs, 'collector_form': form,
  'groups': CollectorGroup.objects.all().order_by('name'),
 })

@role_required('ADMIN')
def collector_upi_approval(request, pk):
 if request.method != 'POST':
  return HttpResponseForbidden('POST required.')
 collector = get_object_or_404(User, pk=pk, role='COLLECTOR')
 approve = request.POST.get('approved') == 'yes'
 if approve and not collector.upi_id:
  messages.error(request, 'Add a valid UPI ID before approving this destination.')
  return redirect('collectors')
 collector.upi_approved = approve
 collector.save(update_fields=['upi_approved'])
 AuditLog.objects.create(actor=request.user, action='COLLECTOR_UPI_APPROVAL_CHANGED', entity='User', entity_id=collector.pk, details={'upi_id': collector.upi_id, 'approved': approve})
 messages.success(request, f'UPI destination for {collector.public_id} was ' + ('approved.' if approve else 'marked unapproved.'))
 return redirect('collectors')

@role_required('ADMIN')
def collector_account_status(request, pk):
 if request.method != 'POST':
  return HttpResponseForbidden('POST required.')
 collector = get_object_or_404(User, pk=pk, role='COLLECTOR')
 activate = request.POST.get('active') == 'yes'
 if not activate:
  current = active_receiver()
  if current and current.collector_id == collector.pk:
   messages.error(request, 'This Collector is the active receiving Collector. Change the receiving Collector before deactivating this account.')
   return redirect('collectors')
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
 permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=collector)
 if request.method == 'POST':
  fields = ['can_view_applications','can_review_applications','can_edit_applications','can_approve_applications','can_reject_applications','can_modify_terms','can_activate_loans','can_verify_payments']
  for field in fields:
   setattr(permissions, field, request.POST.get(field) == 'on')
  permissions.updated_by = request.user
  permissions.save()
  AuditLog.objects.create(actor=request.user, action='COLLECTOR_LOAN_PERMISSIONS_UPDATED', entity='CollectorLoanPermission', entity_id=permissions.pk, details={field:getattr(permissions,field) for field in fields})
  messages.success(request, f'Loan permissions updated for {collector.get_full_name() or collector.username}.')
 return redirect('collectors')

@role_required('ADMIN')
def collector_receiver_permission(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden('POST required.')
    collector = get_object_or_404(User, pk=pk, role='COLLECTOR')
    is_supervisor = request.POST.get('is_supervisor') == 'on'
    allow = request.POST.get('can_switch_receiver') == 'on'
    if allow and not is_supervisor:
        messages.error(request, 'Receiver-switch permission requires Supervising Collector privileges.')
    else:
        collector.is_supervisor = is_supervisor
        collector.can_switch_receiver = allow
        collector.save(update_fields=['is_supervisor', 'can_switch_receiver'])
        AuditLog.objects.create(
            actor=request.user,
            action='COLLECTOR_SUPERVISOR_PERMISSIONS_CHANGED',
            entity='User',
            entity_id=collector.pk,
            details={'is_supervisor': collector.is_supervisor, 'can_switch_receiver': allow},
        )
        messages.success(request, f'Supervising Collector permissions updated for {collector.public_id}.')
    return redirect('collectors')


@role_required('ADMIN','COLLECTOR')
def active_collector(request):
    is_admin = request.user.role == 'ADMIN'
    may_switch = is_admin or (request.user.role == 'COLLECTOR' and request.user.is_supervisor and request.user.can_switch_receiver)
    if not may_switch:
        return HttpResponseForbidden('Only Admin or an authorized Supervising Collector can change the receiving Collector.')

    if request.method == 'POST':
        selected = get_object_or_404(
            User,
            pk=request.POST.get('collector'),
            role='COLLECTOR',
            is_active=True,
            upi_approved=True,
        )
        if not selected.upi_id.strip():
            messages.error(request, 'The selected Collector does not have an approved UPI destination.')
            return redirect('active_collector')

        try:
            with transaction.atomic():
                active_rows = list(
                    ActiveCollectorAssignment.objects.select_for_update()
                    .filter(ended_at__isnull=True).order_by('id')
                )
                previous_ids = [row.collector_id for row in active_rows]
                if len(active_rows) == 1 and active_rows[0].collector_id == selected.pk:
                    messages.info(request, 'This Collector is already the active receiving Collector.')
                    return redirect('active_collector')

                changed_at = timezone.now()
                ActiveCollectorAssignment.objects.filter(ended_at__isnull=True).update(ended_at=changed_at)
                assignment = ActiveCollectorAssignment.objects.create(
                    collector=selected,
                    upi_id_snapshot=selected.upi_id,
                    changed_by=request.user,
                    note=(request.POST.get('note') or '').strip()[:250],
                )
                AuditLog.objects.create(
                    actor=request.user,
                    action='ACTIVE_COLLECTOR_CHANGED',
                    entity='ActiveCollectorAssignment',
                    entity_id=assignment.pk,
                    details={
                        'previous_collector_ids': previous_ids,
                        'new_collector_id': selected.pk,
                        'new_public_id': selected.public_id,
                        'upi_id_snapshot': selected.upi_id,
                    },
                )
            messages.success(request, f'{selected.public_id} is now the active receiving Collector.')
        except IntegrityError:
            messages.error(request, 'Another receiving Collector was activated concurrently. Refresh and try again.')
        return redirect('active_collector')

    current = active_receiver()
    eligible_collectors = User.objects.filter(
        role='COLLECTOR', is_active=True, upi_approved=True
    ).exclude(upi_id='').order_by('first_name', 'last_name', 'public_id')
    history = ActiveCollectorAssignment.objects.select_related('collector', 'changed_by').order_by('-started_at')[:50]
    return render(request, 'admin/active_collector.html', {
        'current': current,
        'collectors': eligible_collectors,
        'history': history,
        'can_switch_receiver': may_switch,
    })
@role_required('ADMIN','COLLECTOR')
def payments(request):
 if request.user.role == 'ADMIN':
  qs = Payment.objects.all()
  can_verify = True
 else:
  permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=request.user)
  qs = _collector_payment_queryset(request.user)
  can_verify = permissions.can_verify_payments
 qs = qs.select_related('customer','loan','receiving_collector','recorded_by','verified_by').order_by('-created_at')
 return render(request,'admin/payments.html',{'payments':qs,'can_verify_payments':can_verify,'is_collector':request.user.role == 'COLLECTOR'})


@role_required('ADMIN','COLLECTOR')
@transaction.atomic
def verify_payment(request, pk):
 if request.method != 'POST':
  return HttpResponseNotAllowed(['POST'])
 payment_qs = Payment.objects.select_for_update().select_related('loan')
 if request.user.role == 'COLLECTOR':
  permissions, _ = CollectorLoanPermission.objects.get_or_create(collector=request.user)
  if not permissions.can_verify_payments:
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
  if payment.amount > loan.balance:
   messages.error(request, 'This payment exceeds the current outstanding loan balance. Resolve the discrepancy before verification.')
   return redirect('payments')
  payment.status = 'VERIFIED'
  payment.verified_by = request.user
  payment.verified_at = timezone.now()
  payment.save(update_fields=['status', 'verified_by', 'verified_at'])
  try:
   allocate_payment(payment)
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
                         details={'amount': str(payment.amount), 'loan_id': loan.pk, 'reason': note if decision == 'reject' else '', 'verified_by_role':request.user.role})
 if payment.status == 'VERIFIED' and loan.balance <= 0:
  loan.status = 'COMPLETED'
  loan.save(update_fields=['status'])
 Notification.objects.create(user=payment.customer, title='Payment ' + payment.get_status_display(),
                             message=f'Payment {payment.payment_id} for ₹{payment.amount:.2f} was {payment.get_status_display().lower()}.' + (f' Reason: {note}' if decision == 'reject' else ''))
 for recipient_id in {payment.recorded_by_id, payment.receiving_collector_id}:
  if recipient_id and recipient_id != request.user.pk:
   Notification.objects.create(user_id=recipient_id, title='Payment ' + payment.get_status_display(),
    message=f'Payment {payment.payment_id} for ₹{payment.amount:.2f} was {payment.get_status_display().lower()} by {request.user.get_full_name() or request.user.username}.')
 messages.success(request, 'Payment decision saved.')
 return redirect('payments')




@login_required
def loan_statement(request, pk):
    """View a loan account statement with a strict role-based loan scope."""
    loan = get_object_or_404(Loan.objects.select_related('customer', 'assigned_collector').prefetch_related(
        'installments__allocations__payment', 'payments__allocations__installment'
    ), pk=pk)
    if request.user.role == 'CUSTOMER':
        allowed = loan.customer_id == request.user.pk
    elif request.user.role == 'COLLECTOR':
        # Keep statement access consistent with the rest of the Supervisor
        # collection scope: own loans plus loans assigned to group members.
        allowed = loan.assigned_collector_id in _collector_team_ids(request.user)
    else:
        allowed = request.user.role == 'ADMIN'
    if not allowed:
        return HttpResponseForbidden('You do not have access to this loan statement.')
    installments = list(loan.installments.all())
    payments_qs = loan.payments.select_related('recorded_by', 'verified_by', 'receiving_collector').prefetch_related('allocations__installment').order_by('-created_at')
    payments_list = list(payments_qs)
    context = {
        'loan': loan, 'installments': installments, 'statement_payments': payments_list,
        'pending_total': sum((p.amount for p in payments_list if p.status == 'PENDING'), Decimal('0.00')) ,
        'verified_total': loan.paid_amount, 'outstanding_total': loan.balance,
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
        Paragraph(f'Loan: LN{loan.pk:06d} &nbsp;&nbsp; Generated: {context["generated_at"].strftime("%d %b %Y %I:%M %p")}', styles['BodyText']), Spacer(1, 5*mm)]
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
    response['Content-Disposition'] = f'attachment; filename="LN{loan.pk:06d}_statement.pdf"'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@never_cache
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
    receiver_name = payment.receiving_collector.get_full_name().strip() if payment.receiving_collector else ''
    recorder_name = payment.recorded_by.get_full_name().strip() if payment.recorded_by else 'Customer'
    verifier_name = payment.verified_by.get_full_name().strip() if payment.verified_by else '—'
    rows = [
        ['Receipt / Payment ID', payment.payment_id], ['Payment date', timezone.localtime(payment.verified_at or payment.created_at).strftime('%d %b %Y, %I:%M %p')],
        ['Customer', customer_name], ['Customer ID', payment.customer.public_id or '—'],
        ['Loan ID', f'LN{payment.loan_id:06d}'], ['Payment method', payment.get_method_display()],
        ['Amount received', f'INR {payment.amount:,.2f}'], ['Transaction reference', payment.reference or '—'],
        ['Receiving Collector', receiver_name or '—'], ['Receiving UPI ID', payment.receiving_upi_id or '—'],
        ['Recorded by', recorder_name], ['Verified by', verifier_name], ['Status', 'VERIFIED'],
    ]
    table = Table(rows, colWidths=[52*mm, 112*mm], hAlign='LEFT')
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),colors.HexColor('#F3F6F9')),('TEXTCOLOR',(0,0),(0,-1),colors.HexColor('#0C2E59')),('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#dbe3ec')),('VALIGN',(0,0),(-1,-1),'TOP'),('PADDING',(0,0),(-1,-1),8)]))
    story.extend([table, Spacer(1, 7*mm), Paragraph('Installment allocation', styles['Heading3'])])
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


@role_required('ADMIN','COLLECTOR')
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
                f'LN{payment.loan_id:06d}',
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
                         f'LN{payment.loan_id:06d}', (collector.get_full_name() or collector.public_id) if collector else '—',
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
    return render(request, 'shared/reports.html', data)
@role_required('ADMIN','COLLECTOR')
def overdue_emis(request):
    loans = Loan.objects.filter(status='ACTIVE')
    if request.user.role == 'COLLECTOR':
        loans = loans.filter(assigned_collector_id__in=_collector_team_ids(request.user))
    rows = overdue_installments(loans)
    total = sum((amount for _installment, amount in rows), Decimal('0.00'))
    return render(request, 'shared/overdue_emis.html', {
        'overdue_rows': rows, 'overdue_total': total,
        'overdue_count': len(rows), 'today': timezone.localdate(),
    })


@role_required('ADMIN','COLLECTOR')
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
    global_history = None
    if request.user.role == 'ADMIN':
        global_history = Notification.objects.select_related('user').order_by('-created_at')[:300]
    return render(request, 'shared/notifications.html', {
        'notifications': own_qs[:200], 'global_history': global_history,
        'status_filter': status_filter,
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
    page_obj = paginator.get_page(request.GET.get('page'))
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
    defaults = {
        'currency': 'INR', 'timezone': 'Asia/Kolkata',
        'minimum_loan_amount': '1000.00', 'maximum_loan_amount': '100000.00',
        'default_annual_rate': '12.00', 'default_loan_frequency': 'WEEKLY',
        'allow_cash_payments': True, 'allow_upi_payments': True,
        'in_app_notifications': True, 'email_notifications': False,
        'maintenance_mode': False, 'maintenance_message': 'We are performing scheduled maintenance. Please try again shortly.',
        'session_timeout_minutes': 30, 'max_document_upload_mb': 5,
    }
    values = {**defaults, **(config.data or {})}
    errors = []
    if request.method == 'POST':
        posted = request.POST
        currency = posted.get('currency', '').strip().upper()
        tz = posted.get('timezone', '').strip()
        frequency = posted.get('default_loan_frequency', '').strip().upper()
        message = posted.get('maintenance_message', '').strip()
        try:
            minimum = Decimal(posted.get('minimum_loan_amount', ''))
            maximum = Decimal(posted.get('maximum_loan_amount', ''))
            rate = Decimal(posted.get('default_annual_rate', ''))
            session_timeout = int(posted.get('session_timeout_minutes', '30'))
            upload_mb = int(posted.get('max_document_upload_mb', '5'))
            if minimum <= 0 or maximum < minimum: errors.append('Loan amount limits must be positive, and maximum must be at least minimum.')
            if rate < 0 or rate > 100: errors.append('Default annual interest rate must be between 0 and 100.')
            if not 5 <= session_timeout <= 1440: errors.append('Session timeout must be between 5 and 1440 minutes.')
            if not 1 <= upload_mb <= 20: errors.append('Document upload limit must be between 1 and 20 MB.')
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
    return render(request, 'admin/system_settings.html', {'settings_values': values, 'errors': errors, 'heading': 'System Settings'})
