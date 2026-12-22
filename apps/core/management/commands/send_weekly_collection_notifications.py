from django.core.management.base import BaseCommand, CommandError
from apps.core.services import send_weekly_collection_notifications


class Command(BaseCommand):
    help = 'Send weekly collection due-day notifications at midnight, 5 PM or 10 PM local time.'

    def add_arguments(self, parser):
        parser.add_argument('--phase', choices=('midnight', '17', '22'), required=True,
                            help='midnight = due-day opening; 17 = 5 PM reminder; 22 = 10 PM final reminder')

    def handle(self, *args, **options):
        try:
            result = send_weekly_collection_notifications(options['phase'])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Phase {options['phase']} | Due accounts checked: {result['checked']} | Notifications sent: {result['sent']}"
        ))
