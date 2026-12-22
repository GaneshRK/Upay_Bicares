from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone
from apps.core.models import Loan, Notification, AuditLog, User


class Command(BaseCommand):
    help = 'Notify Admin about installments due today or still unpaid; use --stage eod for the end-of-day reminder pass.'

    def add_arguments(self, parser):
        parser.add_argument('--stage', choices=['due', 'eod'], default='due')

    def handle(self, *args, **options):
        today = timezone.localdate()
        stage = options['stage']
        admins = list(User.objects.filter(role='ADMIN', is_active=True))
        created = 0
        loans = Loan.objects.filter(status='ACTIVE', installments__is_current=True,
                                    installments__due_date__lte=today).select_related('customer').distinct()
        for loan in loans:
            for item in loan.installments.filter(is_current=True, due_date__lte=today).order_by('number'):
                paid = item.allocations.filter(payment__status='VERIFIED').aggregate(v=Sum('amount'))['v'] or 0
                outstanding = item.scheduled_amount - paid
                if outstanding <= 0:
                    continue
                action = f'DUE_PAYMENT_NOTICE_{stage.upper()}'
                if AuditLog.objects.filter(action=action, entity='Installment', entity_id=str(item.pk), details__notice_date=today.isoformat()).exists():
                    continue
                label = 'due today' if item.due_date == today else 'still unpaid'
                message = (f'{loan.customer.get_full_name() or loan.customer.username} ({loan.customer.display_id}) — '
                           f'{loan.display_loan_id}, Week {item.number}: ₹{outstanding:.2f} {label}. '
                           f'Assigned Collector: {loan.assigned_collector.get_full_name() if loan.assigned_collector else "Not assigned"}. '
                           f'Open Account Sheet to assign or review this account.')
                for admin in admins:
                    Notification.objects.create(user=admin, title='Payment due' if item.due_date == today else 'Payment overdue', message=message)
                    created += 1
                AuditLog.objects.create(action=action, entity='Installment', entity_id=str(item.pk),
                                        details={'notice_date': today.isoformat(), 'stage': stage, 'loan_id': loan.pk, 'outstanding': str(outstanding)})
        self.stdout.write(self.style.SUCCESS(f'Admin due-payment notifications created: {created}'))
