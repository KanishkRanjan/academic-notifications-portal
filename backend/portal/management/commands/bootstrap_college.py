import secrets
import os
from pathlib import Path
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from portal.models import PortalState, Scope, Category, Area, StudyYear, AccountSecurity


class Command(BaseCommand):
    help = "Initialize an empty college without demo students or announcements."

    def add_arguments(self, parser):
        parser.add_argument("--owner-username", required=True)
        parser.add_argument("--owner-email", required=True)
        parser.add_argument("--credentials-file", help="Private output path; must not already exist")

    @transaction.atomic
    def handle(self, *args, **options):
        if PortalState.objects.exists():
            raise CommandError("The college is already initialized. Existing accounts are unchanged.")
        try:
            validate_email(options["owner_email"])
        except ValidationError as exc:
            raise CommandError("Provide a valid owner email address.") from exc
        if Scope.objects.filter(pk=1).exists():
            raise CommandError("Unexpected existing scope data. Initialize a clean database.")
        password = secrets.token_urlsafe(24)
        user = User(username=options["owner_username"], email=options["owner_email"], is_staff=True)
        user.set_password(password)
        try:
            user.full_clean()
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        user.save()
        PortalState.objects.create(
            pk=1,
            owner=user,
            management_domains=sorted({"newtonschool.co", user.email.rsplit("@", 1)[1].casefold()}),
        )
        AccountSecurity.objects.create(user=user, must_change_password=True)
        scope = Scope.objects.create(pk=1, name="All CSIM students")
        with connection.cursor() as cursor:
            cursor.execute("SELECT setval(pg_get_serial_sequence('portal_scope','id'), 1)")
        for number in range(1, 5):
            StudyYear.objects.create(number=number)
        for name in ["General", "Academics", "Examinations", "Policies", "Timetable"]:
            category = Category.objects.create(
                name=name, notification_rule="forced" if name == "Policies" else "choice"
            )
            Area.objects.create(name=name, category=category, scope=scope)
        path = (
            Path(options["credentials_file"]).expanduser().resolve()
            if options.get("credentials_file")
            else settings.BASE_DIR.parent / ".runtime" / "owner-credentials.txt"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
                output.write(
                    f"Username: {user.username}\nInitial password: {password}\nChange the password at first sign-in.\n"
                )
        except FileExistsError as exc:
            raise CommandError(
                "An owner credential file already exists; move it to private storage before retrying."
            ) from exc
        self.stdout.write(f"College initialized without demo data. Initial credentials are in {path}.")
