from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from apps.core.models import LoanApplication


class Command(BaseCommand):
    help = ("Set existing customer usernames to their Customer IDs and initialize passwords "
            "as phone-last-five + DOB (DDMMYYYY), matching the requested legacy convention.")

    def add_arguments(self, parser):
        parser.add_argument("--customer-ids", required=True,
                            help="Comma-separated public Customer IDs, for example CUST000021,CUST000022.")
        parser.add_argument("--apply", action="store_true", help="Actually update usernames and password hashes.")

    def handle(self, *args, **options):
        User = get_user_model()
        public_ids = [value.strip() for value in options["customer_ids"].split(",") if value.strip()]
        customers = User.objects.filter(role="CUSTOMER", public_id__in=public_ids).order_by("pk")
        found_ids = set(customers.values_list("public_id", flat=True))
        missing = sorted(set(public_ids) - found_ids)
        if missing:
            raise CommandError("Unknown Customer IDs: " + ", ".join(missing))
        rows = []
        for customer in customers:
            if not customer.public_id:
                raise CommandError(f"Customer pk={customer.pk} has no Customer ID; assign it before running this command.")
            phone_digits = "".join(ch for ch in (customer.phone or "") if ch.isdigit())
            application = LoanApplication.objects.filter(customer=customer).exclude(
                date_of_birth__isnull=True
            ).order_by("-created_at", "-pk").first()
            if len(phone_digits) < 5 or not application:
                raise CommandError(
                    f"Customer {customer.public_id} needs a phone number (at least 5 digits) "
                    "and a previous application with date of birth."
                )
            dob = application.date_of_birth
            password = phone_digits[-5:] + dob.strftime("%d%m%Y")
            rows.append((customer, customer.public_id, password))
        if options["apply"]:
            for customer, username, password in rows:
                if User.objects.exclude(pk=customer.pk).filter(username=username).exists():
                    raise CommandError(f"Username {username} is already used by another account.")
        else:
            self.stdout.write(self.style.WARNING("DRY RUN — no accounts were changed. Re-run with --apply to apply."))
        for customer, username, password in rows:
            if options["apply"]:
                customer.username = username
                customer.set_password(password)
                customer.must_change_password = False
                customer.save(update_fields=["username", "password", "must_change_password"])
            self.stdout.write(f"{username}    {password}")
        self.stdout.write(self.style.WARNING(
            "SECURITY: this requested phone/DOB-derived password is predictable. "
            "Give it privately to the customer and encourage an optional password change. "
            "Django stores only password hashes."
        ))
