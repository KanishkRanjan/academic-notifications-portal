from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from portal.account_recovery import link
from portal import access, account_domains, emails, student_signin
from portal.onboarding import stamp
from portal.ses_mail import NO_ANSWER, NOT_SENT
from portal.models import AccountMail, AccountSecurity


class Command(BaseCommand):
    help = "Deliver queued invitations and recovery links through the configured mail transport."
    stealth_options = ("go_on",)  # `run_jobs` says with it when to stop.

    def handle(self, *args, go_on=lambda: True, **kwargs):
        sent, answers = 0, True
        while answers and go_on():
            with transaction.atomic():
                row = (
                    AccountMail.objects.select_for_update(skip_locked=True, of=("self",))
                    .filter(status__in=["queued", "retry"], next_attempt__lte=timezone.now())
                    .select_related("user", "recovery")
                    .order_by("created")
                    .first()
                )
                if row is None:
                    break
                pending = AccountSecurity.objects.filter(user=row.user, must_change_password=True).exists()
                recovery = row.recovery
                valid = (
                    recovery
                    and not recovery.closed_at
                    and not recovery.redeemed_at
                    and recovery.expires > timezone.now()
                    and account_domains.allowed_email(recovery.email, "student")
                    if row.purpose == "recovery"
                    else not access.is_student(row.user)
                    and account_domains.allowed_email(row.user.email, "management")
                    and row.credential_stamp == stamp(row.user)
                    and (row.purpose != "invite" or pending)
                )
                if row.purpose == "welcome":
                    valid = access.is_student(row.user) and account_domains.allowed_email(
                        row.user.email, "student"
                    )
                if not row.user.is_active or not valid:
                    row.status = "skipped"
                    row.error = "Account state changed; request a fresh link if needed."
                    row.save(update_fields=["status", "error"])
                    continue
                row.attempts += 1
                try:
                    url = (
                        student_signin.recovery_link(recovery)
                        if recovery
                        else link(row.user)
                        if row.purpose != "welcome"
                        else None
                    )
                    subject, body = emails.account(row, url)
                    recipient = recovery.email if recovery else row.user.email
                    if "filebased" in settings.EMAIL_BACKEND:
                        directory = Path(settings.EMAIL_FILE_PATH)
                        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                        directory.chmod(0o700)
                    send_mail(subject, body, None, [recipient], fail_silently=False)
                    row.status = "sent"
                    row.error = ""
                    sent += 1
                except NOT_SENT:
                    break
                except Exception as error:
                    # The others wait for a later run, so that they do not use up their tries.
                    answers = not isinstance(error, NO_ANSWER)
                    row.status = "failed" if row.attempts >= 5 else "retry"
                    row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
                    row.error = (
                        "Account mail failed. Check mail transport and trusted account origin configuration."
                    )
                row.save(update_fields=["status", "attempts", "next_attempt", "error"])
        self.stdout.write(
            f"{sent} account messages accepted by the configured transport. This does not confirm inbox arrival."
        )
