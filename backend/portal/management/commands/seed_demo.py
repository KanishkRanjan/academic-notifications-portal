import secrets
from datetime import date, timedelta
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    Area,
    Assignment,
    Batch,
    Category,
    ContentItem,
    Form,
    FormVersion,
    Membership,
    Poll,
    PortalState,
    Revision,
    Role,
    Scope,
    Student,
    StudyYear,
)
from portal import publishing


class Command(BaseCommand):
    help = "Seed synthetic local demo data once, generating local credentials."

    def add_arguments(self, parser):
        parser.add_argument("--no-credentials", action="store_true")

    @transaction.atomic
    def handle(self, *args, **kwargs):
        if not settings.DEBUG:
            raise CommandError("Demo seeding requires DEBUG=1.")
        if PortalState.objects.exists():
            self.stdout.write("Demo already initialized; existing data and credentials preserved.")
            return
        credentials = []
        users = {}
        for name, full in [
            ("owner", "Alex Morgan"),
            ("publisher", "Sam Rivera"),
            ("student", "Jamie Chen"),
            ("student2", "Taylor Ali"),
        ]:
            password = secrets.token_urlsafe(18) if name in {"owner", "publisher"} else None
            user = User.objects.create_user(
                username=name,
                password=password,
                first_name=full.split()[0],
                last_name=full.split()[1],
                email=f"{name}@example.invalid",
                is_staff=name == "owner",
            )
            users[name] = user
            if password is not None:
                credentials.append(f"{name}: {password}")
        PortalState.objects.create(
            pk=1,
            owner=users["owner"],
            student_domains=["adypu.edu.in", "example.invalid", "example.edu"],
            management_domains=["newtonschool.co", "example.invalid", "example.edu"],
        )
        all_scope = Scope.objects.create(pk=1, name="All CSIM students")
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT setval(pg_get_serial_sequence('portal_scope','id'), 1)")
        period = AcademicPeriod.objects.create(
            name="2026–27", starts=date(2026, 7, 1), ends=date(2027, 6, 30)
        )
        AdmissionCohort.objects.create(admission_year=2024, name="2024–2028")
        cohort = AdmissionCohort.objects.create(admission_year=2025, name="2025–2029")
        batches = []
        for i in range(1, 5):
            year = StudyYear.objects.create(number=i)
            for name in ["A", "B", "C"]:
                batch = Batch.objects.create(name=name, year=year, period=period)
                Scope.objects.create(name=f"Year {i} · Batch {name}", batch=batch)
                batches.append(batch)
        for key, batch in [("student", batches[3]), ("student2", batches[4])]:
            student = Student.objects.create(
                user=users[key], registration=f"DEMO-{key.upper()}", admission_cohort=cohort
            )
            Membership.objects.create(
                student=student, batch=batch, starts=timezone.now() - timedelta(days=100)
            )
        categories = {}
        for name in ["General", "Academics", "Examinations", "Policies", "Timetable"]:
            cat = Category.objects.create(
                name=name, notification_rule="forced" if name == "Policies" else "choice"
            )
            categories[name] = cat
            Area.objects.create(name=name, category=cat, scope=all_scope)
        from portal.access import CAPABILITIES

        role = Role.objects.create(
            name="Publishing team",
            rank=10,
            capabilities=sorted(
                CAPABILITIES
                - {
                    "academic.manage",
                    "accounts.provision",
                    "accounts.recover",
                    "roles.manage",
                    "roles.assign",
                    "roster.manage",
                    "notification.rules.manage",
                }
            ),
        )
        Assignment.objects.create(
            user=users["publisher"],
            role=role,
            scope=all_scope,
            assigned_by=users["owner"],
            reason="Synthetic demo publisher",
        )
        samples = [
            (
                "policy",
                "Policies",
                "Academic integrity policy",
                "Build work you can stand behind. Cite your sources, disclose assistance, and submit work that reflects your own understanding.\n\nFor collaborative projects, document each team member’s contribution. If you are unsure whether a tool or resource is permitted, ask before submitting.",
                "Initial published policy",
                True,
            ),
            (
                "general",
                "General",
                "A new home for academic updates",
                "Everything you need to know, in one place. Browse the latest announcements, keep up with policy changes, and respond to requests from your college.",
                "Welcome to Campus",
                False,
            ),
            (
                "subject",
                "Academics",
                "Project checkpoint: bring your prototype",
                "Your next project checkpoint includes a short demonstration and a discussion of your design choices. Bring your laptop, repository, and a list of questions for your mentor.",
                "Project checkpoint details",
                False,
            ),
            (
                "exam",
                "Examinations",
                "End-semester syllabus is available",
                "Review the end-semester syllabus before planning your revision. The examination office will publish any changes here as a new announcement.",
                "Exam preparation update",
                False,
            ),
            (
                "timetable",
                "Timetable",
                "Your weekly class card",
                "Monday · Data structures · 09:00–10:30\nTuesday · Systems lab · 11:00–13:00\nWednesday · Design project · 14:00–16:00\nThursday · Mathematics · 09:00–10:30\nFriday · Project studio · 11:00–13:00",
                "Demonstration class card",
                False,
            ),
        ]
        for kind, category, title, body, summary, ack in samples:
            area = (
                Area.objects.create(
                    name=category, category=categories[category], scope=Scope.objects.get(batch=batches[3])
                )
                if kind == "timetable"
                else Area.objects.get(category=categories[category], scope=all_scope)
            )
            rev = publishing.write_revision(
                users["publisher"],
                {
                    "area": area,
                    "kind": kind,
                    "title": title,
                    "body": body,
                    "summary": summary,
                    "acknowledgement": ack,
                    "effective_at": timezone.now() - timedelta(days=2),
                },
            )
            if kind == "policy":
                publishing.transition(users["publisher"], rev, "review")
                publishing.transition(users["owner"], rev, "approve")
            publishing.transition(users["publisher"], rev, "publish")
        # An older policy demonstrates deliberate historical navigation.
        item = ContentItem.objects.get(kind="policy")
        old = item.revisions.first()
        old.number = 2
        old.save(update_fields=["number"])
        Revision.objects.create(
            item=item,
            number=1,
            title=item.title,
            body="Earlier guidance: cite all external sources in your submissions.",
            author=users["publisher"],
            summary="Previous academic integrity guidance",
            state="published",
            effective_at=timezone.now() - timedelta(days=60),
            published_at=timezone.now() - timedelta(days=60),
            resolved_rule="forced",
        )
        form = Form.objects.create(
            title="Project checkpoint registration",
            area=Area.objects.get(name="Academics"),
            author=users["publisher"],
        )
        version = FormVersion.objects.create(
            form=form,
            number=1,
            published=True,
            deadline=timezone.now() + timedelta(days=14),
            schema={
                "fields": [
                    {"id": "project_name", "type": "text", "label": "Project name", "required": True},
                    {
                        "id": "progress",
                        "type": "select",
                        "label": "Where are you in the project?",
                        "required": True,
                        "options": ["Research", "Prototype", "Testing"],
                    },
                    {
                        "id": "questions",
                        "type": "textarea",
                        "label": "What would you like to discuss?",
                        "required": False,
                    },
                ]
            },
        )
        version.audience.set([users["student"], users["student2"]])
        for mode, title in [
            ("identified", "Which workshop would help you most?"),
            ("anonymous", "How manageable is your current workload?"),
        ]:
            poll = Poll.objects.create(
                title=title,
                area=Area.objects.get(name="General"),
                author=users["publisher"],
                mode=mode,
                options=["Systems design", "Interview preparation", "Open-source contributions"]
                if mode == "identified"
                else ["Comfortable", "Busy but manageable", "Need support"],
                opened=True,
                deadline=timezone.now() + timedelta(days=14),
            )
            poll.audience.set([users["student"], users["student2"]])
        if kwargs.get("no_credentials"):
            return
        path = settings.BASE_DIR.parent / ".runtime" / "demo-credentials.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(credentials) + "\n")
        path.chmod(0o600)
        self.stdout.write(f"Synthetic demo initialized. Local credentials: {path}")
