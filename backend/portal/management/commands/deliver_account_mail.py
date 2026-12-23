from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from portal.account_recovery import link
from portal import access, account_domains, student_signin
from portal.onboarding import stamp
from portal.ses_mail import Postponed
from portal.models import AccountMail, AccountSecurity


class Command(BaseCommand):
    help = "Deliver queued invitations and recovery links through the configured mail transport."

    def handle(self, *args, **kwargs):
        sent = 0
        while True:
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
                    subject = (
                        "Set up your campus account"
                        if row.purpose == "invite"
                        else "Reset your campus password"
                    )
                    body = f"Hello {row.user.first_name or row.user.username},\n\n{subject} using the link below:\n{url}\n\nYour username is {row.user.username}. This link expires in {int(settings.PASSWORD_RESET_TIMEOUT / 60)} minutes and can be used once.\n\nIf you did not expect this message, you can ignore it. Your password stays unchanged until you use the link."
                    recipient = row.user.email
                    if recovery:
                        recipient = recovery.email
                        subject = "Restore your campus sign-in"
                        body = f"Use this one-time link to connect your replacement college Google account:\n{url}\n\nThis link expires 30 minutes after it was issued."
                    if row.purpose == "welcome":
                        subject = "Sign in to your academic portal"
                        body = f"Open {settings.ACCOUNT_PUBLIC_ORIGIN} and choose Sign in with Google. Use your registered college address."
                    if "filebased" in settings.EMAIL_BACKEND:
                        directory = Path(settings.EMAIL_FILE_PATH)
                        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                        directory.chmod(0o700)
                    send_mail(subject, body, None, [recipient], fail_silently=False)
                    row.status = "sent"
                    row.error = ""
                    sent += 1
                except Postponed:
                    break
                except Exception:
                    row.status = "failed" if row.attempts >= 5 else "retry"
                    row.next_attempt = timezone.now() + timedelta(minutes=2**row.attempts)
                    row.error = (
                        "Account mail failed. Check mail transport and trusted account origin configuration."
                    )
                row.save(update_fields=["status", "attempts", "next_attempt", "error"])
        self.stdout.write(
            f"{sent} account messages accepted by the configured transport. This does not confirm inbox arrival."
        )
