from datetime import date
from decimal import Decimal, InvalidOperation
from django.core.management.base import BaseCommand, CommandError
from apps.core.models import Loan, SystemConfiguration


class Command(BaseCommand):
    help = ("Mark manually-serviced legacy loans for Tuesday-to-Tuesday collection. "
            "No database schema migration is required.")

    def add_arguments(self, parser):
        parser.add_argument("--loan-ids", required=True, help="Comma-separated Loan primary keys.")
        parser.add_argument("--anchor-date", required=True, help="First Tuesday collection-cycle anchor (YYYY-MM-DD).")
        parser.add_argument("--weekly-interest", default="175.00", help="Legacy weekly interest amount (default 175.00).")

    def handle(self, *args, **options):
        try:
            anchor = date.fromisoformat(options["anchor_date"])
            interest = Decimal(options["weekly_interest"])
        except (ValueError, InvalidOperation) as exc:
            raise CommandError("Invalid date or weekly-interest amount.") from exc
        if interest <= 0:
            raise CommandError("--weekly-interest must be greater than zero.")
        ids = sorted({int(value.strip()) for value in options["loan_ids"].split(",") if value.strip()})
        if not ids:
            raise CommandError("Provide at least one loan ID.")
        found = {loan.pk for loan in Loan.objects.filter(pk__in=ids)}
        missing = sorted(set(ids) - found)
        if missing:
            raise CommandError("Unknown Loan primary keys: " + ", ".join(map(str, missing)))
        config = SystemConfiguration.get_solo()
        data = dict(config.data or {})
        legacy = dict(data.get("legacy_tuesday_loans") or {})
        for loan_id in ids:
            legacy[str(loan_id)] = {
                "anchor_date": anchor.isoformat(),
                "weekly_interest": str(interest.quantize(Decimal("0.01"))),
            }
        data["legacy_tuesday_loans"] = legacy
        config.data = data
        config.save(update_fields=["data", "updated_at"])
        self.stdout.write(self.style.SUCCESS(
            f"Configured {len(ids)} legacy loan(s): Tuesday cycle, ₹{interest:.2f} per week, anchor {anchor}."
        ))
        self.stdout.write("No model tables or existing payment rows were changed.")
