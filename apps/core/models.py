from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from decimal import Decimal
from uuid import uuid4
from pathlib import Path
from django.db import transaction
from django.core.exceptions import ValidationError
from .storage import PrivateDocumentStorage
from .validators import validate_company_logo

private_document_storage = PrivateDocumentStorage()

class User(AbstractUser):
 ROLE_CHOICES=[('CUSTOMER','Customer'),('COLLECTOR','Collector'),('ADMIN','Admin')]
 role=models.CharField(max_length=12,choices=ROLE_CHOICES,default='CUSTOMER')
 public_id=models.CharField(max_length=20,unique=True,null=True,blank=True)
 phone=models.CharField(max_length=20,blank=True)
 must_change_password=models.BooleanField(default=False, help_text='Require the user to change a temporary password at next login.')
 address=models.TextField(blank=True)
 is_supervisor=models.BooleanField(default=False)
 can_switch_receiver=models.BooleanField(default=False)
 upi_id=models.CharField(max_length=120,blank=True)
 upi_approved=models.BooleanField(default=False)
 def save(self, *args, **kwargs):
  if self.is_superuser or self.is_staff:
   self.role = 'ADMIN'
  if not self.public_id and self.role in ('CUSTOMER', 'COLLECTOR'):
   prefix = 'CUST' if self.role == 'CUSTOMER' else 'COL'
   if self.pk is None:
    # Allocate the primary key first; deriving the public ID from it avoids
    # collisions caused by interleaved Customer and Collector creation.
    super().save(*args, **kwargs)
    self.public_id = f'{prefix}{self.pk:06d}'
    super().save(using=kwargs.get('using'), update_fields=['public_id'])
    return
   self.public_id = f'{prefix}{self.pk:06d}'
   if kwargs.get('update_fields') is not None:
    kwargs['update_fields'] = set(kwargs['update_fields']) | {'public_id'}
  super().save(*args, **kwargs)
 @property
 def display_id(self):
  return self.public_id or (f'ADM{self.pk:06d}' if self.pk else 'ADMIN')
 def __str__(self): return self.public_id or self.username

class CollectorGroup(models.Model):
 name=models.CharField(max_length=100,unique=True); members=models.ManyToManyField(User,related_name='collector_groups',blank=True,limit_choices_to={'role':'COLLECTOR'})
 def __str__(self): return self.name

class LoanProduct(models.Model):
 name=models.CharField(max_length=120); description=models.TextField(blank=True)
 min_amount=models.DecimalField(max_digits=12,decimal_places=2,default=1000); max_amount=models.DecimalField(max_digits=12,decimal_places=2,default=100000)
 annual_rate=models.DecimalField(max_digits=6,decimal_places=2,default=12); interest_method=models.CharField(max_length=20,choices=[('FLAT','Flat'),('REDUCING','Reducing balance')],default='FLAT')
 frequency=models.CharField(max_length=10,choices=[('WEEKLY','Weekly'),('MONTHLY','Monthly')],default='WEEKLY')
 min_duration=models.PositiveIntegerField(default=4); max_duration=models.PositiveIntegerField(default=52); active=models.BooleanField(default=True)
 def __str__(self): return self.name

class LoanApplication(models.Model):
 STATUS=[('SUBMITTED','Submitted'),('REVIEW','Under Review'),('DOCS','Documents Required'),('APPROVED','Approved'),('ACTIVE','Loan Activated'),('REJECTED','Rejected'),('CANCELLED','Cancelled'),('CLOSED','Loan Closed')]
 EMPLOYMENT_CHOICES=[('SALARIED','Salaried'),('SELF_EMPLOYED','Self-employed'),('BUSINESS','Business owner'),('DAILY_WAGE','Daily wage'),('STUDENT','Student'),('HOMEMAKER','Homemaker'),('OTHER','Other')]
 YES_NO_CHOICES=[('NO','No'),('YES','Yes')]
 customer=models.ForeignKey(User,on_delete=models.PROTECT,related_name='loan_applications'); product=models.ForeignKey(LoanProduct,on_delete=models.PROTECT,null=True,blank=True); assigned_collector=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='assigned_applications')
 # Applicant details are snapshotted so later profile edits do not rewrite an old application.
 applicant_name=models.CharField(max_length=160,blank=True); applicant_email=models.EmailField(blank=True); applicant_phone=models.CharField(max_length=20,blank=True)
 address=models.TextField(blank=True); date_of_birth=models.DateField(null=True,blank=True)
 employment_type=models.CharField(max_length=20,choices=EMPLOYMENT_CHOICES,blank=True)
 existing_loans=models.CharField(max_length=3,choices=YES_NO_CHOICES,default='NO'); existing_loan_details=models.TextField(blank=True)
 aadhaar_number=models.CharField(max_length=12,blank=True); pan_number=models.CharField(max_length=10,blank=True)
 identity_document=models.FileField(upload_to='applications/identity/',storage=private_document_storage,blank=True,null=True)
 address_document=models.FileField(upload_to='applications/address/',storage=private_document_storage,blank=True,null=True)
 income_document=models.FileField(upload_to='applications/income/',storage=private_document_storage,blank=True,null=True)
 requested_amount=models.DecimalField(max_digits=12,decimal_places=2); duration=models.PositiveIntegerField(default=12); frequency=models.CharField(max_length=10,choices=[('WEEKLY','Weekly'),('MONTHLY','Monthly')],default='WEEKLY')
 purpose=models.CharField(max_length=250,blank=True); occupation=models.CharField(max_length=100,blank=True); monthly_income=models.DecimalField(max_digits=12,decimal_places=2,default=0)
 status=models.CharField(max_length=12,choices=STATUS,default='SUBMITTED'); decision_note=models.TextField(blank=True); approved_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='decided_applications'); rejected_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='rejected_applications')
 # Proposed terms are kept separate from the customer's original request until approved.
 proposed_amount=models.DecimalField(max_digits=12,decimal_places=2,null=True,blank=True)
 proposed_interest_rate=models.DecimalField(max_digits=6,decimal_places=2,null=True,blank=True)
 proposed_duration=models.PositiveIntegerField(null=True,blank=True)
 proposed_frequency=models.CharField(max_length=10,choices=[('WEEKLY','Weekly'),('MONTHLY','Monthly')],blank=True)
 proposed_installment_amount=models.DecimalField(max_digits=12,decimal_places=2,null=True,blank=True)
 proposed_first_due_date=models.DateField(null=True,blank=True)
 last_reviewed_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='reviewed_applications')
 review_started_at=models.DateTimeField(null=True,blank=True)
 approved_at=models.DateTimeField(null=True,blank=True)
 rejected_at=models.DateTimeField(null=True,blank=True)
 activated_at=models.DateTimeField(null=True,blank=True)
 created_at=models.DateTimeField(auto_now_add=True)
 @property
 def application_id(self): return f'APP{self.pk:06d}'
 @property
 def age(self):
  if not self.date_of_birth: return None
  today=timezone.localdate()
  return today.year-self.date_of_birth.year-((today.month,today.day)<(self.date_of_birth.month,self.date_of_birth.day))
 def __str__(self): return self.application_id

class Loan(models.Model):
 STATUS=[('ACTIVE','Active'),('COMPLETED','Fully Repaid'),('SUSPENDED','Suspended'),('CLOSED','Closed')]
 customer=models.ForeignKey(User,on_delete=models.PROTECT,related_name='loans'); application=models.OneToOneField(LoanApplication,on_delete=models.PROTECT,null=True,blank=True)
 principal=models.DecimalField(max_digits=12,decimal_places=2); annual_rate=models.DecimalField(max_digits=6,decimal_places=2,default=12); interest_method=models.CharField(max_length=20,default='FLAT')
 total_interest=models.DecimalField(max_digits=12,decimal_places=2,default=0); total_payable=models.DecimalField(max_digits=12,decimal_places=2,default=0)
 duration=models.PositiveIntegerField(default=12); frequency=models.CharField(max_length=10,default='WEEKLY'); start_date=models.DateField(default=timezone.localdate); current_schedule_version=models.PositiveIntegerField(default=1); assigned_collector=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='assigned_loans'); status=models.CharField(max_length=12,choices=STATUS,default='ACTIVE')
 @property
 def paid_amount(self): return self.payments.filter(status='VERIFIED').aggregate(v=models.Sum('amount'))['v'] or Decimal('0.00')
 @property
 def balance(self):
  # Dynamic payoff balance: accrued unpaid weekly interest plus remaining principal.
  # Future, unearned weekly interest is not charged after principal is prepaid.
  from .financial_ledger import build_loan_ledger
  return build_loan_ledger(self)['current_outstanding']
 def save(self, *args, **kwargs):
  if self.pk and not self._state.adding:
   original = type(self).objects.filter(pk=self.pk).values(
    'customer_id', 'application_id', 'principal', 'annual_rate', 'interest_method',
    'total_interest', 'total_payable', 'duration', 'frequency', 'start_date'
   ).first()
   if original:
    for field, old_value in original.items():
     if getattr(self, field) != old_value:
      raise ValidationError(f'Loan contract field "{field}" is immutable after activation.')
  super().save(*args, **kwargs)
 def delete(self, *args, **kwargs):
  raise ValidationError('Loan records cannot be deleted. Use an authorized closure or reversal workflow.')
 @property
 def display_loan_id(self):
  # Loan number shares the global application sequence when created from an application.
  # Legacy loans without a linked application retain their original primary-key number.
  sequence = self.application_id or self.pk
  return f'LN{sequence:06d}'
 def __str__(self): return self.display_loan_id

class Installment(models.Model):
 loan=models.ForeignKey(Loan,on_delete=models.PROTECT,related_name='installments'); number=models.PositiveIntegerField(); schedule_version=models.PositiveIntegerField(default=1); is_current=models.BooleanField(default=True, db_index=True); due_date=models.DateField(); scheduled_amount=models.DecimalField(max_digits=12,decimal_places=2); principal_component=models.DecimalField(max_digits=12,decimal_places=2,default=0); interest_component=models.DecimalField(max_digits=12,decimal_places=2,default=0)
 class Meta: unique_together=[('loan','schedule_version','number')]; ordering=['due_date','number']
 @property
 def paid(self): return self.allocations.filter(payment__status='VERIFIED').aggregate(v=models.Sum('amount'))['v'] or Decimal('0.00')
 @property
 def outstanding(self): return max(Decimal('0.00'),self.scheduled_amount-self.paid)
 @property
 def status(self):
  # Closed loans retain their historical schedule but no longer show future
  # installments as active collection obligations.
  if self.loan.status == 'CLOSED':
   return 'Closed'
  # Status is based on the contractual due date and the verified allocation
  # ledger. A partial payment never hides an overdue balance.
  outstanding = self.outstanding
  if outstanding <= 0:
   return 'Paid'
  today = timezone.localdate()
  if self.due_date < today:
   return 'Overdue (Partially Paid)' if self.paid > 0 else 'Overdue'
  if self.due_date == today:
   return 'Due (Partially Paid)' if self.paid > 0 else 'Due'
  return 'Partially Paid' if self.paid > 0 else 'Upcoming'
 def save(self, *args, **kwargs):
  if self.pk and not self._state.adding:
   raise ValidationError('Installment schedule rows are immutable after creation.')
  super().save(*args, **kwargs)
 def delete(self, *args, **kwargs):
  raise ValidationError('Installment schedule rows cannot be deleted.')

class ActiveCollectorAssignment(models.Model):
 # Legacy historical table retained for existing database records only.
 # No current URL, view, form, service, or payment workflow uses this model.
 collector=models.ForeignKey(User,on_delete=models.PROTECT,related_name='receiving_assignments'); upi_id_snapshot=models.CharField(max_length=120,blank=True); started_at=models.DateTimeField(default=timezone.now); ended_at=models.DateTimeField(null=True,blank=True); changed_by=models.ForeignKey(User,null=True,on_delete=models.SET_NULL,related_name='receiver_changes'); note=models.CharField(max_length=250,blank=True)
 class Meta:
  constraints=[models.UniqueConstraint(models.Value(1),condition=models.Q(ended_at__isnull=True),name='one_active_receiving_collector')]
 def delete(self, *args, **kwargs):
  raise ValidationError('Receiving Collector assignment history cannot be deleted.')
 @property
 def active(self): return self.ended_at is None

class Payment(models.Model):
 STATUS=[('PENDING','Verification Pending'),('VERIFIED','Verified'),('REJECTED','Failed / Not received'),('REVERSED','Reversed / Refunded')]
 loan=models.ForeignKey(Loan,on_delete=models.PROTECT,related_name='payments'); customer=models.ForeignKey(User,on_delete=models.PROTECT,related_name='payments'); receiving_collector=models.ForeignKey(User,null=True,blank=True,on_delete=models.PROTECT,related_name='received_payments'); receiving_upi_id=models.CharField(max_length=120,blank=True)
 amount=models.DecimalField(max_digits=12,decimal_places=2); method=models.CharField(max_length=20,choices=[('CASH','Cash'),('UPI','UPI'),('BANK','Bank Transfer'),('RAZORPAY','Razorpay'),('OTHER','Other')],default='CASH'); reference=models.CharField(max_length=120,blank=True); status=models.CharField(max_length=12,choices=STATUS,default='PENDING'); notes=models.TextField(blank=True)
 recorded_by=models.ForeignKey(User,null=True,on_delete=models.SET_NULL,related_name='recorded_payments'); verified_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name='verified_payments'); created_at=models.DateTimeField(auto_now_add=True); verified_at=models.DateTimeField(null=True,blank=True)
 IMMUTABLE_FIELDS = ('loan_id', 'customer_id', 'receiving_collector_id', 'receiving_upi_id', 'amount', 'method', 'reference', 'recorded_by_id', 'created_at')
 def save(self, *args, **kwargs):
  if self.pk and not self._state.adding:
   original = type(self).objects.filter(pk=self.pk).values(*self.IMMUTABLE_FIELDS).first()
   if original:
    changed = [field for field, value in original.items() if getattr(self, field) != value]
    if changed:
     raise ValidationError('Payment identity and amount fields are immutable: ' + ', '.join(changed))
    old_status = type(self).objects.filter(pk=self.pk).values_list('status', flat=True).first()
    if self.status != old_status and not (old_status == 'PENDING' and self.status in ('VERIFIED', 'REJECTED')):
     raise ValidationError(f'Invalid payment status transition: {old_status} -> {self.status}.')
  super().save(*args, **kwargs)
 def delete(self, *args, **kwargs):
  raise ValidationError('Payment records cannot be deleted. A controlled reversal/void workflow must be used once implemented.')
 @property
 def payment_id(self): return f'PAY{self.pk:07d}'

class PaymentAllocation(models.Model):
 payment=models.ForeignKey(Payment,on_delete=models.PROTECT,related_name='allocations'); installment=models.ForeignKey(Installment,on_delete=models.PROTECT,related_name='allocations'); amount=models.DecimalField(max_digits=12,decimal_places=2)
 def save(self, *args, **kwargs):
  if self.pk and not self._state.adding:
   raise ValidationError('Payment allocations are immutable after creation.')
  if not self.payment_id or not self.installment_id:
   raise ValidationError('A payment and installment are required for allocation.')
  if self.amount is None or not self.amount.is_finite() or self.amount <= 0:
   raise ValidationError('Allocation amount must be greater than zero.')
  payment = Payment.objects.get(pk=self.payment_id)
  installment = Installment.objects.get(pk=self.installment_id)
  if payment.status != 'VERIFIED':
   raise ValidationError('Only verified payments can be allocated.')
  if payment.loan_id != installment.loan_id:
   raise ValidationError('Payment and installment must belong to the same loan.')
  if payment.allocations.filter(installment_id=self.installment_id, installment__is_current=True).exists():
   raise ValidationError('This payment has already been allocated to this installment.')
  from django.db.models import Sum
  payment_allocated = payment.allocations.filter(installment__is_current=True).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
  if payment_allocated + self.amount > payment.amount:
   raise ValidationError('Allocation total cannot exceed the payment amount.')
  installment_allocated = installment.allocations.filter(payment__status='VERIFIED', installment__is_current=True).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
  if installment_allocated + self.amount > installment.scheduled_amount:
   raise ValidationError('Allocation cannot exceed the installment outstanding amount.')
  super().save(*args, **kwargs)
 def delete(self, *args, **kwargs):
  raise ValidationError('Payment allocations cannot be deleted.')

class Notification(models.Model):
 user=models.ForeignKey(User,on_delete=models.CASCADE,related_name='notifications'); title=models.CharField(max_length=150); message=models.TextField(); created_at=models.DateTimeField(auto_now_add=True); read=models.BooleanField(default=False)

class AuditLog(models.Model):
 actor=models.ForeignKey(User,null=True,on_delete=models.SET_NULL); action=models.CharField(max_length=100); entity=models.CharField(max_length=80); entity_id=models.CharField(max_length=80,blank=True); details=models.JSONField(default=dict,blank=True); created_at=models.DateTimeField(auto_now_add=True)
 class Meta: ordering=['-created_at']
 def save(self, *args, **kwargs):
  if self.pk and not self._state.adding:
   raise ValidationError('Audit log entries are append-only.')
  super().save(*args, **kwargs)
 def delete(self, *args, **kwargs):
  raise ValidationError('Audit log entries cannot be deleted.')


class CollectorLoanPermission(models.Model):
    """Per-Collector application and loan-operation permissions."""
    collector = models.OneToOneField(User, on_delete=models.CASCADE, related_name='loan_permissions', limit_choices_to={'role': 'COLLECTOR'})
    can_view_applications = models.BooleanField(default=True)
    can_review_applications = models.BooleanField(default=True)
    can_edit_applications = models.BooleanField(default=True)
    can_approve_applications = models.BooleanField(default=True)
    can_reject_applications = models.BooleanField(default=True)
    can_modify_terms = models.BooleanField(default=False)
    can_activate_loans = models.BooleanField(default=False)
    can_verify_payments = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='updated_collector_permissions')

    def __str__(self):
        return f'Loan permissions – {self.collector}'


class ApplicationReviewNote(models.Model):
    NOTE_TYPES = [('ENQUIRY', 'Enquiry'), ('INTERNAL', 'Internal note'), ('CUSTOMER', 'Customer update')]
    application = models.ForeignKey(LoanApplication, on_delete=models.PROTECT, related_name='review_notes')
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name='application_review_notes')
    note_type = models.CharField(max_length=12, choices=NOTE_TYPES, default='INTERNAL')
    note = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Application review notes are immutable once recorded.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Application review notes cannot be deleted.')

    def __str__(self):
        return f'{self.application.application_id} – {self.get_note_type_display()}'


class ApplicationRevision(models.Model):
    application = models.ForeignKey(LoanApplication, on_delete=models.PROTECT, related_name='revisions')
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='application_revisions')
    changed_fields = models.JSONField(default=list, blank=True)
    snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Application revision snapshots are immutable.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Application revision snapshots cannot be deleted.')

    def __str__(self):
        return f'{self.application.application_id} revision {self.pk}'


def company_logo_upload_to(instance, filename):
    extension = Path(filename).suffix.lower()
    return f"branding/{uuid4().hex}{extension}"


class CompanySettings(models.Model):
    """Singleton brand settings shared by every portal."""
    company_name = models.CharField(max_length=160, default="UPAY BICARES PVT LTD")
    tagline = models.CharField(max_length=200, default="Small Support • Brighter Tomorrow")
    logo = models.FileField(upload_to=company_logo_upload_to, blank=True, validators=[validate_company_logo])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Company branding settings"
        verbose_name_plural = "Company branding settings"

    def save(self, *args, **kwargs):
        old_logo_name = None
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).only("logo").first()
            if old and old.logo and old.logo.name != getattr(self.logo, "name", None):
                old_logo_name = old.logo.name
        super().save(*args, **kwargs)
        if old_logo_name:
            storage = self.logo.storage
            transaction.on_commit(lambda: storage.delete(old_logo_name))

    @classmethod
    def get_solo(cls):
        settings_obj, _ = cls.objects.get_or_create(
            pk=1,
            defaults={
                "company_name": "UPAY BICARES PVT LTD",
                "tagline": "Small Support • Brighter Tomorrow",
            },
        )
        return settings_obj

    def __str__(self):
        return self.company_name


class SystemConfiguration(models.Model):
    """Singleton application configuration; values are validated by the admin view."""
    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='system_config_updates')

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1, defaults={'data': {}})
        return obj

    def __str__(self):
        return 'UPAY BICARES system configuration'
