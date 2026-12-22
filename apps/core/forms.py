import re
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from pathlib import Path

from django import forms
from django.db.models import Sum
from django.utils import timezone
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.password_validation import validate_password

from .models import User, Loan, LoanApplication, Payment, LoanProduct, ApplicationReviewNote, CollectorGroup, CompanySettings


class IndianMobileNumberMixin:
    """Normalize Indian mobile numbers to +91XXXXXXXXXX."""

    @staticmethod
    def normalize_indian_mobile(value):
        value = (value or '').strip()
        digits = re.sub(r'\D', '', value)

        if len(digits) == 10:
            national_number = digits
        elif len(digits) == 12 and digits.startswith('91'):
            national_number = digits[2:]
        else:
            raise forms.ValidationError(
                'Enter a valid 10-digit Indian mobile number, optionally with +91.'
            )

        if national_number[0] not in '6789':
            raise forms.ValidationError('Enter a valid Indian mobile number.')

        return f'+91{national_number}'


class CollectorCreationForm(IndianMobileNumberMixin, forms.Form):
    """Admin form for creating a Collector account without personal payment routing."""
    full_name = forms.CharField(max_length=160, label='Full name', widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'name'}))
    email = forms.EmailField(label='Email address', widget=forms.EmailInput(attrs={'class': 'form-control', 'autocomplete': 'email'}))
    phone = forms.CharField(max_length=20, label='Mobile number', widget=forms.TextInput(attrs={'class': 'form-control', 'type': 'tel', 'inputmode': 'tel', 'placeholder': '+91 9876543210'}))
    password = forms.CharField(min_length=8, label='Temporary password', widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    confirm_password = forms.CharField(min_length=8, label='Confirm temporary password', widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    is_active = forms.BooleanField(required=False, initial=True, label='Account active')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_phone(self):
        return self.normalize_indian_mobile(self.cleaned_data.get('phone'))

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirmation = cleaned.get('confirm_password')
        if password and confirmation and password != confirmation:
            self.add_error('confirm_password', 'The passwords do not match.')
        if password:
            candidate = User(
                username=cleaned.get('email') or 'new-collector',
                email=cleaned.get('email') or '',
                first_name=(cleaned.get('full_name') or '').split(' ')[0],
            )
            try:
                validate_password(password, user=candidate)
            except forms.ValidationError as exc:
                self.add_error('password', exc)
        return cleaned


class SignupForm(IndianMobileNumberMixin, UserCreationForm):
    email = forms.EmailField(
        label='Email address',
        widget=forms.EmailInput(attrs={'autocomplete': 'email', 'placeholder': 'you@example.com'}),
    )
    first_name = forms.CharField(
        max_length=80,
        label='First name',
        widget=forms.TextInput(attrs={'autocomplete': 'given-name'}),
    )
    phone = forms.CharField(
        max_length=20,
        required=True,
        label='Mobile number',
        widget=forms.TextInput(attrs={
            'type': 'tel',
            'autocomplete': 'tel',
            'inputmode': 'tel',
            'placeholder': '+91 9876543210',
        }),
    )

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email', 'phone', 'password1', 'password2')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_phone(self):
        return self.normalize_indian_mobile(self.cleaned_data.get('phone'))

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data['email'].lower()
        user.email = self.cleaned_data['email'].lower()
        user.phone = self.cleaned_data['phone']
        user.role = 'CUSTOMER'
        if commit:
            user.save()
        return user


class CustomerProfileForm(IndianMobileNumberMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'phone', 'address')
        labels = {
            'first_name': 'First name',
            'last_name': 'Last name',
            'phone': 'Mobile number',
            'address': 'Residential address',
        }
        widgets = {
            'first_name': forms.TextInput(attrs={'autocomplete': 'given-name'}),
            'last_name': forms.TextInput(attrs={'autocomplete': 'family-name'}),
            'phone': forms.TextInput(attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
                'placeholder': '+91 9876543210',
            }),
            'address': forms.Textarea(attrs={'rows': 3, 'autocomplete': 'street-address'}),
        }

    def clean_phone(self):
        return self.normalize_indian_mobile(self.cleaned_data.get('phone'))


class LoginForm(forms.Form):
    identity = forms.CharField(label='Email, Customer ID or Collector ID')
    password = forms.CharField(widget=forms.PasswordInput)


class ApplicationForm(forms.ModelForm):
    product = forms.ModelChoiceField(
        queryset=LoanProduct.objects.none(), required=False, empty_label='Select a loan product',
        help_text='Choose a product if one is available.'
    )

    class Meta:
        model = LoanApplication
        fields = [
            'address', 'date_of_birth', 'employment_type', 'occupation', 'monthly_income',
            'existing_loans', 'existing_loan_details',
            'product', 'requested_amount', 'purpose',
            'identity_document', 'address_document',
        ]
        widgets = {
            'address': forms.Textarea(attrs={'rows': 3, 'autocomplete': 'street-address'}),
            'date_of_birth': forms.DateInput(attrs={'type': 'date', 'autocomplete': 'bday'}),
            'monthly_income': forms.NumberInput(attrs={'min': '0', 'step': '0.01'}),
            'requested_amount': forms.NumberInput(attrs={'min': '1', 'step': '0.01'}),
            'existing_loan_details': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Lender, outstanding balance and EMI, if applicable'}),
            'purpose': forms.Textarea(attrs={'rows': 3}),
            'aadhaar_number': forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': '12', 'placeholder': 'Optional – 12 digits'}),
            'pan_number': forms.TextInput(attrs={'maxlength': '10', 'style': 'text-transform:uppercase', 'placeholder': 'Optional – ABCDE1234F'}),
        }

    def __init__(self, *args, customer=None, previous_application=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.previous_application = previous_application
        self.fields['product'].queryset = LoanProduct.objects.filter(active=True).order_by('name')
        for required_name in ('address', 'employment_type', 'occupation', 'monthly_income', 'purpose'):
            self.fields[required_name].required = True
        self.fields['identity_document'].label = 'Aadhaar Card Image'
        self.fields['identity_document'].required = not bool(previous_application and previous_application.identity_document)
        self.fields['identity_document'].help_text = 'Upload a new Aadhaar image only if you want to replace the saved document. JPG, JPEG or PNG; maximum 5 MB.'
        self.fields['address_document'].label = 'PAN Card Image'
        self.fields['address_document'].required = not bool(previous_application and previous_application.address_document)
        self.fields['address_document'].help_text = 'Upload a new PAN image only if you want to replace the saved document. JPG, JPEG or PNG; maximum 5 MB.'
        for name, field in self.fields.items():
            field.widget.attrs.setdefault('class', 'form-control')
        self.fields['employment_type'].widget.attrs['class'] = 'form-select'
        self.fields['existing_loans'].widget.attrs['class'] = 'form-select'
        self.fields['product'].widget.attrs['class'] = 'form-select'
        for name in ('identity_document', 'address_document'):
            self.fields[name].widget.attrs.update({'accept': '.jpg,.jpeg,.png'})
        self.fields.pop('aadhaar_number', None)
        self.fields.pop('pan_number', None)
        self.fields.pop('income_document', None)
        if customer:
            self.initial.setdefault('address', customer.address)

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get('date_of_birth')
        if not dob:
            raise forms.ValidationError('Date of birth is required.')
        today = date.today()
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        if dob > today or age < 18:
            raise forms.ValidationError('Applicant must be at least 18 years old.')
        if age > 100:
            raise forms.ValidationError('Enter a valid date of birth.')
        return dob

    def clean_aadhaar_number(self):
        value = (self.cleaned_data.get('aadhaar_number') or '').replace(' ', '').replace('-', '')
        if value and not re.fullmatch(r'\d{12}', value):
            raise forms.ValidationError('Aadhaar number must contain exactly 12 digits.')
        return value

    def clean_pan_number(self):
        value = (self.cleaned_data.get('pan_number') or '').strip().upper()
        if value and not re.fullmatch(r'[A-Z]{5}\d{4}[A-Z]', value):
            raise forms.ValidationError('Enter a valid PAN format, for example ABCDE1234F.')
        return value

    def _validate_upload(self, uploaded):
        if not uploaded:
            return uploaded
        allowed = {'.jpg', '.jpeg', '.png'}
        suffix = Path(uploaded.name).suffix.lower()
        if suffix not in allowed:
            raise forms.ValidationError('Only JPG, JPEG and PNG images are accepted.')
        if uploaded.size > 5 * 1024 * 1024:
            raise forms.ValidationError('Each document must be 5 MB or smaller.')
        head = uploaded.read(8)
        uploaded.seek(0)
        valid = (
            (suffix in {'.jpg', '.jpeg'} and head.startswith(b'\xff\xd8\xff')) or
            (suffix == '.png' and head.startswith(b'\x89PNG\r\n\x1a\n'))
        )
        if not valid:
            raise forms.ValidationError('The file content does not match its extension or is damaged.')
        return uploaded

    def clean_identity_document(self):
        return self._validate_upload(self.cleaned_data.get('identity_document'))

    def clean_address_document(self):
        return self._validate_upload(self.cleaned_data.get('address_document'))

    def clean_income_document(self):
        return self._validate_upload(self.cleaned_data.get('income_document'))

    def clean(self):
        cleaned = super().clean()
        amount = cleaned.get('requested_amount')
        duration = cleaned.get('duration')
        product = cleaned.get('product')
        if amount is not None and amount <= 0:
            self.add_error('requested_amount', 'Requested amount must be greater than zero.')
        income = cleaned.get('monthly_income')
        if income is not None and income <= 0:
            self.add_error('monthly_income', 'Enter a monthly income greater than zero.')
        if duration is not None and duration <= 0:
            self.add_error('duration', 'Duration must be at least one repayment period.')
        if product and amount is not None:
            if amount < product.min_amount or amount > product.max_amount:
                self.add_error('requested_amount', f'Selected product allows ₹{product.min_amount} to ₹{product.max_amount}.')
            if duration and (duration < product.min_duration or duration > product.max_duration):
                self.add_error('duration', f'Selected product allows {product.min_duration} to {product.max_duration} periods.')
        if cleaned.get('existing_loans') == 'NO':
            cleaned['existing_loan_details'] = ''
        return cleaned


class PaymentForm(forms.ModelForm):
    """Payment entry form with server-side loan scoping and financial validation."""
    class Meta:
        model = Payment
        fields = ['loan', 'amount', 'method', 'reference', 'notes']
        widgets = {
            'loan': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}),
            'method': forms.Select(attrs={'class': 'form-select'}),
            'reference': forms.TextInput(attrs={'class': 'form-control', 'maxlength': '120'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        loans = Loan.objects.filter(status__in=['ACTIVE', 'COMPLETED']).select_related('customer').order_by('id')
        if user and user.role == 'COLLECTOR':
            # A Collector may record collections only for loans explicitly assigned to them.
            loans = loans.filter(assigned_collector=user)
        self.fields['loan'].queryset = loans

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is not None and amount <= 0:
            raise forms.ValidationError('Payment amount must be greater than zero.')
        return amount

    def clean_reference(self):
        reference = (self.cleaned_data.get('reference') or '').strip()
        method = self.data.get('method') or getattr(self.instance, 'method', '')
        if method == 'UPI' and not reference:
            raise forms.ValidationError('Enter the UPI transaction reference / UTR.')
        if method == 'UPI' and reference:
            duplicates = Payment.objects.filter(method='UPI', reference__iexact=reference)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError('This UPI reference has already been submitted.')
        return reference

    def clean(self):
        cleaned = super().clean()
        loan = cleaned.get('loan')
        amount = cleaned.get('amount')
        if loan and amount is not None:
            if loan.status not in ('ACTIVE', 'COMPLETED'):
                self.add_error('loan', 'Only active loans can receive payments.')
            elif amount > loan.balance:
                self.add_error('amount', f'Payment cannot exceed the outstanding balance of ₹{loan.balance:.2f}.')
        return cleaned


class ApplicationReviewForm(forms.ModelForm):
    proposed_installment_amount = forms.DecimalField(
        max_digits=12, decimal_places=2, required=False, disabled=True,
        label="Calculated average installment amount (₹)",
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "readonly": "readonly"}),
    )

    class Meta:
        model = LoanApplication
        fields = ['proposed_amount', 'proposed_interest_rate', 'proposed_frequency', 'proposed_duration', 'proposed_first_due_date']
        widgets = {
            'proposed_amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '0.01'}),
            'proposed_interest_rate': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'proposed_frequency': forms.Select(attrs={'class': 'form-select'}),
            'proposed_duration': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '520', 'step': '1'}),
            'proposed_first_due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }
        labels = {
            'proposed_amount': 'Approved principal amount (₹)',
            'proposed_interest_rate': 'Weekly interest amount (₹)',
            'proposed_frequency': 'Repayment frequency',
            'proposed_duration': 'Number of weeks / installments',
            'proposed_first_due_date': 'Loan start / first due date',
        }

    def clean(self):
        cleaned = super().clean()
        principal = cleaned.get('proposed_amount')
        weekly_interest = cleaned.get('proposed_interest_rate')
        duration = cleaned.get('proposed_duration')
        if principal is not None and principal <= 0:
            self.add_error('proposed_amount', 'Principal amount must be greater than zero.')
        if weekly_interest is not None and weekly_interest < 0:
            self.add_error('proposed_interest_rate', 'Weekly interest amount cannot be negative.')
        if duration is not None and not 1 <= duration <= 520:
            self.add_error('proposed_duration', 'Duration must be between 1 and 520 installments.')
        if principal is not None and weekly_interest is not None and duration:
            total_payable = (principal + (weekly_interest * duration)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            average = (total_payable / duration).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            cleaned['proposed_installment_amount'] = average
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.proposed_installment_amount = self.cleaned_data.get('proposed_installment_amount')
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class ApplicationReviewNoteForm(forms.Form):
    note_type = forms.ChoiceField(
        choices=ApplicationReviewNote.NOTE_TYPES,
        widget=forms.Select(attrs={'class': 'form-select'}),
        initial='INTERNAL',
    )
    note = forms.CharField(
        min_length=3,
        max_length=5000,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Record enquiry findings, customer communication or internal review notes.'}),
    )


class CompanySettingsForm(forms.ModelForm):
    class Meta:
        model = CompanySettings
        fields = ("company_name", "tagline", "logo")
        widgets = {
            "company_name": forms.TextInput(attrs={"class": "form-control", "maxlength": "160"}),
            "tagline": forms.TextInput(attrs={"class": "form-control", "maxlength": "200"}),
            "logo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".png,.jpg,.jpeg,.svg"}),
        }
        help_texts = {
            "logo": "PNG, JPG, JPEG or SVG. Maximum size: 2 MB. SVG files with scripts, external links or embedded content are rejected.",
        }

class CashCollectionForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=User.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    loan = forms.ModelChoiceField(queryset=Loan.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'), widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}))
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional collection note'}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        customers = User.objects.filter(role='CUSTOMER')
        loans = Loan.objects.filter(status='ACTIVE').select_related('customer')
        if user and user.role == 'COLLECTOR':
            team_ids = {user.pk}
            if user.is_supervisor:
                group_ids = user.collector_groups.values_list('pk', flat=True)
                team_ids.update(User.objects.filter(role='COLLECTOR', collector_groups__in=group_ids).values_list('pk', flat=True))
            loans = loans.filter(assigned_collector_id__in=team_ids)
            customers = customers.filter(loans__in=loans).distinct()
        self.fields['customer'].queryset = customers.order_by('first_name', 'last_name', 'public_id')
        customer_id = self.data.get('customer') or self.initial.get('customer')
        if customer_id:
            self.fields['loan'].queryset = loans.filter(customer_id=customer_id).order_by('id')
        else:
            self.fields['loan'].queryset = loans.none()

    def clean(self):
        cleaned = super().clean()
        customer, loan, amount = cleaned.get('customer'), cleaned.get('loan'), cleaned.get('amount')
        if customer and loan and loan.customer_id != customer.pk:
            self.add_error('loan', 'Selected loan does not belong to this customer.')
        if loan and amount is not None:
            if amount > loan.balance:
                self.add_error('amount', f'Cash amount cannot exceed the outstanding balance of ₹{loan.balance:.2f}.')
        return cleaned


class LoanModificationForm(forms.Form):
    """Validate revised loan terms; the view preserves historical weeks and payments."""
    principal = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), label="Principal amount (₹)")
    total_interest = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.00"), label="Weekly interest amount (₹)")
    total_payable = forms.DecimalField(max_digits=12, decimal_places=2, required=False, disabled=True, label="Calculated total payable (₹)")
    interest_method = forms.ChoiceField(choices=[("FLAT", "Flat")], widget=forms.HiddenInput(), initial="FLAT")
    start_date = forms.DateField(label="Loan start date", widget=forms.DateInput(attrs={"type": "date"}))
    frequency = forms.ChoiceField(choices=[("WEEKLY", "Weekly"), ("MONTHLY", "Monthly")], label="Installment frequency")
    duration = forms.IntegerField(min_value=1, max_value=520, label="Total number of installments")
    installment_amount = forms.DecimalField(max_digits=12, decimal_places=2, required=False, disabled=True, label="Average installment amount (₹)")

    def __init__(self, *args, loan=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.loan = loan
        self.first_due_date = None
        if loan is not None:
            self.fields["total_interest"].label = ("Weekly interest amount (₹)" if loan.frequency == "WEEKLY" else "Per-installment interest amount (₹)")
        if loan is not None and not self.is_bound:
            ordered_rows = loan.installments.filter(is_current=True, scheduled_amount__gt=0).order_by("due_date", "number")
            next_row = next((row for row in ordered_rows if row.outstanding > 0), None)
            if next_row is None:
                next_row = ordered_rows.last()
            self.first_due_date = next_row.due_date if next_row else None
            current_week_interest = (next_row.interest_component if next_row else
                (loan.total_interest / max(1, loan.duration)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            self.initial.update({
                "principal": loan.principal,
                "total_interest": current_week_interest,
                "total_payable": loan.total_payable, "interest_method": loan.interest_method,
                "start_date": loan.start_date, "frequency": loan.frequency,
                "duration": loan.duration,
                "installment_amount": (loan.total_payable / max(1, loan.duration)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            })

    def clean(self):
        cleaned = super().clean()
        principal, weekly_interest, duration = cleaned.get("principal"), cleaned.get("total_interest"), cleaned.get("duration")
        if principal is None or weekly_interest is None or duration is None:
            return cleaned
        if self.loan is not None:
            cleaned["interest_method"] = self.loan.interest_method
        else:
            cleaned["interest_method"] = "FLAT"
        total_interest = (weekly_interest * duration).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        payout = (principal + total_interest).quantize(Decimal("0.01"))
        cleaned["weekly_interest_amount"] = weekly_interest
        cleaned["total_interest"] = total_interest
        cleaned["total_payable"] = payout
        cleaned["installment_amount"] = (payout / duration).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if self.loan is not None:
            # The view validates against preserved historical interest plus the
            # new rate for remaining weeks; this provisional full-term total is
            # not a valid comparison after one or more interest revisions.
            current_rows = self.loan.installments.filter(is_current=True)
            ordered_rows = current_rows.filter(scheduled_amount__gt=0).order_by("due_date", "number")
            next_row = next((row for row in ordered_rows if row.outstanding > 0), None)
            if next_row is None:
                next_row = ordered_rows.last()
            self.first_due_date = next_row.due_date if next_row else None
        return cleaned
