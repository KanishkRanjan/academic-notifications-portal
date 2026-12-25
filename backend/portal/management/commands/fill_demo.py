"""A whole invented college on top of the small demo of `seed_demo`, for showing the portal to people.

Everything goes through the same steps as real use, except that no email is queued.
"""

from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from portal import academic, access, audiences, batches, documents, forms, meetings, polls, publishing
from portal.models import (
    AcademicPeriod,
    AdmissionCohort,
    AnnouncementTopic,
    Assignment,
    Batch,
    DocumentImport,
    Form,
    FormVersion,
    LabGroup,
    Meeting,
    Membership,
    Outbox,
    Poll,
    PortalState,
    Recipient,
    Reply,
    Revision,
    Role,
    Scope,
    Student,
    StudyYear,
    Subject,
)

HOME = "Hopper"
# Study year, and the batches with how many invented students each gets. Their names end with the
# admission year. The small demo already has students in Year 2.
COLLEGE = [
    (1, [("Curie", 12), ("Raman", 12)]),
    (3, [(HOME, 23), ("Turing", 18)]),
    (4, [("Lovelace", 10)]),
]
SUBJECTS = {
    1: [("CS101", "Programming in Python"), ("MA101", "Calculus"), ("HS101", "Communication Skills")],
    3: [
        ("CS301", "Operating Systems"),
        ("CS302", "Computer Networks"),
        ("CS303", "Database Systems"),
        ("CS304", "Machine Learning"),
        ("CS305", "Software Engineering"),
    ],
    4: [("CS401", "Distributed Systems"), ("CS402", "Capstone Project")],
}
FIRST = (
    "Aarav Diya Kabir Meera Rohan Anaya Vihaan Ishita Arjun Tara Dev Nisha Karan Leela Neel Pooja Reyansh "
    "Sana Tushar Veda Yash Zoya Omkar"
).split()
LAST = "Verma Iyer Sethi Nair Kulkarni Bose Pillai Joshi Rao Dutta Menon Chawla Saxena".split()
# Day, start, end, position in the year's subjects, kind, room, and None for everyone or a lab group.
WEEK = [
    (0, "09:00", "10:00", 0, "Lecture", "301", None),
    (0, "10:15", "11:15", 1, "Lecture", "301", None),
    (0, "14:00", "16:00", 2, "Lab", "Lab 2", 0),
    (0, "14:00", "16:00", 3, "Lab", "Lab 4", 1),
    (1, "09:00", "10:30", 2, "Lecture", "302", None),
    (1, "11:00", "12:00", 4, "Lecture", "301", None),
    (1, "15:00", "16:00", 0, "Tutorial", "204", None),
    (2, "10:00", "11:00", 3, "Lecture", "Auditorium", None),
    (2, "11:15", "12:15", 0, "Lecture", "301", None),
    (2, "14:00", "16:00", 1, "Lab", "Lab 1", None),
    (3, "09:00", "10:30", 1, "Lecture", "302", None),
    (3, "11:00", "12:30", 4, "Workshop", "Studio", None),
    (3, "14:00", "16:00", 3, "Lab", "Lab 4", 0),
    (3, "14:00", "16:00", 2, "Lab", "Lab 2", 1),
    (4, "09:30", "10:30", 3, "Lecture", "Auditorium", None),
    (4, "11:00", "12:00", 2, "Tutorial", "204", None),
]
POLICIES = [
    (
        "Attendance and leave",
        "attendance",
        "How much you must attend, and how to ask for leave.",
        "Attend at least 75% of the classes in every subject.\n\nAsk for planned leave three days before. "
        "For illness, send a medical note within five days of returning.",
        True,
    ),
    (
        "Conduct in the examination hall",
        "exams-assessment",
        "What to bring, when to arrive, and what is not allowed.",
        "Arrive 20 minutes before the start and bring your ID card.\n\nPhones, smart watches and notes stay "
        "outside. Nobody enters after the first 30 minutes.",
        True,
    ),
    (
        "Asking for a paper to be checked again",
        "exams-assessment",
        "You have seven days after the result to ask.",
        "Ask within seven days after the result is published. A second examiner checks the whole paper. "
        "The second result is final, also when it is lower.",
        False,
    ),
    (
        "Using AI tools in your work",
        "academic-integrity",
        "Say which tool you used and for what.",
        "You may use AI tools unless an assignment says otherwise. Name the tool and describe what it did. "
        "You must be able to explain every line that you hand in.",
        False,
    ),
    (
        "Hostel hours and visitors",
        "hostel",
        "Gate times, guests, and what to do when you come back late.",
        "The gate closes at 22:30. Tell the warden before you return later.\n\nVisitors are welcome in the "
        "common room from 10:00 to 19:00.",
        False,
    ),
    (
        "Starting and running a student club",
        "clubs",
        "Ten members, one faculty mentor and a short plan.",
        "A new club needs ten members, a faculty mentor and a plan for one semester. Clubs share their "
        "spending with the student council every month.",
        False,
    ),
]


class Command(BaseCommand):
    help = "Add an invented college to the demo: students of every year, classes, exams, posts and answers."

    def add_arguments(self, parser):
        parser.add_argument("--student", help=f"Also place this real college Google address in Batch {HOME}.")
        parser.add_argument("--name", default="Demo Student", help="The name of that student.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data requires DEBUG=1.")
        state = PortalState.objects.first()
        self.publisher = User.objects.filter(username="publisher").first()
        if not state or not self.publisher:
            raise CommandError("Run seed_demo first.")
        if Batch.objects.filter(name__startswith=f"{HOME} ").exists():
            raise CommandError("This demo is full already.")
        self.owner = state.owner
        self.now = timezone.now()
        self.zone = ZoneInfo(settings.ACADEMIC_TIME_ZONE)
        today = audiences.today()
        self.period = AcademicPeriod.objects.get(starts__lte=today, ends__gte=today)
        with transaction.atomic():
            before = Outbox.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
            self.people(options)
            self.subjects()
            self.timetables(today)
            self.posts(today)
            self.exams(today)
            self.requests()
            self.staff()
            self.answers()
            # Invented people have no mailbox, and a real student should not start with a pile of emails.
            # That includes what the smaller demo left waiting. Its one failed email stays as an example.
            made_up = Q(recipient__user__email__endswith="@example.invalid") & ~Q(status="failed")
            Outbox.objects.filter(Q(pk__gt=before) | made_up).delete()
        self.stdout.write(f"The demo now has {Student.objects.count()} students.")

    def at(self, day, clock):
        return datetime.combine(day, time.fromisoformat(clock), self.zone)

    def due(self, days):
        return self.at(audiences.today() + timedelta(days=days), "18:00")

    # --- people and classes ---------------------------------------------------------------------

    def student(self, batch, cohort, roll, email, name, lab=None):
        first, _, last = name.partition(" ")
        student = academic.create_student(
            self.owner,
            {
                "email": email,
                "first_name": first,
                "last_name": last,
                "registration": roll,
                "admission_cohort": cohort,
                "batch": batch,
                "starts": max(self.now - timedelta(days=100), self.at(self.period.starts, "09:00")),
            },
        )
        if lab:
            Membership.objects.filter(student=student).update(lab_group=lab)
        return student

    def people(self, options):
        self.batches, self.guest, count = {}, None, 0
        for number, groups in COLLEGE:
            admitted = self.period.starts.year - number + 1
            year = StudyYear.objects.get(number=number)
            # The small demo's empty batches make room for these.
            for old in Batch.objects.open().filter(year=year, period=self.period):
                if not Membership.objects.filter(batch=old).exists():
                    batches.remove(self.owner, old, "Replaced by the batches of the larger demo")
            cohort, _ = AdmissionCohort.objects.get_or_create(
                admission_year=admitted, defaults={"name": academic.cohort_name(admitted)}
            )
            for word, size in groups:
                batch = academic.create_batch(
                    self.owner,
                    {"name": f"{word} {admitted}", "year": year, "period": self.period, "capacity": 40},
                )
                labs = [LabGroup.objects.create(batch=batch, name=f"{word} {n}") for n in (1, 2)]
                self.batches.setdefault(number, []).append((batch, labs))
                if word == HOME and options["student"]:
                    self.guest = self.student(
                        batch,
                        cohort,
                        f"X{admitted % 100}D990000",
                        options["student"].strip().casefold(),
                        options["name"],
                    )
                    Membership.objects.filter(student=self.guest).update(lab_group=labs[0])
                for index in range(size):
                    count += 1
                    person = f"{FIRST[count % len(FIRST)]} {LAST[count % len(LAST)]}"
                    self.student(
                        batch,
                        cohort,
                        f"X{admitted % 100}D99{count:04d}",
                        f"demo-{count:03d}@example.invalid",
                        person,
                        labs[index % 2],
                    )
        for index, user in enumerate(User.objects.filter(email__startswith="demo-").order_by("pk")):
            if index % 9:  # Some have never signed in.
                user.last_login = self.now - timedelta(days=index % 6, hours=index % 11)
                user.save(update_fields=["last_login"])

    def subjects(self):
        self.offerings = {}
        for number, rows in SUBJECTS.items():
            for code, name in rows:
                subject = Subject.objects.create(code=code, name=name)
                self.offerings[code] = academic.create_offering(
                    self.owner,
                    {
                        "subject": subject,
                        "period": self.period,
                        "years": [StudyYear.objects.get(number=number)],
                    },
                )

    def timetables(self, today):
        self.closed = today + timedelta(days=(4 - today.weekday()) % 7 or 7)  # The next Friday.
        for number, groups in self.batches.items():
            subjects = SUBJECTS[number]
            for turn, (batch, labs) in enumerate(groups):
                document = documents.create(
                    self.publisher,
                    "timetable",
                    "",
                    [],
                    details={
                        "batches": [batch.pk],
                        "starts_on": max(documents.monday(today), self.period.starts).isoformat(),
                        "ends_on": self.period.ends.isoformat(),
                        "days_off": [self.closed.isoformat()],
                        "note": "Bring your laptop to every lab.",
                    },
                )
                for day, start, end, index, kind, room, part in WEEK:
                    documents.edit_row(
                        self.publisher,
                        document,
                        "new",
                        {
                            # Batches of one year must not sit in the same room at the same time.
                            "day": (day + 2 * turn + number) % 5,
                            "start": start,
                            "end": end,
                            "subject": subjects[index % len(subjects)][1],
                            "kind": kind,
                            "rooms": [f"{room} · Block {'ABCD'[number - 1]}"],
                            "groups": [
                                {"batch_id": batch.pk, "lab_id": None if part is None else labs[part].pk}
                            ],
                        },
                    )
                document.refresh_from_db()
                self.release(document)

    def release(self, document):
        # Only the owner of the small demo may import seating plans.
        actor = self.publisher if document.kind == "timetable" else self.owner
        rights = documents.TimetableRights(actor) if document.kind == "timetable" else None
        for found in documents.review(document, rights)["issues"]:
            if not found["must_fix"]:
                documents.resolve_issue(actor, document, found["id"], "Checked for the demo.")
        document.refresh_from_db()
        documents.publish(actor, document, documents.review(document, rights)["fingerprint"])

    # --- posts ----------------------------------------------------------------------------------

    def post(self, kind, title, body, summary, audience, sent, due=None, **more):
        """Publish a post as if it went out `sent` days ago, with a deadline in `due` days."""
        when = self.now - timedelta(days=sent)
        revision = publishing.write_revision(
            self.publisher,
            {
                "kind": kind,
                "title": title,
                "body": body,
                "summary": summary,
                "audience": audience,
                "effective_at": when,
                "deadline": None if due is None else self.due(due),
                **more,
            },
        )
        if kind == "policy":
            publishing.transition(self.publisher, revision, "review")
            publishing.transition(self.owner, revision, "approve")
        publishing.transition(self.publisher, revision, "publish")
        Revision.objects.filter(pk=revision.pk).update(published_at=when)
        return revision

    def posts(self, today):
        AnnouncementTopic.objects.create(slug="hostel", label="Hostel", usage="both")
        AnnouncementTopic.objects.create(slug="placements", label="Placements", usage="announcements")
        self.year3 = f"year:{StudyYear.objects.get(number=3).pk}"
        self.home = f"batch:{self.batches[3][0][0].pk}"
        everyone, friday = ["college"], f"{self.closed.day} {self.closed:%B}"
        for sent, (title, topic, line, body, confirm) in enumerate(POLICIES):
            self.post(
                "policy",
                title,
                body,
                "First version",
                everyone,
                30 + 9 * sent,
                description=line,
                topics=[topic],
                acknowledgement=confirm,
            )
        for title, icon, summary, body, audience, sent, due, more in [
            (
                f"Campus closed on Friday, {friday}",
                "holiday",
                "No classes on Friday. The hostel mess stays open.",
                f"There are no classes on Friday, {friday}. The library closes too. The hostel mess and the "
                "health centre stay open.",
                everyone,
                0.2,
                None,
                {},
            ),
            (
                "Choose your elective for next semester",
                "subject",
                "Seats are given in the order of answers.",
                "Read the short descriptions in the course guide, then choose one elective. Seats are given in "
                "the order of answers. You can change your choice until the deadline.",
                [self.year3],
                0.5,
                2,
                {
                    "question": "Which elective do you want?",
                    "options": ["Cloud Computing", "Computer Vision", "Information Security"],
                },
            ),
            (
                "Upload your internship letter details",
                "placement",
                "The placement office needs them before your internship starts.",
                "Open the guide to see which details your letter must show. Then confirm that yours has them.",
                [self.year3],
                1,
                4,
                {
                    "topics": ["internships"],
                    "open_link": True,
                    "action_label": "Open the guide",
                    "action_url": "https://example.com/internship-letter",
                    "acknowledgement": True,
                },
            ),
            (
                "Talk: how product teams hire interns",
                "placement",
                "Auditorium, 17:00. Two engineers answer your questions.",
                "Two engineers explain how they read a CV and what they ask in an interview. The talk starts "
                "at 17:00 in the auditorium and takes an hour.",
                [self.year3],
                1.6,
                5,
                {
                    "topics": ["placements"],
                    "question": "Will you come?",
                    "options": ["Yes", "No", "Not sure yet"],
                },
            ),
            (
                "Bring your project idea on Monday",
                "important",
                "Hopper only: two sentences are enough.",
                "Your mentor meets every project group on Monday. Write your idea in two sentences: the "
                "problem, and who has it.",
                [self.home],
                2.2,
                None,
                {"question": "What is your project idea?"},
            ),
            (
                "Wi-Fi in the hostel stops for one hour tonight",
                "computer",
                "23:00 to midnight, for new equipment.",
                "The network team replaces equipment in the hostel from 23:00 to midnight. Mobile data is not "
                "affected.",
                everyone,
                3,
                None,
                {"topics": ["hostel"]},
            ),
            (
                "Merit scholarship: applications are open",
                "award",
                "For students with an average of 8.5 or more.",
                "Students with an average of 8.5 or more can apply. The student office on the ground floor "
                "helps you with the documents.",
                everyone,
                4.5,
                None,
                {},
            ),
            (
                "Cricket trials for the college team",
                "sport",
                "Saturday, 07:00, on the main ground.",
                "Trials start on Saturday at 07:00. Bring your own shoes; the college has bats and pads.",
                everyone,
                6,
                None,
                {"topics": ["activities"]},
            ),
            (
                "New vegetarian menu in the mess",
                "food",
                "Six new dishes, chosen by the food committee.",
                "The mess serves six new vegetarian dishes from this week. Tell the food committee what you "
                "think of them.",
                everyone,
                9,
                None,
                {"topics": ["hostel"]},
            ),
            (
                "Free health check for every student",
                "health",
                "Health centre, 10:00 to 16:00, no appointment.",
                "The health centre offers a free check with blood pressure and eye test. You do not need an "
                "appointment.",
                everyone,
                12,
                None,
                {},
            ),
        ]:
            self.post("general", title, body, summary, audience, sent, due, icon=icon, **more)
        for code, title, summary, body, sent, due, more in [
            (
                "CS301",
                "Assignment 3: write a small scheduler",
                "Round robin first, then one of your own.",
                "Write round robin scheduling, then a second method of your own. Compare the waiting times in "
                "one table.",
                0.8,
                6,
                {"acknowledgement": True},
            ),
            (
                "CS302",
                "Install Wireshark before the next lab",
                "Version 4 or newer.",
                "Install Wireshark on your laptop and capture one web page. Bring the file to the lab.",
                1.8,
                None,
                {"icon": "computer"},
            ),
            (
                "CS303",
                "Slides on indexes are ready",
                "Read pages 1 to 14 before the tutorial.",
                "The slides on indexes are ready. Read pages 1 to 14 and note one query that an index does "
                "not help.",
                3.4,
                None,
                {},
            ),
            (
                "CS304",
                "Choose your data set for the mini project",
                "Three data sets, one choice for each group.",
                "Choose one data set with your group. Every group writes about its own choice.",
                2.6,
                3,
                {
                    "question": "Which data set does your group use?",
                    "options": ["Air quality", "Bus arrivals", "Crop prices"],
                },
            ),
            (
                "CS305",
                "Guest class on testing",
                "In the studio, instead of the workshop.",
                "A guest shows how her team tests a payment app. The class takes place in the studio.",
                5,
                None,
                {},
            ),
            ("CS101", "Practice problems on loops", "Ten short problems.", "Try all ten.", 2, None, {}),
            (
                "CS401",
                "Reading for next week",
                "One paper on consensus.",
                "Read sections 1 to 4.",
                3,
                None,
                {},
            ),
        ]:
            self.post(
                "subject",
                title,
                body,
                summary,
                [f"offering:{self.offerings[code].pk}"],
                sent,
                due,
                **more,
            )
        self.post(
            "exam",
            "Mid-semester exam dates for third year",
            "The mid-semester exams start next week. Each exam takes two hours. Your room and seat appear on the "
            "Examinations page as soon as a seating plan is published.",
            "Two exams, both at 16:30, after the last class.",
            [self.year3],
            4,
        )

    def exams(self, today):
        """A seating plan of each exam, as staff would see it after reading an uploaded sheet."""
        people = list(
            Student.objects.filter(membership__batch__in=[b for b, _ in self.batches[3]])
            .select_related("user")
            .order_by("registration")
        )
        rooms = [("401", 21), ("402", 24)]
        for title, days, starts, ends in [
            ("Computer Networks, mid-semester", 5, "16:30", "18:30"),
            ("Operating Systems, mid-semester", 8, "16:30", "18:30"),
        ]:
            day = today + timedelta(days=days)
            if day.weekday() == 6:
                day += timedelta(days=1)
            seats, order = [], people[days:] + people[:days]
            for index, student in enumerate(order):
                room = 0 if index < rooms[0][1] else 1
                place = index - room * rooms[0][1]
                seats.append(
                    {
                        "key": f"s{index}",
                        "roll": student.registration,
                        "name": student.user.get_full_name(),
                        "room": rooms[room][0],
                        "position": f"Row {place // 6 + 1}, seat {place % 6 + 1}",
                    }
                )
            document = DocumentImport.objects.create(
                kind="seating",
                title=title,
                author=self.owner,
                status="review",
                result={"seats": seats, "issues": []},
                context={"date": day.isoformat(), "starts": starts, "ends": ends},
            )
            self.release(document)

    # --- forms, polls and meetings ----------------------------------------------------------------

    def form(self, title, line, icon, audience, sent, days, fields, editable=False):
        """A form that went out `sent` days ago and closes in `days` days."""
        chosen = audiences.plan(self.publisher, "form", audience)
        record = Form.objects.create(
            title=title,
            area=chosen.area,
            author=self.publisher,
            audience_keys=chosen.keys,
            audience_label=chosen.label,
        )
        version = FormVersion.objects.create(
            form=record,
            title=title,
            description=line,
            icon=icon,
            number=1,
            published=True,
            published_at=self.now - timedelta(days=sent),
            editable=editable,
            deadline=self.due(days),
            schema=forms.validate_schema({"fields": fields}),
        )
        version.audience.set(audiences.recipients(chosen.keys))
        return version

    def poll(self, title, audience, days, mode, options):
        chosen = audiences.plan(self.publisher, "poll", audience)
        record = Poll.objects.create(
            title=title,
            area=chosen.area,
            author=self.publisher,
            audience_keys=chosen.keys,
            audience_label=chosen.label,
            mode=mode,
            options=options,
            opened=True,
            deadline=self.due(days),
        )
        record.audience.set(audiences.recipients(chosen.keys))
        return record

    def requests(self):
        def field(ident, kind, label, required=True, options=None):
            return {
                "id": ident,
                "type": kind,
                "label": label,
                "required": required,
                **({"options": options} if options else {}),
            }

        hackathon = self.form(
            "Winter hackathon: register your team",
            "Teams of two to four. One person fills this in for the whole team.",
            "event",
            [self.year3],
            1.2,
            3,
            [
                field("team", "text", "Team name"),
                field("members", "number", "How many people are in your team?"),
                field("track", "select", "Track", options=["Health", "Transport", "Education"]),
                field("idea", "textarea", "Your idea in two sentences", False),
            ],
            editable=True,
        )
        hostel = self.form(
            "Leaving the hostel for the weekend",
            "Fill this in before you go, so that the warden knows who is away.",
            "hostel",
            ["college"],
            0.1,
            9,
            [
                field("leaving", "date", "Day you leave"),
                field("back", "date", "Day you come back"),
                field("contact", "text", "Who can we call?"),
            ],
        )
        mess = self.form(
            "Mess menu for next semester",
            "The mess committee chooses the new menu from your answers.",
            "food",
            ["college"],
            4,
            14,
            [
                field(
                    "meal",
                    "radio",
                    "Which meal needs the most work?",
                    options=["Breakfast", "Lunch", "Dinner"],
                ),
                field("add", "multi", "What should we add?", options=["Dosa", "Salad", "Fruit", "Pasta"]),
                field("other", "textarea", "Anything else?", False),
            ],
        )
        self.form(
            "Sports day: choose your events",
            "Choose at most two events. The teams are put up on the board.",
            "sport",
            ["college"],
            16,
            -5,
            [field("events", "multi", "Events", options=["Relay", "Chess", "Football", "Badminton"])],
        )
        self.forms = [
            (
                hackathon,
                lambda i: {
                    "team": f"Team {FIRST[i % len(FIRST)]}",
                    "members": 2 + i % 3,
                    "track": ["Health", "Transport", "Education"][i % 3],
                },
            ),
            (
                hostel,
                lambda i: {
                    "leaving": (audiences.today() + timedelta(days=2)).isoformat(),
                    "back": (audiences.today() + timedelta(days=4)).isoformat(),
                    "contact": "A parent",
                },
            ),
            (mess, lambda i: {"meal": ["Breakfast", "Dinner"][i % 2], "add": ["Fruit"]}),
        ]
        self.polls = [
            self.poll(
                "When should the lab stay open longer?",
                [self.year3],
                4,
                "identified",
                ["Tuesday evening", "Thursday evening", "Saturday morning"],
            ),
            self.poll(
                "How was the last Machine Learning class?",
                [f"offering:{self.offerings['CS304'].pk}"],
                2,
                "anonymous",
                ["Clear", "Too fast", "Too slow"],
            ),
            self.poll(
                "Which event should the student council plan next?",
                ["college"],
                12,
                "identified",
                ["Film night", "Food festival", "Open mic", "Quiz"],
            ),
        ]
        self.post(
            "general",
            "Winter hackathon: build something useful in 24 hours",
            "Teams of two to four build something useful in 24 hours. Mentors stay all night, and so does the "
            "coffee. Register your team with the form below.",
            "Teams of two to four. Register before the deadline.",
            [self.year3],
            1.2,
            icon="event",
            topics=["activities"],
            form_id=hackathon.form_id,
        )
        today = audiences.today()
        for title, audience, days, clock, code in [
            ("Doubt session: Operating Systems", [f"offering:{self.offerings['CS301'].pk}"], 1, "18:00", "a"),
            ("Mentor meeting for Hopper", [self.home], 3, "17:30", "b"),
            ("Internship questions with the placement office", [self.year3], 6, "16:00", "c"),
            ("Open talk: life after college", ["college"], 10, "18:30", "d"),
        ]:
            meetings.create(
                self.publisher,
                {
                    "operation": uuid4(),
                    "title": title,
                    "audience": audience,
                    "starts": self.at(today + timedelta(days=days), clock),
                    "mode": "link",
                    # Invented links: nobody waits behind them.
                    "join_uri": f"https://meet.google.com/{code * 3}-demo-{code * 3}",
                },
            )
        self.divided(self.at(today + timedelta(days=2), "11:00"))
        self.changes(today)

    def divided(self, starts):
        """One talk in a call for each batch, as Campus divides a meeting that is too large for one call."""
        group, minutes = uuid4(), 15
        for number, part in enumerate(audiences.split([self.year3], "batch", 100)):
            call = meetings.create(
                self.publisher,
                {
                    "operation": uuid4(),
                    "title": "How internships work",
                    "audience": part.keys,
                    "starts": starts + timedelta(minutes=(minutes + 5) * number),
                    "mode": "link",
                    # Invented too: without a Google account, Campus cannot make links itself.
                    "join_uri": f"https://meet.google.com/{'efgh'[number] * 3}-demo-eee",
                },
            )
            call.group, call.minutes = group, minutes
            call.save(update_fields=["group", "minutes"])

    def changes(self, today):
        """What staff put right later: a meeting that moved, one that is off, and the holidays."""
        moved = Meeting.objects.get(title="Internship questions with the placement office")
        meetings.change(
            self.publisher, moved, {"title": moved.title, "starts": moved.starts + timedelta(days=1)}
        )
        meetings.cancel(
            self.publisher,
            Meeting.objects.get(title="Mentor meeting for Hopper"),
            "The mentor is ill. We will find a new date in January.",
        )
        first = self.closed
        academic.save_holiday(
            self.owner, {"tell": False, "name": "Winter closing", "starts": first, "ends": first}
        )
        academic.save_holiday(
            self.owner,
            {
                "tell": False,
                "name": "Mid-term break",
                "starts": first + timedelta(days=24),
                "ends": first + timedelta(days=27),
            },
        )

    def staff(self):
        """Colleagues with a narrower role, so that Permissions shows more than one person."""
        role = Role.objects.create(
            name="Year coordinator",
            description="Writes to the students of one year.",
            rank=5,
            capabilities=sorted(
                c
                for c in access.CAPABILITIES - access.GLOBAL_ONLY
                if c.startswith(("content.general", "content.subject", "form.", "poll.", "meeting."))
            ),
        )
        for name, number in [("Maya Fernandes", 1), ("Vikram Shah", 3), ("Elena Thomas", 4)]:
            first, last = name.split()
            user = User(
                username=f"demo-{first.lower()}",
                first_name=first,
                last_name=last,
                email=f"staff-{first.lower()}@example.invalid",
            )
            user.set_unusable_password()
            user.save()
            Assignment.objects.create(
                user=user,
                role=role,
                scope=Scope.objects.get(year__number=number, period=None, batch=None, offering=None),
                assigned_by=self.owner,
                reason="Invented colleague of the demo",
            )

    # --- what the invented students did -----------------------------------------------------------

    def answers(self):
        people = {
            u.pk: n
            for n, u in enumerate(
                User.objects.filter(email__startswith="demo-", last_login__isnull=False).order_by("pk")
            )
        }
        records = Recipient.objects.filter(user__in=people, opened_at=None).select_related("revision", "user")
        for recipient in records.order_by("pk"):
            index, revision = people[recipient.user_id], recipient.revision
            if (index * 5 + revision.pk * 3) % 7 > 4 or revision.effective_at > self.now:
                continue
            age = self.now - revision.effective_at
            recipient.opened_at = recipient.read_at = revision.effective_at + age * ((index % 9 + 1) / 12)
            acted = recipient.opened_at + age / 24
            if (index + revision.pk) % 4:
                if revision.open_link:
                    recipient.link_opened_at = acted
                if revision.acknowledgement:
                    recipient.acknowledged_at = acted
                if revision.question:
                    ideas = ["An app that shows free seats in the library.", "A shared list of used books."]
                    Reply.objects.create(
                        recipient=recipient,
                        at=acted,
                        **(
                            {"choice": index % len(revision.options)}
                            if revision.options
                            else {"text": ideas[index % 2]}
                        ),
                    )
            recipient.save(update_fields=["opened_at", "read_at", "link_opened_at", "acknowledged_at"])
        users = User.objects.in_bulk(people)
        for version, answer in self.forms:
            for pk in version.audience.filter(pk__in=people).order_by("pk").values_list("pk", flat=True):
                if people[pk] % 5 < 2:
                    forms.submit(users[pk], version, answer(people[pk]))
        for poll in self.polls:
            for pk in poll.audience.filter(pk__in=people).order_by("pk").values_list("pk", flat=True):
                if people[pk] % 3:
                    polls.vote(users[pk], poll, (people[pk] * 2) % 7 % len(poll.options))
