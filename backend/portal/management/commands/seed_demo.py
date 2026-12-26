import secrets
from datetime import date, timedelta
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    AnnouncementTopic,
    Area,
    Assignment,
    Batch,
    Category,
    ContentItem,
    Form,
    LabGroup,
    FormVersion,
    Membership,
    Outbox,
    Poll,
    PortalState,
    Reminder,
    Reply,
    Revision,
    Role,
    Scope,
    Student,
    StudyYear,
    Subject,
    Submission,
)
from portal import academic, audiences, documents, polls, publishing


class Command(BaseCommand):
    help = "Seed synthetic local demo data once, generating local credentials."

    def add_arguments(self, parser):
        parser.add_argument("--no-credentials", action="store_true")
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Erase everything in this local demo database and rebuild it from the current models first.",
        )

    def handle(self, *args, **kwargs):
        if not settings.DEBUG:
            raise CommandError("Demo seeding requires DEBUG=1.")
        if kwargs.get("reset"):
            self.reset()
        self.seed(**kwargs)

    def reset(self):
        name = connection.settings_dict["NAME"]
        if not name.startswith("academic_portal"):
            raise CommandError(f"--reset only erases local academic_portal databases, not {name}.")
        with transaction.atomic(), connection.cursor() as cursor:
            # Fail instead of hanging when another process holds a table.
            cursor.execute("SET LOCAL lock_timeout = '10s'")
            cursor.execute("DROP SCHEMA public CASCADE")
            cursor.execute("CREATE SCHEMA public")
        call_command("migrate", interactive=False, verbosity=0)
        self.stdout.write(f"Rebuilt {name} from the current models.")

    def timetable(self, publisher, period, batches):
        """A typed timetable for two batches, from this week to the end of the academic year."""
        first = max(documents.monday(documents.today()), period.starts)
        document = documents.create(
            publisher,
            "timetable",
            "",
            [],
            details={
                "batches": [b.pk for b in batches],
                "starts_on": first.isoformat(),
                "ends_on": period.ends.isoformat(),
                "note": "Labs start in the first week. Bring your laptop.",
            },
        )
        whole = [{"batch_id": b.pk, "lab_id": None} for b in batches]
        labs = [{"batch_id": g.batch_id, "lab_id": g.pk} for g in batches[0].lab_groups.order_by("name")]
        for day, start, end, subject, kind, room, groups in [
            (0, "09:00", "10:30", "Data Structures", "Lecture", "101", whole),
            (1, "11:00", "13:00", "Systems Lab", "Lab", "Lab 1", labs[:1] or whole[:1]),
            (1, "14:00", "16:00", "Systems Lab", "Lab", "Lab 1", labs[1:] or whole[1:]),
            (2, "14:00", "16:00", "Design Project", "Class", "204", whole[:1]),
            (2, "10:00", "11:30", "Design Project", "Class", "204", whole[1:]),
            (3, "09:00", "10:30", "Discrete Mathematics", "Lecture", "101", whole),
            (4, "11:00", "12:00", "Discrete Mathematics", "Tutorial", "102", whole),
        ]:
            documents.edit_row(
                publisher,
                document,
                "new",
                {
                    "day": day,
                    "start": start,
                    "end": end,
                    "subject": subject,
                    "kind": kind,
                    "rooms": [room],
                    "groups": groups,
                },
            )
        document.refresh_from_db()
        rights = documents.TimetableRights(publisher)
        documents.publish(publisher, document, documents.review(document, rights)["fingerprint"])

    @transaction.atomic
    def activity(self, users):
        """Synthetic reading, answers and one reminder, so the reports have something to show."""
        now, day = timezone.now(), timedelta(days=1)
        students = [
            u for u in User.objects.filter(student__isnull=False).order_by("pk") if u.username != "student"
        ]
        form = Form.objects.get(title="Project checkpoint registration")
        for title, icon, summary, body, sent, deadline, asks in [
            (
                "Confirm your exam registration details",
                "exam",
                "Check your name, roll number and subjects before the exam office closes the list.",
                "Check your name, roll number and subjects on the registration list, then confirm this post.",
                6,
                -1,
                {"acknowledgement": True},
            ),
            (
                "Lab safety briefing: read before Friday’s session",
                "lab",
                "Closed shoes, clear benches, and tell the instructor about broken equipment.",
                "Read the briefing below before you use the lab.\n\nWear closed shoes, keep bags off the "
                "benches, and report any broken equipment to the lab instructor.",
                3,
                1,
                {"acknowledgement": True},
            ),
            (
                "Choose your lab demonstration slot",
                "calendar",
                "Slots are 15 minutes each. Read the marking guide first.",
                "Read the marking guide, then choose the slot you can attend. Slots are 15 minutes each.",
                2,
                3,
                {
                    "open_link": True,
                    "action_label": "Marking guide",
                    "action_url": "https://example.com/marking-guide",
                    "question": "Which slot can you attend?",
                    "options": ["Monday, 10:00", "Wednesday, 14:00", "Friday, 09:00"],
                },
            ),
            (
                "How is the new lab timetable working for you?",
                "announcement",
                "Your answer helps us plan the second half of the semester.",
                "Tell us in a sentence or two, so we can plan the second half of the semester.",
                9,
                None,
                {"question": "What should we keep, and what should we change?"},
            ),
            (
                "Register your project for the checkpoint",
                "form",
                "We need your registration to assign a reviewer to your project.",
                "Fill in the registration form so that we can assign a reviewer to your project.",
                4,
                None,
                {"acknowledgement": True, "form_id": form.pk},
            ),
        ]:
            due = now + deadline * day if deadline else None
            revision = publishing.write_revision(
                users["publisher"],
                {
                    "audience": ["college"],
                    "kind": "general",
                    "title": title,
                    "body": body,
                    "summary": summary,
                    "icon": icon,
                    "effective_at": now - sent * day,
                    "deadline": due if due and due > now else None,
                    **asks,
                },
            )
            publishing.transition(users["publisher"], revision, "publish")
            # A deadline that is over was still to come when the post went out.
            Revision.objects.filter(pk=revision.pk).update(deadline=due)
        # Everything above was published a moment ago. Give it the past its readers need.
        Revision.objects.filter(state="published", effective_at__lt=now).update(
            published_at=F("effective_at")
        )
        for index, person in enumerate(students):
            # The last two have never signed in.
            if index < len(students) - 2:
                person.last_login = now - timedelta(days=index % 5, hours=index)
                person.save(update_fields=["last_login"])
        revisions = (
            Revision.objects.filter(state="published", recipients__isnull=False).distinct().order_by("pk")
        )
        for turn, revision in enumerate(revisions):
            age = now - revision.effective_at
            for index, recipient in enumerate(
                revision.recipients.exclude(user=users["student"]).order_by("pk")
            ):
                if recipient.user.last_login is None or (index * 5 + turn * 3) % 7 > 4:
                    continue
                recipient.opened_at = revision.effective_at + age * ((index * 3 + turn) % 10) / 12
                acted = recipient.opened_at + timedelta(minutes=5 + index)
                if revision.open_link and (index + turn) % 5:
                    recipient.link_opened_at = acted
                if revision.acknowledgement and (index + turn) % 4:
                    recipient.acknowledged_at = acted
                recipient.read_at = recipient.opened_at
                recipient.save(update_fields=["opened_at", "read_at", "link_opened_at", "acknowledged_at"])
                if revision.question and (index + turn) % 4:
                    words = ["More time at the benches, please.", "The morning slots work well. Keep them."]
                    Reply.objects.create(
                        recipient=recipient,
                        at=acted,
                        **({"choice": index % 3} if revision.options else {"text": words[index % 2]}),
                    )
        late = Revision.objects.get(title="Confirm your exam registration details")
        waiting = list(late.recipients.filter(acknowledged_at=None).exclude(user=users["student"])[:4])
        reminder = Reminder.objects.create(
            revision=late,
            kind="staff",
            sent_by=users["publisher"],
            note="The exam office closes the list tomorrow.",
            at=now - 2 * day,
        )
        reminder.recipients.set(waiting)
        for recipient in waiting[:2]:
            recipient.opened_at = recipient.opened_at or reminder.at + timedelta(hours=3)
            recipient.read_at = reminder.at + timedelta(hours=3)
            recipient.acknowledged_at = reminder.at + timedelta(hours=4)
            recipient.save(update_fields=["opened_at", "read_at", "acknowledged_at"])
        Outbox.objects.filter(recipient=waiting[-1]).update(
            status="failed", attempts=5, error="Synthetic delivery failure for the demo."
        )
        version = FormVersion.objects.get(form__title="Project checkpoint registration")
        for index, person in enumerate(students[:9]):
            submission = Submission.objects.create(version=version, user=person)
            submission.revisions.create(
                at=now - timedelta(hours=6 * index + 1),
                data={
                    "project_name": f"Synthetic project {index + 1}",
                    "progress": ["Research", "Prototype", "Testing"][index % 3],
                    **({"questions": "How should we present our testing?"} if index % 3 == 0 else {}),
                },
            )
        for poll in Poll.objects.all():
            for index, person in enumerate(students[: 8 if poll.mode == "identified" else 6]):
                polls.vote(person, poll, index % 3)

    def unfinished(self, users, form):
        """Work that waits for staff: the publisher's drafts and a policy the owner can approve."""
        for kind, title, body in [
            (
                "general",
                "Library hours during the break",
                "The library opens from 10:00 to 16:00 on weekdays during the break.",
            ),
            (
                "policy",
                "Attendance policy for lab courses",
                "Attend every lab session. Tell your lab instructor before a session you will miss.",
            ),
        ]:
            revision = publishing.write_revision(
                users["publisher"],
                {
                    "audience": ["college"],
                    "kind": kind,
                    "title": title,
                    "body": body,
                    "summary": title,
                    "description": "Why every lab counts, and what to do before you miss one."
                    if kind == "policy"
                    else "",
                    "topics": ["attendance"] if kind == "policy" else [],
                    "icon": "library" if kind == "general" else "",
                },
            )
            if kind == "policy":
                publishing.transition(users["publisher"], revision, "review")
        FormVersion.objects.create(
            form=Form.objects.create(
                title="Hostel room preferences",
                area=form.area,
                author=users["publisher"],
                audience_keys=["college"],
                audience_label="All students",
            ),
            number=1,
            description="Choose the kind of room you would like next year.",
            icon="hostel",
            deadline=timezone.now() + timedelta(days=21),
            schema={
                "fields": [{"id": "room", "type": "text", "label": "Preferred room type", "required": True}]
            },
        )

    def seed(self, **kwargs):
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
        with connection.cursor() as cursor:
            cursor.execute("SELECT setval(pg_get_serial_sequence('portal_scope','id'), 1)")
        today = documents.today()
        # The year begins in July. A demo built in June gets the new year, as the old one is nearly over.
        first = today.year if today.month >= 6 else today.year - 1
        period = AcademicPeriod.objects.create(
            name=f"{first}–{(first + 1) % 100:02}",
            starts=date(first, 6 if today.month == 6 else 7, 1),
            ends=date(first + 1, 6, 30),
        )
        _, cohort = (
            AdmissionCohort.objects.create(admission_year=year, name=academic.cohort_name(year))
            for year in (first - 2, first - 1)
        )
        batches = []
        for i in range(1, 5):
            year = StudyYear.objects.create(number=i)
            for name in ["A", "B", "C"]:
                batch = Batch.objects.create(name=name, year=year, period=period)
                batches.append(batch)
        # The interactive demo adds lab groups, classmates and subjects so every audience picker has
        # real choices. Test fixtures (--no-credentials) keep the small base data their tests expect.
        showcase = not kwargs.get("no_credentials")
        placements = [("student", batches[3], None), ("student2", batches[4], None)]
        if showcase:
            enigma = LabGroup.objects.create(batch=batches[3], name="Enigma")
            lambda_lab = LabGroup.objects.create(batch=batches[3], name="Lambda")
            placements[0] = ("student", batches[3], enigma)
        for index in range(1, 13 if showcase else 1):
            name = f"syn-student-{index:02d}"
            users[name] = User.objects.create_user(
                username=name,
                first_name="Synthetic",
                last_name=f"Student {index:02d}",
                email=f"{name}@example.invalid",
            )
            batch = batches[3] if index <= 8 else batches[4]
            lab = (enigma if index <= 4 else lambda_lab) if index <= 8 else None
            placements.append((name, batch, lab))
        for key, batch, lab in placements:
            student = Student.objects.create(
                user=users[key], registration=f"DEMO-{key.upper()}", admission_cohort=cohort
            )
            Membership.objects.create(
                student=student, batch=batch, lab_group=lab, starts=timezone.now() - timedelta(days=100)
            )
        AnnouncementTopic.objects.bulk_create(
            AnnouncementTopic(slug=slug, label=label, usage=usage)
            for slug, label, usage in [
                ("internships", "Internships", "announcements"),
                ("activities", "Activities", "announcements"),
                ("clubs", "Clubs", "both"),
                ("attendance", "Attendance", "policies"),
                ("academic-integrity", "Academic integrity", "policies"),
                ("exams-assessment", "Exams & assessment", "policies"),
            ]
        )
        categories = {}
        for name in ["General", "Academics", "Examinations", "Policies", "Timetable"]:
            cat = Category.objects.create(
                name=name, notification_rule="forced" if name == "Policies" else "choice"
            )
            categories[name] = cat
            Area.objects.create(name=name, category=cat, scope=all_scope)
        # Every year and batch gets its areas, exactly as Academic administration creates them.
        for batch in batches:
            academic.batch_areas(batch)
        offerings = {}
        if showcase:
            subjects = {
                code: Subject.objects.create(code=code, name=name)
                for code, name in [
                    ("CS201", "Data Structures"),
                    ("CS205", "Systems Lab"),
                    ("MA201", "Discrete Mathematics"),
                ]
            }
            year2 = batches[3].year
            offerings = {
                "CS201": academic.create_offering(
                    users["owner"],
                    {"subject": subjects["CS201"], "period": period, "batches": [batches[3], batches[4]]},
                ),
                "CS205": academic.create_offering(
                    users["owner"],
                    {"subject": subjects["CS205"], "period": period, "labs": [enigma, lambda_lab]},
                ),
                "MA201": academic.create_offering(
                    users["owner"], {"subject": subjects["MA201"], "period": period, "years": [year2]}
                ),
            }
        from portal.access import CAPABILITIES, GLOBAL_ONLY

        role = Role.objects.create(
            name="Publishing team",
            rank=10,
            capabilities=sorted(CAPABILITIES - GLOBAL_ONLY - {"files.scan.skip"}),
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
        ]
        for kind, category, title, body, summary, ack in samples:
            if kind == "subject" and not offerings:
                continue
            if kind == "subject":
                audience = [f"offering:{offerings['CS201'].pk}"]
            else:
                audience = ["college"]
            rev = publishing.write_revision(
                users["publisher"],
                {
                    "audience": audience,
                    "kind": kind,
                    "title": title,
                    "body": body,
                    "summary": summary,
                    "description": "Cite your sources, and hand in work that is your own."
                    if kind == "policy"
                    else "",
                    "topics": ["academic-integrity"] if kind == "policy" else [],
                    "acknowledgement": ack,
                    "effective_at": timezone.now() - timedelta(days=2),
                },
            )
            if kind == "policy":
                publishing.transition(users["publisher"], rev, "review")
                publishing.transition(users["owner"], rev, "approve")
            publishing.transition(users["publisher"], rev, "publish")
        self.timetable(users["publisher"], period, batches[3:5])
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
            area=Area.objects.get(category=categories["Academics"], scope=all_scope),
            author=users["publisher"],
            audience_keys=["college"],
            audience_label="All students",
        )
        version = FormVersion.objects.create(
            form=form,
            number=1,
            published=True,
            published_at=timezone.now() - timedelta(days=3),
            description="Tell us where your project stands, so that we can plan the checkpoint meetings.",
            icon="computer",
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
        version.audience.set(audiences.recipients(["college"]).keys())
        for mode, title in [
            ("identified", "Which workshop would help you most?"),
            ("anonymous", "How manageable is your current workload?"),
        ]:
            poll = Poll.objects.create(
                title=title,
                area=Area.objects.get(category=categories["General"], scope=all_scope),
                author=users["publisher"],
                audience_keys=["college"],
                audience_label="All students",
                mode=mode,
                options=["Systems design", "Interview preparation", "Open-source contributions"]
                if mode == "identified"
                else ["Comfortable", "Busy but manageable", "Need support"],
                opened=True,
                deadline=timezone.now() + timedelta(days=14),
            )
            poll.audience.set(audiences.recipients(["college"]).keys())
        if kwargs.get("no_credentials"):
            return
        self.activity(users)
        self.unfinished(users, form)
        path = settings.BASE_DIR.parent / ".runtime" / "demo-credentials.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(credentials) + "\n")
        path.chmod(0o600)
        self.stdout.write(f"Synthetic demo initialized. Local credentials: {path}")
