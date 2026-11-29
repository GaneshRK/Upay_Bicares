from django.core.management.base import BaseCommand
from apps.core.services import overdue_installments, send_overdue_reminder


class Command(BaseCommand):
    help = 'Create in-app reminders for overdue EMI installments (one reminder per installment).'

    def handle(self, *args, **options):
        sent = 0
        overdue = overdue_installments()
        for installment, _amount in overdue:
            if send_overdue_reminder(installment):
                sent += 1
        self.stdout.write(self.style.SUCCESS(
            f'Overdue installments: {len(overdue)} | New reminders created: {sent}'
        ))
