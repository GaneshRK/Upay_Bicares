from decimal import Decimal
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from .forms import PaymentForm, CashCollectionForm
from .models import ActiveCollectorAssignment, AuditLog, CollectorGroup, CollectorLoanPermission, Installment, Loan, LoanApplication, Notification, Payment, User
from .services import allocate_payment, next_payment_amount
from .storage import PrivateDocumentStorage


class PaymentAccessAndIntegrityTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer@example.test', email='customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.collector = User.objects.create_user(
            username='collector@example.test', email='collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.other_collector = User.objects.create_user(
            username='other-collector@example.test', email='other-collector@example.test',
            password='StrongOtherPass!234', role='COLLECTOR',
        )
        self.assigned_loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
            assigned_collector=self.collector,
        )
        self.unassigned_loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('500.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('50.00'),
            total_payable=Decimal('550.00'), duration=2, frequency='MONTHLY',
            assigned_collector=self.other_collector,
        )

    def test_new_customer_and_collector_public_ids_are_primary_key_based(self):
        self.assertEqual(self.customer.public_id, f'CUST{self.customer.pk:06d}')
        self.assertEqual(self.collector.public_id, f'COL{self.collector.pk:06d}')

    def test_collector_payment_form_only_lists_assigned_loans(self):
        form = PaymentForm(user=self.collector)
        self.assertEqual(list(form.fields['loan'].queryset), [self.assigned_loan])

    def test_admin_payment_form_lists_all_active_loans(self):
        admin_user = User.objects.create_superuser(
            username='admin@example.test', email='admin@example.test', password='StrongAdminPass!234'
        )
        form = PaymentForm(user=admin_user)
        self.assertEqual(set(form.fields['loan'].queryset), {self.assigned_loan, self.unassigned_loan})

    def test_payment_form_rejects_amount_above_balance(self):
        form = PaymentForm(data={
            'loan': self.assigned_loan.pk,
            'amount': '1100.01',
            'method': 'CASH',
            'reference': '',
            'notes': '',
        }, user=self.collector)
        self.assertFalse(form.is_valid())
        self.assertIn('amount', form.errors)

    def test_payment_form_rejects_zero_or_negative_amount(self):
        form = PaymentForm(data={
            'loan': self.assigned_loan.pk,
            'amount': '0.00',
            'method': 'CASH',
            'reference': '',
            'notes': '',
        }, user=self.collector)
        self.assertFalse(form.is_valid())
        self.assertIn('amount', form.errors)

    def test_collector_cannot_select_another_collectors_loan(self):
        form = PaymentForm(data={
            'loan': self.unassigned_loan.pk,
            'amount': '10.00',
            'method': 'CASH',
            'reference': '',
            'notes': '',
        }, user=self.collector)
        self.assertFalse(form.is_valid())
        self.assertIn('loan', form.errors)


    def test_duplicate_upi_reference_is_rejected(self):
        Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('10.00'),
            method='UPI', reference='UPIREF123', status='PENDING',
        )
        form = PaymentForm(data={
            'loan': self.assigned_loan.pk,
            'amount': '10.00',
            'method': 'UPI',
            'reference': 'upiref123',
            'notes': '',
        }, user=self.collector)
        self.assertFalse(form.is_valid())
        self.assertIn('reference', form.errors)

    def test_verified_payment_cannot_be_allocated_twice(self):
        installment = Installment.objects.create(
            loan=self.assigned_loan, number=1, due_date=self.assigned_loan.start_date,
            scheduled_amount=Decimal('100.00'),
        )
        payment = Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('100.00'),
            method='CASH', status='VERIFIED',
        )
        allocate_payment(payment)
        with self.assertRaises(ValidationError):
            allocate_payment(payment)
        self.assertEqual(payment.allocations.count(), 1)

    def test_payment_amount_cannot_be_changed_after_creation(self):
        payment = Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING',
        )
        payment.amount = Decimal('20.00')
        with self.assertRaises(ValidationError):
            payment.save()

    def test_verified_payment_cannot_be_reopened_to_pending(self):
        payment = Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='VERIFIED',
        )
        payment.status = 'PENDING'
        with self.assertRaises(ValidationError):
            payment.save()

    def test_payment_record_cannot_be_deleted(self):
        payment = Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING',
        )
        with self.assertRaises(ValidationError):
            payment.delete()

    def test_audit_log_is_append_only(self):
        entry = AuditLog.objects.create(action='TEST', entity='Payment', entity_id='1')
        with self.assertRaises(ValidationError):
            entry.delete()

    def test_verified_payment_must_be_fully_allocated(self):
        Installment.objects.create(
            loan=self.assigned_loan, number=1, due_date=self.assigned_loan.start_date,
            scheduled_amount=Decimal('25.00'),
        )
        payment = Payment.objects.create(
            loan=self.assigned_loan, customer=self.customer, amount=Decimal('50.00'),
            method='CASH', status='VERIFIED',
        )
        with self.assertRaises(ValidationError):
            allocate_payment(payment)
        self.assertEqual(payment.allocations.count(), 0)

    def test_logout_requires_post(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('logout'))
        self.assertEqual(response.status_code, 405)

    def test_private_document_storage_has_no_public_url(self):
        storage = PrivateDocumentStorage()
        with self.assertRaises(ValueError):
            storage.url('applications/identity/test.pdf')


class NextPaymentAmountTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='emi-customer@example.test', email='emi-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=3, frequency='MONTHLY',
        )
        self.first = Installment.objects.create(
            loan=self.loan, number=1, due_date=self.loan.start_date,
            scheduled_amount=Decimal('428.00'),
        )
        self.second = Installment.objects.create(
            loan=self.loan, number=2, due_date=self.loan.start_date + timedelta(days=30),
            scheduled_amount=Decimal('428.00'),
        )
        self.third = Installment.objects.create(
            loan=self.loan, number=3, due_date=self.loan.start_date + timedelta(days=60),
            scheduled_amount=Decimal('244.00'),
        )

    def test_initial_next_payment_is_first_installment_amount(self):
        self.assertEqual(next_payment_amount(self.loan), Decimal('428.00'))

    def test_short_payment_carries_shortfall_into_next_payment(self):
        payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('400.00'),
            method='CASH', status='VERIFIED',
        )
        allocate_payment(payment)
        self.assertEqual(self.first.outstanding, Decimal('28.00'))
        self.assertEqual(next_payment_amount(self.loan), Decimal('456.00'))

    def test_extra_payment_reduces_next_installment_amount(self):
        payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('500.00'),
            method='CASH', status='VERIFIED',
        )
        allocate_payment(payment)
        self.assertEqual(self.first.outstanding, Decimal('0.00'))
        self.assertEqual(self.second.outstanding, Decimal('356.00'))
        self.assertEqual(next_payment_amount(self.loan), Decimal('356.00'))


class CustomerUpiIntentFlowTests(TestCase):
    def setUp(self):
        from .models import ActiveCollectorAssignment
        self.customer = User.objects.create_user(
            username='upi-customer@example.test', email='upi-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.collector = User.objects.create_user(
            username='upi-collector@example.test', email='upi-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
            first_name='Receiving', last_name='Collector', upi_id='receiver@upi', upi_approved=True,
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
        )
        self.assignment = ActiveCollectorAssignment.objects.create(
            collector=self.collector, upi_id_snapshot='receiver@upi',
        )
        self.client.login(username='upi-customer@example.test', password='StrongCustomerPass!234')
        self.url = reverse('customer_loan_payment', args=[self.loan.pk])

    def test_first_step_shows_confirmation_and_does_not_create_payment(self):
        response = self.client.post(self.url, {'amount': '428.00'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Confirm your payment')
        self.assertContains(response, 'receiver@upi')
        self.assertContains(response, 'upi://pay?')
        # UPI apps differ in how they parse '+' in query values; use %20 for spaces.
        self.assertContains(response, 'pn=Receiving%20Collector')
        self.assertContains(response, 'tn=UPAY%20loan%20LN')
        self.assertNotContains(response, 'Receiving+Collector')
        self.assertEqual(Payment.objects.count(), 0)

    def test_return_submission_allows_missing_utr_and_keeps_payment_pending(self):
        from django.core import signing
        response = self.client.post(self.url, {'amount': '428.00'})
        token = response.context['intent_token']
        response = self.client.post(self.url, {
            'intent_token': token,
            'amount_paid': '428.00',
            'reference': '',
        })
        self.assertRedirects(response, reverse('customer_loans'))
        payment = Payment.objects.get()
        self.assertEqual(payment.status, 'PENDING')
        self.assertEqual(payment.reference, '')
        self.assertEqual(payment.amount, Decimal('428.00'))
        self.assertEqual(payment.receiving_collector, self.collector)
        self.assertEqual(payment.receiving_upi_id, 'receiver@upi')

    def test_same_signed_intent_cannot_be_submitted_twice(self):
        response = self.client.post(self.url, {'amount': '428.00'})
        token = response.context['intent_token']
        payload = {'intent_token': token, 'amount_paid': '428.00', 'reference': ''}
        self.client.post(self.url, payload)
        self.client.post(self.url, payload)
        self.assertEqual(Payment.objects.count(), 1)

    def test_returned_amount_cannot_exceed_remaining_loan_balance(self):
        response = self.client.post(self.url, {'amount': '428.00'})
        token = response.context['intent_token']
        response = self.client.post(self.url, {
            'intent_token': token, 'amount_paid': '1100.01', 'reference': '',
        })
        self.assertRedirects(response, reverse('customer_loans'))
        self.assertEqual(Payment.objects.count(), 0)


class SupervisingCollectorAndPaymentVerificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='team-customer@example.test', email='team-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.supervisor = User.objects.create_user(
            username='supervisor@example.test', email='supervisor@example.test',
            password='StrongSupervisorPass!234', role='COLLECTOR', is_supervisor=True,
        )
        self.member = User.objects.create_user(
            username='member@example.test', email='member@example.test',
            password='StrongMemberPass!234', role='COLLECTOR',
        )
        self.outsider = User.objects.create_user(
            username='outsider@example.test', email='outsider@example.test',
            password='StrongOutsiderPass!234', role='COLLECTOR',
        )
        self.group = CollectorGroup.objects.create(name='North Team')
        self.group.members.add(self.supervisor, self.member)
        self.supervisor_permissions = CollectorLoanPermission.objects.create(
            collector=self.supervisor, can_view_applications=True,
            can_review_applications=True, can_approve_applications=True,
            can_verify_payments=True,
        )
        self.member_permissions = CollectorLoanPermission.objects.create(collector=self.member)
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=1, frequency='MONTHLY',
            assigned_collector=self.member,
        )
        self.application = LoanApplication.objects.create(
            customer=self.customer, requested_amount=Decimal('1000.00'),
            duration=12, frequency='MONTHLY', assigned_collector=self.member,
        )

    def test_supervisor_sees_applications_assigned_to_group_members(self):
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse('applications'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.application.application_id)
        detail = self.client.get(reverse('application_detail', args=[self.application.pk]))
        self.assertEqual(detail.status_code, 200)

    def test_supervisor_can_approve_group_application_when_enabled(self):
        self.client.force_login(self.supervisor)
        response = self.client.post(reverse('application_decision', args=[self.application.pk]), {
            'decision': 'approve', 'note': 'Reviewed by supervising Collector',
        })
        self.assertEqual(response.status_code, 302)
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, 'ACTIVE')
        self.assertEqual(self.application.approved_by_id, self.supervisor.pk)
        self.assertIsNotNone(self.application.activated_at)
        sanctioned_loan = Loan.objects.get(application=self.application)
        self.assertEqual(sanctioned_loan.customer_id, self.customer.pk)
        self.assertEqual(sanctioned_loan.installments.count(), self.application.duration)
        self.assertTrue(Notification.objects.filter(user=self.customer, title='Loan approved and sanctioned').exists())

    def test_supervisor_can_view_and_approve_unassigned_application(self):
        unassigned = LoanApplication.objects.create(
            customer=self.customer, requested_amount=Decimal('750.00'),
            duration=6, frequency='MONTHLY',
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse('application_detail', args=[unassigned.pk]))
        self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse('application_decision', args=[unassigned.pk]), {
            'decision': 'approve', 'note': 'Reviewed by supervising Collector',
        })
        self.assertEqual(response.status_code, 302)
        unassigned.refresh_from_db()
        self.assertEqual(unassigned.status, 'ACTIVE')
        self.assertIsNotNone(unassigned.activated_at)
        sanctioned_loan = Loan.objects.get(application=unassigned)
        self.assertEqual(sanctioned_loan.assigned_collector_id, self.supervisor.pk)
        self.assertEqual(sanctioned_loan.installments.count(), unassigned.duration)

    def test_supervisor_cannot_access_application_outside_group(self):
        outside = LoanApplication.objects.create(
            customer=self.customer, requested_amount=Decimal('500.00'),
            duration=6, frequency='MONTHLY', assigned_collector=self.outsider,
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse('application_detail', args=[outside.pk]))
        self.assertEqual(response.status_code, 403)

    def test_collector_payment_verification_requires_explicit_permission(self):
        installment = Installment.objects.create(
            loan=self.loan, number=1, due_date=self.loan.start_date,
            scheduled_amount=Decimal('50.00'),
        )
        payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.member,
            amount=Decimal('50.00'), method='UPI', status='PENDING',
        )
        self.member_permissions.can_verify_payments = False
        self.member_permissions.save()
        self.client.force_login(self.member)
        response = self.client.post(reverse('verify_payment', args=[payment.pk]), {'decision': 'verify'})
        self.assertEqual(response.status_code, 403)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'PENDING')

    def test_authorized_supervisor_can_verify_group_payment(self):
        Installment.objects.create(
            loan=self.loan, number=1, due_date=self.loan.start_date,
            scheduled_amount=Decimal('50.00'),
        )
        payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.member,
            amount=Decimal('50.00'), method='UPI', status='PENDING',
        )
        self.client.force_login(self.supervisor)
        response = self.client.post(reverse('verify_payment', args=[payment.pk]), {'decision': 'verify'})
        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'VERIFIED')
        self.assertEqual(payment.verified_by_id, self.supervisor.pk)
        self.assertEqual(payment.allocations.aggregate(total=Sum('amount'))['total'], Decimal('50.00'))

    def test_collector_payment_list_only_shows_own_or_team_records(self):
        own_payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.member,
            amount=Decimal('10.00'), method='UPI', status='PENDING',
        )
        other_payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.outsider,
            amount=Decimal('10.00'), method='UPI', status='PENDING',
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse('payments'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'PAY{own_payment.pk:07d}')
        self.assertContains(response, 'Recorded by: Customer')
        self.assertNotContains(response, f'PAY{other_payment.pk:07d}')


class CashCollectionWorkflowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='cash-customer@test.local', email='cash-customer@test.local', password='StrongCustomerPass!234', role='CUSTOMER')
        self.collector = User.objects.create_user(username='cash-collector@test.local', email='cash-collector@test.local', password='StrongCollectorPass!234', role='COLLECTOR')
        self.loan = Loan.objects.create(customer=self.customer, principal=Decimal('1000.00'), total_interest=Decimal('100.00'), total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY', assigned_collector=self.collector)
        Installment.objects.create(loan=self.loan, number=1, due_date=timezone.localdate(), scheduled_amount=Decimal('550.00'))
        Installment.objects.create(loan=self.loan, number=2, due_date=timezone.localdate() + timedelta(days=30), scheduled_amount=Decimal('550.00'))

    def test_cash_form_lists_only_customers_with_assigned_active_loans(self):
        form = CashCollectionForm(user=self.collector)
        self.assertEqual(list(form.fields['customer'].queryset), [self.customer])
        self.assertFalse(form.fields['loan'].queryset.exists())

    def test_cash_form_requires_loan_to_belong_to_selected_customer(self):
        form = CashCollectionForm(data={'customer': self.customer.pk, 'loan': self.loan.pk, 'amount': '100.00', 'notes': ''}, user=self.collector)
        self.assertTrue(form.is_valid(), form.errors)

    def test_cash_collection_is_pending_until_verification_and_then_updates_emi_ledger(self):
        self.client.force_login(self.collector)
        response = self.client.post(reverse('cash_collection'), {'customer': self.customer.pk, 'loan': self.loan.pk, 'amount': '100.00', 'notes': 'Cash received'})
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get(method='CASH', recorded_by=self.collector)
        self.assertEqual(payment.status, 'PENDING')
        self.assertEqual(self.loan.installments.first().paid, Decimal('0.00'))
        permission, _ = CollectorLoanPermission.objects.get_or_create(collector=self.collector)
        permission.can_verify_payments = True
        permission.save()
        self.client.post(reverse('verify_payment', args=[payment.pk]), {'decision': 'verify'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'VERIFIED')
        self.assertEqual(self.loan.installments.first().paid, Decimal('100.00'))
        self.assertEqual(next_payment_amount(self.loan), Decimal('1000.00'))


class PaymentReceiptAccessTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='receipt-customer@test.local', email='receipt-customer@test.local', password='StrongCustomerPass!234', role='CUSTOMER')
        self.other_customer = User.objects.create_user(username='other-receipt@test.local', email='other-receipt@test.local', password='StrongCustomerPass!234', role='CUSTOMER')
        self.collector = User.objects.create_user(username='receipt-collector@test.local', email='receipt-collector@test.local', password='StrongCollectorPass!234', role='COLLECTOR')
        self.loan = Loan.objects.create(customer=self.customer, principal=Decimal('1000.00'), total_interest=Decimal('100.00'), total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY', assigned_collector=self.collector)
        self.payment = Payment.objects.create(loan=self.loan, customer=self.customer, receiving_collector=self.collector, amount=Decimal('100.00'), method='CASH', status='VERIFIED', recorded_by=self.collector, verified_by=self.collector, verified_at=timezone.now())

    def test_customer_can_download_own_verified_receipt(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('payment_receipt', args=[self.payment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(self.payment.payment_id, response['Content-Disposition'])

    def test_customer_cannot_download_another_customers_receipt(self):
        self.client.force_login(self.other_customer)
        response = self.client.get(reverse('payment_receipt', args=[self.payment.pk]))
        self.assertEqual(response.status_code, 403)

    def test_collector_cannot_download_receipt_outside_collection_scope(self):
        outsider = User.objects.create_user(username='outsider@test.local', email='outsider@test.local', password='StrongCollectorPass!234', role='COLLECTOR')
        self.client.force_login(outsider)
        response = self.client.get(reverse('payment_receipt', args=[self.payment.pk]))
        self.assertEqual(response.status_code, 403)

    def test_pending_payment_has_no_final_receipt(self):
        # Create a separate pending record; verified records are immutable through the model.
        pending = Payment.objects.create(loan=self.loan, customer=self.customer, receiving_collector=self.collector, amount=Decimal('50.00'), method='CASH', status='PENDING', recorded_by=self.collector)
        self.client.force_login(self.customer)
        response = self.client.get(reverse('payment_receipt', args=[pending.pk]))
        self.assertEqual(response.status_code, 403)


class FinancialReportScopeTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='report-customer@example.test', email='report-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.collector = User.objects.create_user(
            username='report-collector@example.test', email='report-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.other_collector = User.objects.create_user(
            username='report-other@example.test', email='report-other@example.test',
            password='StrongOtherPass!234', role='COLLECTOR',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
            assigned_collector=self.collector,
        )
        self.today = timezone.now()
        Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.collector,
            recorded_by=self.collector, amount=Decimal('100.00'), method='CASH',
            status='VERIFIED', verified_at=self.today,
        )
        Payment.objects.create(
            loan=self.loan, customer=self.customer, receiving_collector=self.other_collector,
            recorded_by=self.other_collector, amount=Decimal('200.00'), method='UPI',
            status='VERIFIED', verified_at=self.today,
        )

    def test_collector_report_is_limited_to_own_collection_scope(self):
        self.client.force_login(self.collector)
        response = self.client.get(reverse('reports'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total'], Decimal('100.00'))
        self.assertEqual(response.context['payments'].count(), 1)
        self.assertEqual(len(response.context['loan_rows']), 1)

    def test_admin_report_includes_all_collections(self):
        admin_user = User.objects.create_superuser(
            username='report-admin@example.test', email='report-admin@example.test',
            password='StrongAdminPass!234',
        )
        self.client.force_login(admin_user)
        response = self.client.get(reverse('reports'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total'], Decimal('300.00'))
        self.assertEqual(response.context['payments'].count(), 2)



class AuditAndSecurityManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='audit-admin@example.test', email='audit-admin@example.test',
            password='StrongAuditAdmin!234',
        )
        self.customer = User.objects.create_user(
            username='audit-customer@example.test', email='audit-customer@example.test',
            password='StrongAuditCustomer!234', role='CUSTOMER',
        )

    def test_customer_cannot_access_audit_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('audit_logs'))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(AuditLog.objects.filter(actor=self.customer, action='ACCESS_DENIED').exists())

    def test_admin_can_filter_audit_events(self):
        AuditLog.objects.create(actor=self.customer, action='LOGIN_SUCCESS', entity='User', entity_id=str(self.customer.pk))
        AuditLog.objects.create(actor=self.customer, action='PAYMENT_VERIFIED', entity='Payment', entity_id='44')
        self.client.force_login(self.admin)
        response = self.client.get(reverse('audit_logs'), {'action': 'LOGIN', 'entity': 'User'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_count'], 1)

    def test_successful_login_and_logout_are_audited(self):
        login_response = self.client.post(reverse('login'), {
            'identity': self.customer.email,
            'password': 'StrongAuditCustomer!234',
        })
        self.assertEqual(login_response.status_code, 302)
        self.assertTrue(AuditLog.objects.filter(actor=self.customer, action='LOGIN_SUCCESS').exists())
        logout_response = self.client.post(reverse('logout'))
        self.assertEqual(logout_response.status_code, 302)
        self.assertTrue(AuditLog.objects.filter(actor=self.customer, action='LOGOUT').exists())

    def test_failed_login_does_not_store_password(self):
        self.client.post(reverse('login'), {'identity': self.customer.email, 'password': 'WrongSecret!234'})
        entry = AuditLog.objects.get(action='LOGIN_FAILED')
        self.assertNotIn('password', str(entry.details).lower())


class CrossRoleWorkflowIntegrationTests(TestCase):
    """Regression coverage for customer/collector/admin portal boundaries."""

    def setUp(self):
        self.customer = User.objects.create_user(
            username='flow-customer@example.test', email='flow-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.other_customer = User.objects.create_user(
            username='other-flow-customer@example.test', email='other-flow-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.collector = User.objects.create_user(
            username='flow-collector@example.test', email='flow-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.team_collector = User.objects.create_user(
            username='team-flow-collector@example.test', email='team-flow-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.other_collector = User.objects.create_user(
            username='outside-flow-collector@example.test', email='outside-flow-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.admin = User.objects.create_superuser(
            username='flow-admin@example.test', email='flow-admin@example.test',
            password='StrongAdminPass!234',
        )
        self.group = CollectorGroup.objects.create(name='Integration Test Team')
        self.group.members.add(self.collector, self.team_collector)
        self.collector.is_supervisor = True
        self.collector.save(update_fields=['is_supervisor'])
        self.team_loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
            assigned_collector=self.team_collector,
        )
        self.outside_loan = Loan.objects.create(
            customer=self.other_customer, principal=Decimal('500.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('50.00'),
            total_payable=Decimal('550.00'), duration=2, frequency='MONTHLY',
            assigned_collector=self.other_collector,
        )

    def test_customer_can_view_own_statement_but_not_another_customers(self):
        self.client.force_login(self.customer)
        own = self.client.get(reverse('loan_statement', args=[self.team_loan.pk]))
        other = self.client.get(reverse('loan_statement', args=[self.outside_loan.pk]))
        self.assertEqual(own.status_code, 200)
        self.assertEqual(other.status_code, 403)

    def test_supervisor_can_view_group_member_statement(self):
        self.client.force_login(self.collector)
        response = self.client.get(reverse('loan_statement', args=[self.team_loan.pk]))
        self.assertEqual(response.status_code, 200)

    def test_collector_cannot_view_outside_team_statement(self):
        self.client.force_login(self.collector)
        response = self.client.get(reverse('loan_statement', args=[self.outside_loan.pk]))
        self.assertEqual(response.status_code, 403)

    def test_admin_can_view_any_statement(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('loan_statement', args=[self.outside_loan.pk]))
        self.assertEqual(response.status_code, 200)

    def test_customer_notification_inbox_is_private(self):
        own = Notification.objects.create(user=self.customer, title='Own', message='Own notification')
        other_notification = Notification.objects.create(user=self.other_customer, title='Private', message='Not yours')
        self.client.force_login(self.customer)
        response = self.client.get(reverse('notifications'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Own notification')
        self.assertNotContains(response, 'Not yours')
        forbidden = self.client.post(reverse('mark_notification_read', args=[other_notification.pk]))
        self.assertIn(forbidden.status_code, (403, 404))
        own.refresh_from_db()
        self.assertFalse(own.read)

    def test_collector_payment_scope_includes_group_but_not_other_collectors(self):
        team_payment = Payment.objects.create(
            loan=self.team_loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING', recorded_by=self.team_collector,
        )
        outside_payment = Payment.objects.create(
            loan=self.outside_loan, customer=self.other_customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING', recorded_by=self.other_collector,
        )
        self.client.force_login(self.collector)
        response = self.client.get(reverse('payments'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, team_payment.payment_id)
        self.assertNotContains(response, outside_payment.payment_id)

    def test_pending_payment_does_not_reduce_loan_balance(self):
        Installment.objects.create(
            loan=self.team_loan, number=1, due_date=self.team_loan.start_date,
            scheduled_amount=Decimal('550.00'),
        )
        Payment.objects.create(
            loan=self.team_loan, customer=self.customer, amount=Decimal('100.00'),
            method='CASH', status='PENDING', recorded_by=self.team_collector,
        )
        self.assertEqual(self.team_loan.balance, Decimal('1100.00'))
        self.assertEqual(self.team_loan.paid_amount, Decimal('0.00'))

    def test_admin_verification_allocates_payment_and_notifies_customer(self):
        installment = Installment.objects.create(
            loan=self.team_loan, number=1, due_date=self.team_loan.start_date,
            scheduled_amount=Decimal('550.00'),
        )
        payment = Payment.objects.create(
            loan=self.team_loan, customer=self.customer, amount=Decimal('100.00'),
            method='CASH', status='PENDING', recorded_by=self.team_collector,
        )
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('verify_payment', args=[payment.pk]), {'decision': 'verify'}
        )
        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        installment.refresh_from_db()
        self.assertEqual(payment.status, 'VERIFIED')
        self.assertEqual(installment.paid, Decimal('100.00'))
        self.assertTrue(Notification.objects.filter(user=self.customer, title__startswith='Payment').exists())

    def test_collector_without_verification_permission_cannot_verify_payment(self):
        payment = Payment.objects.create(
            loan=self.team_loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING', recorded_by=self.team_collector,
        )
        CollectorLoanPermission.objects.create(collector=self.collector, can_verify_payments=False)
        self.client.force_login(self.collector)
        response = self.client.post(
            reverse('verify_payment', args=[payment.pk]), {'decision': 'verify'}
        )
        self.assertEqual(response.status_code, 403)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'PENDING')


class ProductionReadinessEndpointTests(TestCase):
    def test_health_endpoint_reports_database_readiness(self):
        response = self.client.get(reverse('health'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')
        self.assertEqual(response.json()['database'], 'connected')


class ApprovalSanctionAndPaymentVerificationRegressionTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='sanction-customer@example.test', email='sanction-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.admin = User.objects.create_superuser(
            username='sanction-admin@example.test', email='sanction-admin@example.test',
            password='StrongAdminPass!234',
        )

    def test_approving_application_creates_loan_and_emi_schedule_immediately(self):
        application = LoanApplication.objects.create(
            customer=self.customer, requested_amount=Decimal('1200.00'),
            duration=3, frequency='MONTHLY',
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('application_decision', kwargs={'pk': application.pk}),
            {'decision': 'approve', 'note': 'Approved after review'},
        )

        application.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(application.status, 'ACTIVE')
        self.assertIsNotNone(application.approved_at)
        self.assertIsNotNone(application.activated_at)
        loan = Loan.objects.get(application=application)
        self.assertEqual(loan.customer, self.customer)
        self.assertEqual(loan.principal, Decimal('1200.00'))
        self.assertEqual(loan.installments.count(), 3)
        self.assertEqual(
            sum((row.scheduled_amount for row in loan.installments.all()), Decimal('0.00')),
            loan.total_payable,
        )
        self.assertTrue(Notification.objects.filter(
            user=self.customer, title='Loan approved and sanctioned',
        ).exists())

    def test_payment_verify_decision_allocates_and_notifies_customer(self):
        loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
        )
        Installment.objects.create(
            loan=loan, number=1, due_date=loan.start_date,
            scheduled_amount=Decimal('550.00'),
        )
        Installment.objects.create(
            loan=loan, number=2, due_date=loan.start_date + timedelta(days=30),
            scheduled_amount=Decimal('550.00'),
        )
        payment = Payment.objects.create(
            loan=loan, customer=self.customer, amount=Decimal('100.00'),
            method='UPI', reference='TEST-UPI-VERIFY-100', status='PENDING',
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('verify_payment', kwargs={'pk': payment.pk}),
            {'decision': 'verify'},
        )

        payment.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(payment.status, 'VERIFIED')
        self.assertEqual(payment.allocations.count(), 1)
        self.assertEqual(payment.allocations.get().amount, Decimal('100.00'))
        self.assertTrue(Notification.objects.filter(
            user=self.customer, title='Payment Verified',
        ).exists())

    def test_collector_with_approval_permission_can_sanction_without_legacy_activate_permission(self):
        from .models import CollectorLoanPermission
        collector = User.objects.create_user(
            username='approving-collector@example.test', email='approving-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        CollectorLoanPermission.objects.create(
            collector=collector, can_view_applications=True,
            can_approve_applications=True, can_activate_loans=False,
        )
        application = LoanApplication.objects.create(
            customer=self.customer, assigned_collector=collector,
            requested_amount=Decimal('900.00'), duration=3, frequency='WEEKLY',
        )
        self.client.force_login(collector)

        response = self.client.post(
            reverse('application_decision', kwargs={'pk': application.pk}),
            {'decision': 'approve'},
        )

        application.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(application.status, 'ACTIVE')
        self.assertTrue(Loan.objects.filter(application=application).exists())
