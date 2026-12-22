from decimal import Decimal
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from .forms import PaymentForm, CashCollectionForm, CollectorCreationForm
from .models import ActiveCollectorAssignment, AuditLog, CollectorGroup, CollectorLoanPermission, Installment, Loan, LoanApplication, Notification, Payment, PaymentAllocation, SystemConfiguration, User
from .services import allocate_payment, next_payment_amount, sync_loan_repayment_status, weekly_collection_status, send_weekly_collection_notifications, update_weekly_collection_notifications
from .storage import PrivateDocumentStorage


class ExplicitLoanEditPermissionTests(TestCase):
    def test_loan_edit_permission_requires_an_explicit_admin_audit_grant(self):
        collector = User.objects.create_user(
            username='loan-editor@example.test', email='loan-editor@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        admin_user = User.objects.create_superuser(
            username='permission-admin@example.test', email='permission-admin@example.test',
            password='StrongAdminPass!234',
        )
        permission = CollectorLoanPermission.objects.create(collector=collector, can_modify_terms=True)
        from apps.core.views import _collector_permission_state

        # A legacy/default permission row is not enough to authorize loan edits.
        self.assertFalse(_collector_permission_state(collector)['can_modify_terms'])
        AuditLog.objects.create(
            actor=admin_user, action='COLLECTOR_ACCESS_PERMISSIONS_UPDATED',
            entity='CollectorLoanPermission', entity_id=str(permission.pk),
            details={'collector_id': collector.pk, 'can_modify_terms': True},
        )
        self.assertTrue(_collector_permission_state(collector)['can_modify_terms'])

        member = User.objects.create_user(
            username='loan-editor-member@example.test', email='loan-editor-member@example.test',
            password='StrongMemberPass!234', role='COLLECTOR',
        )
        group = CollectorGroup.objects.create(name='Loan Editors Group')
        group.members.add(collector, member)
        from apps.core.views import _collector_loan_edit_scope_ids
        self.assertEqual(_collector_loan_edit_scope_ids(collector), {collector.pk, member.pk})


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


@override_settings(DUMMY_CHECKOUT_ENABLED=True)
class CustomerDummyCheckoutTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='dummy-customer@example.test', email='dummy-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.other_customer = User.objects.create_user(
            username='dummy-other@example.test', email='dummy-other@example.test',
            password='StrongOtherPass!234', role='CUSTOMER',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('100.00'),
            total_payable=Decimal('1100.00'), duration=2, frequency='MONTHLY',
        )
        Installment.objects.create(
            loan=self.loan, number=1, due_date=timezone.localdate(),
            scheduled_amount=Decimal('550.00'),
        )
        Installment.objects.create(
            loan=self.loan, number=2, due_date=timezone.localdate() + timedelta(days=30),
            scheduled_amount=Decimal('550.00'),
        )
        self.client.force_login(self.customer)
        self.url = reverse('customer_loan_payment', args=[self.loan.pk])

    def _create_checkout(self, amount='428.00'):
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        payload = {'checkout_token': page.context['checkout_token'], 'amount': amount}
        review = self.client.post(self.url, payload)
        self.assertEqual(review.status_code, 200)
        self.assertTemplateUsed(review, 'customer/payment_confirm.html')
        return self.client.post(self.url, {**payload, 'confirm_payment': 'yes'})

    def test_amount_entry_page_does_not_require_collector_upi(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter Payment Amount')
        self.assertContains(response, 'Review Payment')
        self.assertNotContains(response, 'receiver@upi')
        self.assertEqual(Payment.objects.count(), 0)

    def test_valid_amount_creates_pending_attempt_and_redirects_to_checkout(self):
        response = self._create_checkout('428.00')
        payment = Payment.objects.get()
        self.assertRedirects(response, reverse('dummy_checkout', args=[payment.pk]))
        self.assertEqual(payment.status, 'PENDING')
        self.assertEqual(payment.amount, Decimal('428.00'))
        self.assertEqual(payment.method, 'OTHER')
        self.assertTrue(payment.reference.startswith('DUMMY-'))
        self.assertIn('TEST ONLY', payment.notes)

    def test_zero_negative_and_over_balance_amounts_are_rejected(self):
        for amount in ('0', '-1', '1100.01'):
            page = self.client.get(self.url)
            response = self.client.post(self.url, {'checkout_token': page.context['checkout_token'], 'amount': amount})
            self.assertRedirects(response, self.url)
        self.assertEqual(Payment.objects.count(), 0)

    def test_simulated_success_remains_pending_and_does_not_reduce_balance(self):
        self._create_checkout('428.00')
        payment = Payment.objects.get()
        response = self.client.post(reverse('dummy_checkout', args=[payment.pk]), {'result': 'success'})
        self.assertRedirects(response, reverse('dummy_checkout_result', args=[payment.pk]))
        payment.refresh_from_db()
        self.loan.refresh_from_db()
        self.assertEqual(payment.status, 'PENDING')
        self.assertEqual(self.loan.balance, Decimal('1100.00'))
        self.assertTrue(payment.notes.endswith('DUMMY_CHECKOUT_RESULT:SIMULATED_SUCCESS'))

    def test_simulated_pending_remains_pending(self):
        self._create_checkout('100.00')
        payment = Payment.objects.get()
        self.client.post(reverse('dummy_checkout', args=[payment.pk]), {'result': 'pending'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'PENDING')
        self.assertIn('SIMULATED_PENDING', payment.notes)

    def test_simulated_failure_is_rejected_and_does_not_reduce_balance(self):
        self._create_checkout('100.00')
        payment = Payment.objects.get()
        self.client.post(reverse('dummy_checkout', args=[payment.pk]), {'result': 'failure'})
        payment.refresh_from_db()
        self.loan.refresh_from_db()
        self.assertEqual(payment.status, 'REJECTED')
        self.assertEqual(self.loan.balance, Decimal('1100.00'))

    def test_checkout_result_cannot_be_changed_or_replayed(self):
        self._create_checkout('100.00')
        payment = Payment.objects.get()
        checkout_url = reverse('dummy_checkout', args=[payment.pk])
        self.client.post(checkout_url, {'result': 'success'})
        response = self.client.post(checkout_url, {'result': 'failure'})
        self.assertRedirects(response, reverse('dummy_checkout_result', args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'PENDING')
        self.assertIn('SIMULATED_SUCCESS', payment.notes)
        self.assertNotIn('SIMULATED_FAILURE', payment.notes)

    def test_customer_cannot_open_another_customers_checkout(self):
        self._create_checkout('100.00')
        payment = Payment.objects.get()
        self.client.force_login(self.other_customer)
        response = self.client.get(reverse('dummy_checkout', args=[payment.pk]))
        self.assertEqual(response.status_code, 404)

    def test_amount_requires_explicit_confirmation_and_duplicate_confirmation_reuses_attempt(self):
        page = self.client.get(self.url)
        payload = {'checkout_token': page.context['checkout_token'], 'amount': '100.00'}
        review = self.client.post(self.url, payload)
        self.assertEqual(review.status_code, 200)
        self.assertEqual(Payment.objects.count(), 0)
        confirmed_payload = {**payload, 'confirm_payment': 'yes'}
        first = self.client.post(self.url, confirmed_payload)
        second = self.client.post(self.url, confirmed_payload)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(first.url, second.url)

    def test_customer_portal_pay_now_is_not_dependent_on_active_collector(self):
        response = self.client.get(reverse('customer_loans'))
        self.assertContains(response, 'Pay Now')
        self.assertNotContains(response, 'Online payment is temporarily unavailable')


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

    def test_customer_cannot_access_detailed_loan_statement_or_pdf(self):
        self.client.force_login(self.customer)
        own = self.client.get(reverse('loan_statement', args=[self.team_loan.pk]))
        own_pdf = self.client.get(reverse('loan_statement', args=[self.team_loan.pk]) + '?format=pdf')
        other = self.client.get(reverse('loan_statement', args=[self.outside_loan.pk]))
        self.assertEqual(own.status_code, 403)
        self.assertEqual(own_pdf.status_code, 403)
        self.assertEqual(other.status_code, 403)

    def test_customer_my_loans_shows_only_allowed_loan_summary_fields(self):
        weekly_loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('2000.00'),
            annual_rate=Decimal('12.00'), total_interest=Decimal('200.00'),
            total_payable=Decimal('2200.00'), duration=12, frequency='WEEKLY',
        )
        Installment.objects.create(
            loan=weekly_loan, number=1, due_date=timezone.localdate() + timedelta(days=7),
            scheduled_amount=Decimal('175.00'),
        )
        self.client.force_login(self.customer)
        response = self.client.get(reverse('customer_loans'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Principal Amount')
        self.assertContains(response, 'Weekly Installment Amount')
        self.assertContains(response, 'Current Outstanding')
        self.assertContains(response, 'Pay Now')
        for forbidden in ('Total repayment', 'Total Payable', 'Interest Amount', 'Interest Rate',
                          'Upcoming Installment', 'Paid Installment', 'Recent payment history',
                          'View repayment schedule', 'View account statement', 'Download PDF',
                          'Active Collector', 'Personal UPI'):
            self.assertNotContains(response, forbidden)

    def test_customer_dashboard_does_not_show_paid_or_total_balance_aggregates(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Principal Amount')
        self.assertContains(response, 'Current Outstanding')
        self.assertNotContains(response, 'Total Paid')
        self.assertNotContains(response, 'Remaining Balance')
        self.assertNotContains(response, 'Total repayment')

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


class PaymentAllocationLedgerTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='allocation-customer@example.test',
            email='allocation-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.staff = User.objects.create_user(
            username='allocation-admin@example.test',
            email='allocation-admin@example.test',
            password='StrongAdminPass!234', role='ADMIN',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('3000.00'),
            annual_rate=Decimal('0.00'), total_interest=Decimal('0.00'),
            total_payable=Decimal('3000.00'), duration=3, frequency='WEEKLY',
        )
        self.installments = [
            Installment.objects.create(
                loan=self.loan, number=n,
                due_date=self.loan.start_date + timedelta(days=7 * (n - 1)),
                scheduled_amount=Decimal('1000.00'),
            )
            for n in range(1, 4)
        ]

    def make_payment(self, amount, status='VERIFIED'):
        return Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal(amount),
            method='CASH', status=status, verified_by=self.staff if status == 'VERIFIED' else None,
        )

    def test_partial_payment_leaves_remaining_installment_outstanding(self):
        payment = self.make_payment('400.00')
        rows = allocate_payment(payment)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].amount, Decimal('400.00'))
        self.assertEqual(self.installments[0].outstanding, Decimal('600.00'))
        self.assertEqual(self.loan.balance, Decimal('2600.00'))

    def test_excess_payment_spills_across_following_installments(self):
        payment = self.make_payment('2500.00')
        rows = allocate_payment(payment)
        self.assertEqual([row.amount for row in rows], [
            Decimal('1000.00'), Decimal('1000.00'), Decimal('500.00')
        ])
        self.assertEqual([item.outstanding for item in self.installments], [
            Decimal('0.00'), Decimal('0.00'), Decimal('500.00')
        ])

    def test_pending_payment_cannot_be_allocated(self):
        payment = self.make_payment('100.00', status='PENDING')
        with self.assertRaises(ValidationError):
            allocate_payment(payment)
        self.assertEqual(payment.allocations.count(), 0)

    def test_same_payment_cannot_be_allocated_twice(self):
        payment = self.make_payment('100.00')
        allocate_payment(payment)
        with self.assertRaises(ValidationError):
            allocate_payment(payment)
        self.assertEqual(payment.allocations.count(), 1)

    def test_allocation_cannot_exceed_installment_balance(self):
        payment = self.make_payment('1200.00')
        with self.assertRaises(ValidationError):
            PaymentAllocation.objects.create(
                payment=payment, installment=self.installments[0],
                amount=Decimal('1200.00'),
            )
        self.assertEqual(payment.allocations.count(), 0)

    def test_allocation_cannot_cross_loan_boundaries(self):
        other_loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('100.00'),
            total_payable=Decimal('100.00'), duration=1,
        )
        other_installment = Installment.objects.create(
            loan=other_loan, number=1, due_date=other_loan.start_date,
            scheduled_amount=Decimal('100.00'),
        )
        payment = self.make_payment('50.00')
        with self.assertRaises(ValidationError):
            PaymentAllocation.objects.create(
                payment=payment, installment=other_installment,
                amount=Decimal('50.00'),
            )

    def test_insufficient_schedule_rolls_back_every_allocation(self):
        payment = self.make_payment('3500.00')
        with self.assertRaises(ValidationError):
            allocate_payment(payment)
        self.assertEqual(payment.allocations.count(), 0)

    def test_allocation_creates_audit_record_with_split(self):
        payment = self.make_payment('1500.00')
        allocate_payment(payment)
        entry = AuditLog.objects.get(action='PAYMENT_ALLOCATED', entity_id=str(payment.pk))
        self.assertEqual(entry.details['allocated_total'], '1500.00')
        self.assertEqual(len(entry.details['allocations']), 2)



class CollectorPaymentRoutingRetirementTests(TestCase):
    def test_collector_creation_form_has_no_personal_upi_or_receiver_switch_fields(self):
        form = CollectorCreationForm()
        self.assertNotIn('upi_id', form.fields)
        self.assertNotIn('can_switch_receiver', form.fields)
        self.assertNotIn('is_supervisor', form.fields)

    def test_legacy_collector_upi_and_active_assignment_routes_are_removed(self):
        response = self.client.get('/collector/upi-profile/')
        self.assertEqual(response.status_code, 404)
        response = self.client.get('/management/active-collector/')
        self.assertEqual(response.status_code, 404)

    def test_legacy_active_assignment_history_model_remains_available_for_existing_records(self):
        collector = User.objects.create_user(
            username='legacy-collector@example.test',
            email='legacy-collector@example.test',
            password='StrongLegacyPass!234',
            role='COLLECTOR',
            upi_id='legacy@bank',
            upi_approved=True,
        )
        assignment = ActiveCollectorAssignment.objects.create(
            collector=collector,
            upi_id_snapshot='legacy@bank',
            note='Historical record retained during routing retirement',
        )
        self.assertTrue(ActiveCollectorAssignment.objects.filter(pk=assignment.pk).exists())
        self.assertEqual(assignment.upi_id_snapshot, 'legacy@bank')


class SuperCollectorManagementTests(TestCase):
    def setUp(self):
        self.super_collector = User.objects.create_user(
            username='super-team@example.test', email='super-team@example.test',
            password='StrongSuperTeamPass!234', role='COLLECTOR', is_supervisor=True,
        )
        self.member = User.objects.create_user(
            username='team-member@example.test', email='team-member@example.test',
            password='StrongMemberPass!234', role='COLLECTOR',
        )
        self.outsider = User.objects.create_user(
            username='team-outsider@example.test', email='team-outsider@example.test',
            password='StrongOutsiderPass!234', role='COLLECTOR',
        )
        self.group = CollectorGroup.objects.create(name='Super Team')
        self.group.members.add(self.super_collector, self.member)

    def test_super_collector_dashboard_uses_separate_portal(self):
        self.client.force_login(self.super_collector)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Team Dashboard')

    def test_super_collector_can_manage_only_group_members(self):
        self.client.force_login(self.super_collector)
        response = self.client.get(reverse('super_collector_management'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.member.public_id)
        self.assertNotIn(self.outsider, list(response.context['collectors']))
        denied = self.client.post(reverse('super_collector_member_status', args=[self.outsider.pk]), {'active': 'no'})
        self.assertEqual(denied.status_code, 404)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_only_admin_can_change_collector_permissions(self):
        self.client.force_login(self.super_collector)
        response = self.client.post(reverse('super_collector_member_permissions', args=[self.member.pk]), {
            'can_view_customers': 'on', 'can_view_assigned_accounts': 'on',
        })
        self.assertEqual(response.status_code, 403)
        from apps.core.views import _collector_permission_state
        state = _collector_permission_state(self.member)
        self.assertFalse(state['can_modify_terms'])
        self.assertFalse(AuditLog.objects.filter(action='SUPER_COLLECTOR_DELEGATED_PERMISSIONS_UPDATED', actor=self.super_collector).exists())

    def test_super_collector_can_add_and_remove_normal_collectors_from_owned_group(self):
        self.client.force_login(self.super_collector)
        response = self.client.post(reverse('super_collector_management'), {
            'action': 'add_member', 'group_id': self.group.pk, 'collector_id': self.outsider.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.group.members.filter(pk=self.outsider.pk).exists())
        response = self.client.post(reverse('super_collector_management'), {
            'action': 'remove_member', 'group_id': self.group.pk, 'collector_id': self.outsider.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.group.members.filter(pk=self.outsider.pk).exists())

    def test_normal_collector_cannot_open_super_collector_management(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse('super_collector_management'))
        self.assertEqual(response.status_code, 403)


class Stage5RepaymentStatusTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='stage5-customer@example.test', email='stage5-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('100.00'),
            annual_rate=Decimal('0.00'), total_interest=Decimal('0.00'),
            total_payable=Decimal('100.00'), duration=2, frequency='WEEKLY',
        )

    def test_installment_status_changes_with_due_date_and_verified_partial_payment(self):
        overdue = Installment.objects.create(
            loan=self.loan, number=1, due_date=timezone.localdate() - timedelta(days=1),
            scheduled_amount=Decimal('50.00'),
        )
        self.assertEqual(overdue.status, 'Overdue')
        partial = Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('20.00'),
            method='CASH', status='VERIFIED',
        )
        allocate_payment(partial)
        self.assertEqual(overdue.status, 'Overdue (Partially Paid)')
        self.assertEqual(overdue.outstanding, Decimal('30.00'))

    def test_due_and_upcoming_statuses_are_distinct(self):
        due = Installment.objects.create(
            loan=self.loan, number=1, due_date=timezone.localdate(),
            scheduled_amount=Decimal('50.00'),
        )
        upcoming = Installment.objects.create(
            loan=self.loan, number=2, due_date=timezone.localdate() + timedelta(days=7),
            scheduled_amount=Decimal('50.00'),
        )
        self.assertEqual(due.status, 'Due')
        self.assertEqual(upcoming.status, 'Upcoming')

    def test_verified_full_settlement_marks_loan_completed(self):
        Installment.objects.create(
            loan=self.loan, number=1, due_date=timezone.localdate(),
            scheduled_amount=Decimal('100.00'),
        )
        payment = Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('100.00'),
            method='CASH', status='VERIFIED',
        )
        allocate_payment(payment)
        self.assertEqual(sync_loan_repayment_status(self.loan), 'COMPLETED')
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.status, 'COMPLETED')

    def test_pending_payment_does_not_complete_loan(self):
        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('100.00'),
            method='CASH', status='PENDING',
        )
        self.assertEqual(sync_loan_repayment_status(self.loan), 'ACTIVE')


class Stage6DashboardAnalyticsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='stage6-admin@example.test',
            email='stage6-admin@example.test',
            password='StrongAdminPass!234',
        )
        self.customer = User.objects.create_user(
            username='stage6-customer@example.test',
            email='stage6-customer@example.test',
            password='StrongCustomerPass!234',
            role='CUSTOMER',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('100.00'),
            annual_rate=Decimal('0.00'), total_interest=Decimal('20.00'),
            total_payable=Decimal('120.00'), duration=2, frequency='WEEKLY',
        )
        Installment.objects.create(
            loan=self.loan, number=1, due_date=timezone.localdate() + timedelta(days=7),
            scheduled_amount=Decimal('60.00'),
        )
        Installment.objects.create(
            loan=self.loan, number=2, due_date=timezone.localdate() + timedelta(days=14),
            scheduled_amount=Decimal('60.00'),
        )

    def test_admin_dashboard_includes_financial_analytics(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('analytics_month_collection', response.context)
        self.assertIn('analytics_pending_amount', response.context)
        self.assertIn('analytics_overdue_count', response.context)

    def test_pending_payment_is_not_counted_as_collection(self):
        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('25.00'),
            method='CASH', status='PENDING',
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['analytics_today_collection'], Decimal('0.00'))
        self.assertEqual(response.context['analytics_pending_amount'], Decimal('25.00'))


class Stage7SearchAndPaginationTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='stage7-admin@example.test', email='stage7-admin@example.test',
            password='StrongAdminPass!234',
        )
        self.customer = User.objects.create_user(
            username='stage7-customer@example.test', email='stage7-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
            first_name='Searchable', last_name='Customer',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('100.00'),
            annual_rate=Decimal('0.00'), total_interest=Decimal('20.00'),
            total_payable=Decimal('120.00'), duration=2, frequency='WEEKLY',
        )

    def test_payment_search_and_status_filter(self):
        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('10.00'),
            method='CASH', status='PENDING', reference='S7-REF-001',
        )
        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('20.00'),
            method='UPI', status='REJECTED', reference='S7-REF-002',
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse('payments'), {'q':'S7-REF-001','status':'PENDING'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['payments']), 1)
        self.assertEqual(response.context['payments'][0].reference, 'S7-REF-001')

    def test_application_list_supports_status_search(self):
        LoanApplication.objects.create(
            customer=self.customer, applicant_name='Searchable Customer',
            requested_amount=Decimal('100.00'), duration=8, frequency='WEEKLY',
            status='SUBMITTED',
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse('applications'), {'q':'Searchable','status':'SUBMITTED'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['applications']), 1)

    def test_customer_directory_is_paginated(self):
        for index in range(27):
            User.objects.create_user(
                username=f'stage7-customer-{index}@example.test',
                email=f'stage7-customer-{index}@example.test',
                password='StrongCustomerPass!234', role='CUSTOMER',
            )
        self.client.force_login(self.admin)
        response = self.client.get(reverse('customers'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].paginator.count, 28)
        self.assertEqual(len(response.context['customers']), 25)


class WeeklyCollectionNotificationAndHistoryTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.customer = User.objects.create_user(
            username='weekly-customer@example.test', email='weekly-customer@example.test',
            password='StrongCustomerPass!234', role='CUSTOMER',
        )
        self.collector = User.objects.create_user(
            username='weekly-collector@example.test', email='weekly-collector@example.test',
            password='StrongCollectorPass!234', role='COLLECTOR',
        )
        self.admin = User.objects.create_superuser(
            username='weekly-admin@example.test', email='weekly-admin@example.test',
            password='StrongAdminPass!234',
        )
        self.loan = Loan.objects.create(
            customer=self.customer, principal=Decimal('1000.00'),
            total_interest=Decimal('600.00'), total_payable=Decimal('1600.00'),
            duration=3, frequency='WEEKLY', start_date=self.today,
            assigned_collector=self.collector,
        )

    def test_due_day_notification_and_status_refresh(self):
        installment = Installment.objects.create(
            loan=self.loan, number=1, due_date=self.today,
            scheduled_amount=Decimal('500.00'),
            principal_component=Decimal('330.00'),
            interest_component=Decimal('170.00'),
        )
        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('200.00'),
            method='CASH', status='VERIFIED',
            notes=f'BANK_RECEIVED_DATE:{self.today.isoformat()}',
            verified_by=self.admin, verified_at=timezone.now(),
        )
        snapshot = weekly_collection_status(self.loan, installment)
        self.assertEqual(snapshot['status'], 'Partial Paid')
        self.assertEqual(snapshot['balance'], Decimal('300.00'))

        result = send_weekly_collection_notifications('midnight', today=self.today)
        self.assertEqual(result['checked'], 1)
        self.assertEqual(result['sent'], 2)  # Admin and assigned Collector.
        repeated = send_weekly_collection_notifications('midnight', today=self.today)
        self.assertEqual(repeated['sent'], 0)

        Payment.objects.create(
            loan=self.loan, customer=self.customer, amount=Decimal('300.00'),
            method='CASH', status='VERIFIED',
            notes=f'BANK_RECEIVED_DATE:{self.today.isoformat()}',
            verified_by=self.admin, verified_at=timezone.now(),
        )
        update_weekly_collection_notifications(self.loan, self.today)
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin, title__contains='Week 1 · ' + self.loan.display_loan_id + ' · Paid'
            ).exists()
        )

    def test_revised_interest_does_not_rewrite_historical_payment_splits(self):
        first_due = self.today - timedelta(days=14)
        # Two retired historical weeks keep their original interest components.
        Installment.objects.create(
            loan=self.loan, number=1, schedule_version=1, is_current=False,
            due_date=first_due, scheduled_amount=Decimal('500.00'),
            principal_component=Decimal('330.00'), interest_component=Decimal('170.00'),
        )
        Installment.objects.create(
            loan=self.loan, number=2, schedule_version=1, is_current=False,
            due_date=first_due + timedelta(days=7), scheduled_amount=Decimal('500.00'),
            principal_component=Decimal('330.00'), interest_component=Decimal('170.00'),
        )
        # The new active week has a revised interest component of ₹260.
        Installment.objects.create(
            loan=self.loan, number=3, schedule_version=2, is_current=True,
            due_date=first_due + timedelta(days=14), scheduled_amount=Decimal('500.00'),
            principal_component=Decimal('240.00'), interest_component=Decimal('260.00'),
        )
        for amount, received in (
            (Decimal('500.00'), first_due),
            (Decimal('500.00'), first_due + timedelta(days=7)),
            (Decimal('500.00'), first_due + timedelta(days=14)),
        ):
            Payment.objects.create(
                loan=self.loan, customer=self.customer, amount=amount,
                method='CASH', status='VERIFIED',
                notes=f'BANK_RECEIVED_DATE:{received.isoformat()}',
                verified_by=self.admin, verified_at=timezone.now(),
            )
        from .financial_ledger import build_loan_ledger
        ledger = build_loan_ledger(self.loan, as_of=self.today)
        splits = ledger['payment_splits']
        ordered = sorted(splits.values(), key=lambda row: row['received_date'])
        self.assertEqual(ordered[0]['interest_paid'], '170.00')
        self.assertEqual(ordered[0]['principal_reduction'], '330.00')
        self.assertEqual(ordered[1]['interest_paid'], '170.00')
        self.assertEqual(ordered[1]['principal_reduction'], '330.00')
        self.assertEqual(ordered[2]['interest_paid'], '260.00')
        self.assertEqual(ordered[2]['principal_reduction'], '240.00')
