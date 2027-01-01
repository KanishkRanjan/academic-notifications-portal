"""Seating plan and timetable import: exact reading, checks, review, publication and access.

All documents are synthetic (tests/document_samples.py). Real seating plans name real students and
are never used as fixtures.
"""

import datetime
import io
import json
import time
import zipfile
from unittest.mock import patch

import httpx
from botocore.exceptions import EndpointConnectionError
from django.contrib.auth.models import User
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Border, PatternFill, Side
from reportlab.pdfgen import canvas

from document_samples import seating_sheet, timetable_sheet
from portal import (
    academic,
    batches,
    documents,
    emails,
    files,
    google_calendar,
    publishing,
    student_signin,
    timetables,
)
from portal.document_import import grid as grids, seating, timetable
from portal.document_import.grid import Cell, Grid
from portal.models import (
    DocumentImport,
    AdmissionCohort,
    CalendarEvent,
    CalendarShare,
    Assignment,
    Audit,
    Batch,
    ClassSession,
    ContentItem,
    LabelAlias,
    LabGroup,
    Membership,
    Outbox,
    PortalState,
    Recipient,
    Role,
    Scope,
    Seat,
    Student,
    StudentRecovery,
    StudyYear,
    Subject,
    Upload,
)
from s3_test_support import mock_upload_bucket


def seats_of(result):
    return {s["roll"]: (s["name"], s["room"], s["position"]) for s in result["seats"]}


def sessions_of(result):
    return sorted(
        (
            s["day_label"],
            s["start"],
            s["end"],
            s["subject"],
            s["kind"],
            s["rooms"],
            [
                f"{g['batch'].replace(' Batch', '')}/{g['group']}" if g["group"] else g["batch"]
                for g in s["groups"]
            ],
        )
        for s in result["sessions"]
    )


def codes(result, level=None):
    return sorted(i["code"] for i in result["issues"] if level is None or i["level"] == level)


class SeatingReadingTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sheet, cls.expected = seating_sheet()
        cls.want = {e["roll"]: (e["name"], e["room"], e["position"]) for e in cls.expected}

    def test_pdf_and_sheet_give_every_seat_exactly(self):
        for name, raw in (("plan.pdf", self.sheet.pdf()), ("plan.xlsx", self.sheet.xlsx())):
            with self.subTest(name):
                result = seating.parse(grids.read(raw, name))
                self.assertEqual(seats_of(result), self.want)
                self.assertEqual(codes(result, "blocking"), [])
                self.assertEqual([r["name"] for r in result["rooms"]], ["901", "902", "904"])

    def test_three_layouts_wrapped_rolls_and_page_continuation(self):
        result = seating.parse(grids.read(self.sheet.pdf(), "plan.pdf"))
        by_roll = {s["roll"]: s for s in result["seats"]}
        wrapped = self.expected[2]  # written as "<name> E" then "25B07…" on the next line
        self.assertEqual(by_roll[wrapped["roll"]]["name"], wrapped["name"])
        self.assertEqual(
            by_roll["E26B079002"[:0] + self.expected[1]["roll"]]["position"],
            "Row 1 (Doorside) · Right · Bench 1",
        )
        self.assertIn(
            "Column 1 (Doorside) · Seat 2", {s["position"] for s in result["seats"] if s["room"] == "902"}
        )
        self.assertIn("R3 · Seat 3", {s["position"] for s in result["seats"] if s["room"] == "904"})
        self.assertEqual(result["rooms"][1]["pages"], [1, 2])
        self.assertIn("room_continues", codes(result))
        self.assertEqual(result["rooms"][0]["empty"], 1)
        stray = [i for i in result["issues"] if i["code"] == "stray_text"]
        self.assertEqual(len(stray), 1)
        self.assertIn("903", stray[0]["message"])

    def test_two_students_in_one_cell_block(self):
        sheet, _ = seating_sheet()
        block = next(b for b in sheet.blocks if "E25B07" in b.text)
        block.text += "\nExtra Person E25B078888"
        for name, raw in (("plan.pdf", sheet.pdf()), ("plan.xlsx", sheet.xlsx())):
            with self.subTest(name):
                self.assertIn("several_rolls", codes(seating.parse(grids.read(raw, name)), "blocking"))

    def test_truncated_roll_blocks(self):
        sheet, _ = seating_sheet()
        block = next(b for b in sheet.blocks if "E25B07" in b.text)
        block.text = block.text[:-3]
        result = seating.parse(grids.read(sheet.xlsx(), "plan.xlsx"))
        self.assertIn("missing_roll", codes(result, "blocking"))

    def test_independent_count_catches_a_roll_not_placed_in_a_seat(self):
        sheet, _ = seating_sheet()
        g = grids.read(sheet.pdf(), "plan.pdf")
        g.stream[0] += " E25B077777"  # a roll number the cell reading did not account for
        self.assertIn("count_mismatch", codes(seating.parse(g), "blocking"))

    def test_text_outside_cells_and_unlabelled_columns(self):
        page = [
            Cell(1, 0, 100, 0, 20, ["Room 1"]),
            Cell(1, 0, 50, 20, 30, ["Seat"]),
            Cell(1, 50, 100, 20, 30, ["A"]),
        ]
        page += [Cell(1, 0, 50, 30, 40, ["1"]), Cell(1, 50, 100, 30, 40, ["Kim E25B070001"])]
        page += [Cell(1, 100, 150, 30, 40, ["Lee E25B070002"])]  # beyond the last heading
        g = Grid(
            "pdf",
            page,
            [{}],
            ["Kim E25B070001 Lee E25B070002 E25B070003"],
            [(1, "E25B070003", [0, 0, 1, 1])],
            [],
        )
        found = codes(seating.parse(g), "blocking")
        self.assertIn("unlabelled_column", found)
        self.assertIn("loose_roll", found)

    def workbook(self, tabs, borders=True, colour=None):
        """A workbook from {tab: rows of values}. `colour` fills the heading rows."""
        book, thin = Workbook(), Side(style="thin")
        book.remove(book.active)
        for name, lines in tabs.items():
            sheet = book.create_sheet(name)
            for r, line in enumerate(lines, 1):
                for c, value in enumerate(line, 1):
                    cell = sheet.cell(r, c, value or None)
                    if borders:
                        cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                    if colour and r < 3:
                        cell.fill = PatternFill("solid", fgColor=colour)
        return book

    def read_book(self, book):
        out = io.BytesIO()
        book.save(out)
        cells = grids.read_xlsx(out.getvalue())
        result = seating.parse(cells)
        result["issues"] += grids.doubts(cells, result)
        return result

    @staticmethod
    def rolls(first, count):
        return [f"Asha Rao\nE25B07{n:04d}" for n in range(first, first + count)]

    def test_a_workbook_for_1300_students_is_read_in_time(self):
        lines = []
        for room in range(20):
            lines += [[f"Room {901 + room}"], ["Bench", "A", "B", "C", "", "D", "E", "F"]]
            for bench in range(11):
                six = self.rolls(room * 66 + bench * 6 + 1, 6)
                lines.append([str(bench + 1), *six[:3], "", *six[3:]])
            lines.append([])
        started = time.process_time()
        result = self.read_book(self.workbook({"Plan": lines}))
        self.assertEqual(len(result["seats"]), 1320)
        self.assertLess(time.process_time() - started, 15)

    def test_joined_cells_without_borders_have_to_be_checked(self):
        one, two = self.rolls(1, 2)
        lines = [["Room 901", "", "", ""], ["Bench", "Left", "Middle", "Right"], ["1", "", one, two]]
        lines.append(["2", *self.rolls(3, 3)])
        self.assertIn("no_borders", codes(self.read_book(self.workbook({"A": lines}, False, "FFD9D9D9"))))
        result = self.read_book(self.workbook({"A": lines}, True, "FFD9D9D9"))
        self.assertNotIn("no_borders", codes(result))
        self.assertEqual(seats_of(result)["E25B070001"][2], "Middle · Bench 1")

    def test_colour_without_borders_does_not_show_where_a_seat_ends(self):
        lines = [["Room 901"], ["Bench", "Left", "Middle", "Right"], ["1", *self.rolls(1, 1), "", ""]]
        book = self.workbook({"A": lines}, False)
        for cell in (c for row in book["A"]["A3:D3"] for c in row):
            cell.fill = PatternFill("solid", fgColor="FFFFF2CC")
        self.assertIn("no_borders", codes(self.read_book(book), "blocking"))

    def test_pdf_borders_count_however_they_are_drawn(self):
        """As a line, as a thin filled rectangle or as the outline of a box."""
        one, two, three = (roll.split("\n")[1] for roll in self.rolls(1, 3))
        seats = [
            ["Room 901"],
            ["Bench", "Left", "Middle", "Right"],
            ["1", one, "", ""],
            ["2", "", two, three],
        ]
        week = [["Day", "Batch", "09:00-10:00", "10:00-11:00"], ["Mon", "Gauss", "ALG Lec (101)", ""]]

        def read(rows, how, parse):
            out = io.BytesIO()
            pdf = canvas.Canvas(out)
            for r, k in ((r, k) for r in range(len(rows)) for k in range(4)):
                x, y = 40 + 100 * k, 700 - 30 * r
                if how == "colour" and r > 1:
                    pdf.setFillColorRGB(1, 0.9, 0.6)
                    pdf.rect(x, y, 100, 30, stroke=0, fill=1)
                    pdf.setFillColorRGB(0, 0, 0)
                if how == "box" or (how == "colour" and r < 2):
                    pdf.rect(x, y, 100, 30)
                for x1, y1, w, h in ((x, y, 100, 0), (x, y + 30, 100, 0), (x, y, 0, 30), (x + 100, y, 0, 30)):
                    if how == "line":
                        pdf.line(x1, y1, x1 + w, y1 + h)
                    if how == "thin":
                        pdf.rect(x1 - 0.25, y1 - 0.25, w + 0.5, h + 0.5, stroke=0, fill=1)
                pdf.drawString(x + 5, y + 10, "".join(rows[r][k : k + 1]))
            pdf.save()
            cells = grids.read(out.getvalue(), "sheet.pdf")
            result = parse(cells)
            return result, codes(result) + codes({"issues": grids.doubts(cells, result)})

        for how in ("line", "thin", "box"):
            with self.subTest(how):
                result, found = read(seats, how, seating.parse)
                self.assertEqual(
                    [s["position"] for s in result["seats"]],
                    ["Left · Bench 1", "Middle · Bench 2", "Right · Bench 2"],
                )
                self.assertEqual(found, [])
                result, found = read(week, how, timetable.parse)
                self.assertEqual([(s["start"], s["end"]) for s in result["sessions"]], [("09:00", "10:00")])
                self.assertEqual(found, [])
        # With only a colour behind the seats the same page has to be checked.
        self.assertIn("no_borders", read(seats, "colour", seating.parse)[1])

    def test_the_whole_name_of_a_room_is_read(self):
        for heading, name, unsure in (
            ("Room 901", "901", False),
            ("Room No. LH 101", "LH 101", False),
            ("Rooms: Seminar Hall", "Seminar Hall", False),
            ("Room # 4/12", "4/12", False),
            ("Exam Room Number 9.01 (60 seats)", "9.01", False),
            ("◄ Room (901 A) ►\n◄ FRONT / BOARD ►", "901 A", False),
            ("Room No 901, Block B", "901", True),
            ("Room 901 End semester exam", "901 End semester exam", True),
            ("Do not leave the room before 10:00", "before 10", True),
        ):
            with self.subTest(heading):
                self.assertEqual(seating.read_room(heading), (name, unsure))
        for heading in ("ROOM WISE SEATING PLAN", "Room No.", "Classroom 4"):
            self.assertIsNone(seating.read_room(heading), heading)
        lines = [["Room 901, Block B"], ["Bench", "Left"], ["1", *self.rolls(1, 1)]]
        self.assertIn("room_name", codes(self.read_book(self.workbook({"A": lines})), "warning"))

    def test_a_heading_or_tab_that_names_no_room_has_to_be_checked(self):
        def plan(heading, first):
            return [[heading, "", ""], ["Bench", "Left", "Right"], ["1", *self.rolls(first, 2)]]

        hall = self.read_book(self.workbook({"A": plan("Room 901", 1) + plan("Seminar Hall", 3)}))
        tabs = self.read_book(self.workbook({"A": plan("Room 901", 1), "B": plan("", 3)}))
        for result in (hall, tabs):
            self.assertIn("other_room", codes(result, "blocking"))
        named = {"A": plan("Room 901", 1) + plan("Room 902", 3), "B": plan("Room 903", 5)}
        self.assertNotIn("other_room", codes(self.read_book(self.workbook(named))))
        # A long note is neither a room nor part of every seat.
        note = "Bring your ID card. " * 13
        noted = self.read_book(self.workbook({"A": [["Room 901", "", ""], [note], *plan("", 1)[1:]]}))
        self.assertEqual(seats_of(noted)["E25B070001"][2], "Left · Bench 1")

    def test_hidden_parts_are_left_out_and_named(self):
        lines = [["Room 901"], ["Bench", "Left", "Middle", "Right"]]
        lines += [[str(n), *self.rolls(n * 3, 3)] for n in (1, 2, 3)]
        book = self.workbook({"Plan": lines, "Old": lines})
        book["Plan"].row_dimensions[4].hidden = True
        book["Plan"].column_dimensions["C"].hidden = True
        book["Old"].sheet_state = "hidden"
        result = self.read_book(book)
        self.assertEqual(
            {roll[-1]: seat[2] for roll, seat in seats_of(result).items()},
            {"3": "Left · Bench 1", "5": "Right · Bench 1", "9": "Left · Bench 3"} | {"1": "Right · Bench 3"},
        )
        said = next(i["message"] for i in result["issues"] if i["code"] == "hidden_parts")
        for part in ("the tab “Old”", "1 row in the tab “Plan”", "1 column in the tab “Plan”"):
            self.assertIn(part, said)

    def test_a_whole_number_stored_with_a_decimal_point_is_a_row(self):
        book = self.workbook({"A": [["Room 901"], ["Bench", "Left"], [1, self.rolls(1, 1)[0]]]})
        out, again = io.BytesIO(), io.BytesIO()
        book.save(out)
        with zipfile.ZipFile(out) as old, zipfile.ZipFile(again, "w") as new:
            for name in old.namelist():
                new.writestr(
                    name, old.read(name).replace(b'<v>1</v></c><c r="B3"', b'<v>1.0</v></c><c r="B3"')
                )
        self.assertIn(b"<v>1.0</v>", zipfile.ZipFile(again).read("xl/worksheets/sheet1.xml"))
        result = seating.parse(grids.read_xlsx(again.getvalue()))
        self.assertEqual(seats_of(result)["E25B070001"][2], "Left · Bench 1")

    def test_scanned_pdf_is_refused(self):
        out = io.BytesIO()
        pdf = canvas.Canvas(out)
        pdf.rect(10, 10, 100, 100, fill=1)
        pdf.save()
        with self.assertRaisesMessage(ValidationError, "no text layer"):
            grids.read(out.getvalue(), "scan.pdf")

    def test_files_that_are_not_what_they_claim_are_refused(self):
        with self.assertRaises(ValidationError):
            grids.read(b"not a pdf", "plan.pdf")
        with self.assertRaises(ValidationError):
            grids.read(b"PK\x03\x04broken", "plan.xlsx")
        with self.assertRaises(ValidationError):
            grids.read(b"%PDF-1.4", "plan.docx")


class TimetableReadingTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sheet, cls.expected = timetable_sheet()

    def test_pdf_and_sheet_give_every_session_exactly(self):
        for name, raw in (("tt.pdf", self.sheet.pdf(page=(842, 595))), ("tt.xlsx", self.sheet.xlsx())):
            with self.subTest(name):
                result = timetable.parse(grids.read(raw, name), "")
                self.assertEqual(sessions_of(result), sorted(self.expected))
                self.assertEqual(result["week_start"], "2026-11-02")
                self.assertEqual(codes(result, "blocking"), [])
                self.assertIn("time_typo", codes(result, "warning"))
                self.assertIn("no_room", codes(result, "warning"))

    def test_session_dates_follow_the_title_week(self):
        result = timetable.parse(grids.read(self.sheet.xlsx(), "tt.xlsx"), "")
        tuesday = [s for s in result["sessions"] if s["day_label"] == "Tue"]
        self.assertTrue(tuesday and all(s["date"] == "2026-11-03" for s in tuesday))

    def test_week_from_file_name_and_titles(self):
        self.assertEqual(
            timetable.week_from_text("", "Sem3 Timetable - 26-30 October 2026.pdf"),
            datetime.date(2026, 10, 26),
        )
        self.assertEqual(timetable.week_from_text("2 Nov - 6 November 2026"), datetime.date(2026, 11, 2))
        self.assertIsNone(timetable.week_from_text("Timetable", "week.pdf"))
        for text, day in (
            ("28 December - 2 January 2027", datetime.date(2026, 12, 28)),
            ("28 Dec 2026 - 2 Jan 2027", datetime.date(2026, 12, 28)),
            ("30 November - 4 December 2026", datetime.date(2026, 11, 30)),
        ):
            with self.subTest(text):
                self.assertEqual(timetable.week_from_text(text), day)

    def test_every_tab_of_a_workbook_is_read(self):
        """Two tabs with their own headings, one of notes, and a second copy of the same week."""

        def workbook(change):
            book = load_workbook(io.BytesIO(self.sheet.xlsx()))
            book.worksheets[0].title = "Year 2"
            change(book, book.copy_worksheet(book.worksheets[0]))
            out = io.BytesIO()
            book.save(out)
            return timetable.parse(grids.read(out.getvalue(), "tt.xlsx"), "")

        def other_batches(book, tab):
            tab.title = "Year 3"
            for row in tab.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str):
                        for old, new in (("Gauss", "Euler"), ("Noether", "Hilbert"), ("Sem 3", "Sem 5")):
                            cell.value = cell.value.replace(old, new)
            book.create_sheet("Notes")["A1"] = "Labs start in week two."

        result = workbook(other_batches)
        self.assertEqual(len(result["sessions"]), 2 * len(self.expected))
        self.assertEqual(len({s["key"] for s in result["sessions"]}), 2 * len(self.expected))
        self.assertEqual(codes(result, "blocking"), [])
        self.assertEqual({r["batch"] for r in result["rows"]} & {"Euler Batch"}, {"Euler Batch"})
        unread = [i["message"] for i in result["issues"] if i["code"] == "page_not_read"]
        self.assertEqual(len(unread), 1)
        self.assertIn("“Notes”", unread[0])
        same = workbook(lambda book, tab: None)
        self.assertIn("page_repeats", codes(same, "blocking"))

    def test_a_pdf_that_goes_on_without_headings_is_read_to_the_end(self):
        sheet, expected = timetable_sheet()
        sheet.page_breaks = [9]  # Wednesday stands alone on the second page
        result = timetable.parse(grids.read(sheet.pdf(page=(842, 595)), "tt.pdf"), "")
        self.assertEqual(sessions_of(result), sorted(expected))
        self.assertEqual(codes(result, "blocking"), [])

    def test_description_of_session_text(self):
        d, _ = timetable.describe("ADA Lab\n(Lambda:- 503)")
        self.assertEqual(
            (d["subject"], d["kind"], d["rooms"], d["named_group"]), ("ADA", "Lab", ["503"], "Lambda")
        )
        d, _ = timetable.describe("AD Lab (Room no 504 & 503)")
        self.assertEqual((d["rooms"], d["named_group"]), (["504", "503"], None))
        d, _ = timetable.describe("Entrepreneurship (Room no 502)")
        self.assertEqual((d["subject"], d["kind"]), ("Entrepreneurship", "Class"))

    def test_rooms_of_a_class_keep_their_whole_name(self):
        for text, rooms, named, unsure in (
            ("(LH 101)", ["LH 101"], None, False),
            ("(A-101 & B-102)", ["A-101", "B-102"], None, False),
            ("(Prime = LH 101)", ["LH 101"], "Prime", False),
            ("(101A & 101B)", ["101A", "101B"], None, False),
            ("(Room no 101, Prof 2024)", ["101", "2024"], None, True),
        ):
            with self.subTest(text):
                d, doubt = timetable.describe("ALG Lec " + text)
                self.assertEqual((d["rooms"], d["named_group"], doubt), (rooms, named, unsure))

    def test_a_room_that_starts_with_the_name_of_the_group_has_to_be_checked(self):
        for batch, found in (("A", ["room_text"]), ("Gauss", [])):
            rows = [["Day", "Batch", "09:00-10:00", "10:00-11:00"], ["Mon", batch, "ALG Lec (A-101)", ""]]
            cells = [
                Cell(1, 10 * k, 10 * k + 10, 5 * r, 5 * r + 5, [text])
                for r, row in enumerate(rows)
                for k, text in enumerate(row)
            ]
            result = timetable.parse(Grid("pdf", cells, [{}], [""], [], []))
            self.assertEqual([c for c in codes(result) if c == "room_text"], found)

    def test_misaligned_blocks_and_missing_headings_block(self):
        header = [Cell(1, 0, 10, 0, 5, ["Day"]), Cell(1, 10, 20, 0, 5, ["Batch"])]
        header += [Cell(1, 20, 30, 0, 5, ["09:00-09:30"]), Cell(1, 30, 40, 0, 5, ["09:30-10:00"])]
        body = [
            Cell(1, 0, 10, 5, 10, ["Mon"]),
            Cell(1, 10, 20, 5, 10, ["Gauss"]),
            Cell(1, 25, 40, 5, 10, ["ALG Lec (Room no 601)"]),
        ]
        g = Grid("pdf", header + body, [{}], [""], [], [])
        self.assertIn("misaligned_block", codes(timetable.parse(g), "blocking"))
        g = Grid("pdf", header[2:], [{}], [""], [], [])
        self.assertIn("missing_column", codes(timetable.parse(g), "blocking"))


@override_settings(DEBUG=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class DocumentFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)
        cls.owner = User.objects.get(username="owner")
        cls.publisher = User.objects.get(username="publisher")
        cls.cohort = AdmissionCohort.objects.get(admission_year=2025)
        year = StudyYear.objects.get(number=2)
        period = Batch.objects.filter(year=year).first().period
        cls.batches = {}
        for name, groups in (("Gauss", ["Prime", "Square"]), ("Noether", ["Ring", "Field"])):
            batch = Batch.objects.create(name=name, year=year, period=period)
            academic.batch_areas(batch)
            cls.batches[name] = (batch, {g: LabGroup.objects.create(batch=batch, name=g) for g in groups})

    def setUp(self):
        self.bucket = mock_upload_bucket()
        self.bucket.__enter__()
        self.addCleanup(self.bucket.__exit__, None, None, None)

    # helpers ------------------------------------------------------------------------------------

    def student(self, roll, name, batch="Gauss", group="Prime", active=True):
        first, last = name.split(" ", 1)
        user = User.objects.create_user(
            username=f"s-{roll.lower()}",
            first_name=first,
            last_name=last,
            email=f"{roll.lower()}@example.edu",
            is_active=active,
        )
        student = Student.objects.create(user=user, registration=roll, admission_cohort=self.cohort)
        b, groups = self.batches[batch]
        Membership.objects.create(
            student=student,
            batch=b,
            lab_group=groups[group],
            starts=timezone.now() - datetime.timedelta(days=30),
        )
        return user

    def upload(self, kind, files, title="End-semester exam", replaces=None):
        uploads = [SimpleUploadedFile(name, raw) for name, raw in files]
        document = documents.create(self.owner, kind, title, uploads, replaces)
        self.assertEqual(document.status, "scanning")
        Upload.objects.filter(document_file__document=document).update(scan="clean")
        document = documents.refresh(document)
        self.assertEqual(document.status, "review", document.error)
        return document

    def settle(self, document):
        state = documents.review(document)
        for item in state["issues"]:
            if item["level"] in {"warning", "blocking"} and not item["resolution"]:
                documents.resolve_issue(self.owner, document, item["id"], "Checked against the printed plan.")
        document.refresh_from_db()
        return documents.review(document)

    def seating_ready(self, sheet=None, students=3):
        sheet, expected = sheet or seating_sheet()
        users = [self.student(e["roll"], e["name"]) for e in expected[:students]]
        document = self.upload("seating", [("plan.pdf", sheet.pdf()), ("plan.xlsx", sheet.xlsx())])
        documents.set_context(
            self.owner,
            document,
            {"date": "2027-01-20", "starts": "09:30", "ends": "12:30"},
        )
        document.refresh_from_db()
        return document, expected, users

    def gauss_exam_publisher(self):
        importer = User.objects.create_user(username="importer", email="importer@example.invalid")
        for name, permissions, scope in [
            ("Importer", ["documents.import"], Scope.objects.get(pk=1)),
            (
                "Gauss exams",
                ["content.exam.write", "content.exam.publish"],
                Scope.objects.get(batch=self.batches["Gauss"][0]),
            ),
        ]:
            Assignment.objects.create(
                user=importer,
                role=Role.objects.create(name=name, capabilities=permissions),
                scope=scope,
                assigned_by=self.owner,
                reason="Synthetic",
            )
        return importer

    # seating ------------------------------------------------------------------------------------

    def test_pdf_and_sheet_together_agree_and_differences_block(self):
        document, _, _ = self.seating_ready()
        self.assertEqual(document.result["compared_with"], "pdf")
        self.assertNotIn("formats_differ", codes(document.result))
        sheet, expected = seating_sheet()
        changed, _ = seating_sheet()
        block = next(b for b in changed.blocks if expected[5]["roll"] in b.text)
        block.text = block.text.replace(expected[5]["roll"], "E25B078123")
        other = self.upload("seating", [("plan.pdf", sheet.pdf()), ("plan.xlsx", changed.xlsx())])
        self.assertIn("formats_differ", codes(other.result, "blocking"))

    def test_publication_reaches_exactly_the_matched_students(self):
        document, expected, users = self.seating_ready()
        inactive = self.student(expected[3]["roll"], expected[3]["name"], active=False)
        self.student("E25B070000", "Unrelated Student")
        state = documents.review(document)
        self.assertIn("not_in_portal", codes(state))
        self.assertIn("inactive", codes(state))
        with self.assertRaisesMessage(ValidationError, "Resolve every blocking issue"):
            documents.publish(self.owner, document, state["fingerprint"])
        state = self.settle(document)
        with self.assertRaisesMessage(ValidationError, "changed after you reviewed"):
            documents.publish(self.owner, document, "0" * 64)
        documents.publish(self.owner, document, state["fingerprint"])
        document.refresh_from_db()
        self.assertEqual(document.status, "published")
        revision = document.revisions.get()
        notified = set(Recipient.objects.filter(revision=revision).values_list("user_id", flat=True))
        self.assertEqual(notified, {u.pk for u in users})
        self.assertNotIn(inactive.pk, notified)
        self.assertEqual(Seat.objects.filter(document=document).count(), 4)
        self.assertNotIn(expected[0]["roll"], revision.body)  # the public notice names nobody
        self.assertNotIn(expected[0]["name"], revision.body)
        lines = documents.personal_lines(revision, users[0])
        self.assertEqual(lines[0], f"Your seat: Room 901 · {expected[0]['position']}")
        self.assertIn("09:30–12:30", lines[1])
        self.assertEqual(documents.my_seats(users[1])[0]["position"], expected[1]["position"])
        self.assertEqual(Outbox.objects.filter(recipient__revision=revision).count(), 3)
        call_command("deliver_notifications", verbosity=0)
        sent = {m.to[0]: m.body for m in mail.outbox}
        starts = emails.when(documents.at(datetime.date(2027, 1, 20), "09:30"))
        self.assertEqual(
            sent[users[0].email].split("\n\n"),
            [
                f"Room 901, row 1 (doorside), left, bench 1\n{starts} to 12:30",
                f"See your exams:\n{emails.address('/examinations')}",
            ],
        )
        self.assertNotIn(", left, bench 1", sent[users[1].email])
        # A plan that takes the place of another says so, and tells a student who lost the seat.
        document.replaces = DocumentImport.objects.create(kind="seating", title="Old", author=self.owner)
        document.save(update_fields=["replaces"])
        # Only to those who were told about the other one.
        told = document.revisions.get()
        told.pk, told.number = None, 0
        told.save()
        document.replaces.revisions.add(told)
        Recipient.objects.create(revision=told, user=users[0])
        self.assertTrue(emails.post(revision.recipients.get(user=users[1]))[1].startswith("Room "))
        recipient = revision.recipients.get(user=users[0])
        self.assertTrue(emails.post(recipient)[1].startswith("The seating plan has changed.\n\nRoom 901"))
        Seat.objects.filter(document=document, student__user=users[0]).delete()
        self.assertTrue(emails.post(recipient)[1].startswith("You do not have a seat in this plan any more."))

    def test_seating_notice_is_filed_under_the_seated_batches(self):
        document, expected, users = self.seating_ready()
        for values in ({"area": 1}, {"category": 1}):
            with self.assertRaisesMessage(ValidationError, "Unexpected details"):
                documents.set_context(self.owner, document, values)
        other = self.student(expected[3]["roll"], expected[3]["name"], batch="Noether", group="Ring")
        gauss, noether = self.batches["Gauss"][0], self.batches["Noether"][0]
        importer = self.gauss_exam_publisher()
        state = self.settle(document)
        with self.assertRaisesMessage(PermissionDenied, "You cannot publish to Year 2 · Batch Noether."):
            documents.publish(importer, document, state["fingerprint"])
        documents.publish(self.owner, document, state["fingerprint"])
        item = document.revisions.get().item
        self.assertEqual(
            (item.kind, item.area.category.name, item.area.scope.year.number), ("exam", "Examinations", 2)
        )
        self.assertEqual(set(item.audience_keys), {f"batch:{gauss.pk}", f"batch:{noether.pk}"})
        self.assertEqual(item.audience_label, "Students seated in this plan")
        self.assertEqual(
            set(Recipient.objects.filter(revision__item=item).values_list("user_id", flat=True)),
            {u.pk for u in [*users, other]},
        )

    def test_batch_exam_publisher_can_publish_a_plan_for_only_their_batch(self):
        document, _, _ = self.seating_ready()
        gauss = Scope.objects.get(batch=self.batches["Gauss"][0])
        state = self.settle(document)
        importer = self.gauss_exam_publisher()
        documents.publish(importer, document, state["fingerprint"])
        self.assertEqual(document.revisions.get().item.area.scope, gauss)

    def test_corrections_are_audited_and_replace_static_issues(self):
        sheet, expected = seating_sheet()
        block = next(b for b in sheet.blocks if expected[0]["roll"] in b.text)
        block.text = block.text.replace(expected[0]["roll"], expected[1]["roll"])  # a duplicated roll
        document, _, _ = self.seating_ready((sheet, expected))
        state = documents.review(document)
        dupes = [i for i in state["issues"] if i["code"] == "duplicate_roll"]
        self.assertEqual(len(dupes), 2)
        key = next(r["key"] for r in state["rows"] if r["position"] == expected[0]["position"])
        with self.assertRaises(ValidationError):
            documents.edit_row(self.owner, document, key, {"roll": expected[0]["roll"]}, "")
        documents.edit_row(
            self.owner, document, key, {"roll": expected[0]["roll"]}, "Printed plan shows the right roll"
        )
        document.refresh_from_db()
        state = documents.review(document)
        self.assertNotIn("duplicate_roll", codes(state))
        row = next(r for r in state["rows"] if r["key"] == key)
        self.assertEqual((row["roll"], row["edited"]), (expected[0]["roll"], ["roll"]))
        documents.exclude_row(self.owner, document, key, "Student sits the exam elsewhere")
        document.refresh_from_db()
        self.assertTrue(next(r for r in documents.review(document)["rows"] if r["key"] == key)["excluded"])
        self.assertTrue(self.owner.audit_set.filter(action="document.edit").exists())

    def test_new_version_notifies_only_moved_or_removed_students(self):
        document, expected, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        moved, _ = seating_sheet()
        a = next(b for b in moved.blocks if expected[0]["roll"] in b.text)
        c = next(b for b in moved.blocks if expected[1]["roll"] in b.text)
        a.text, c.text = c.text, a.text  # two students swap seats
        document.refresh_from_db()
        newer = self.upload("seating", [("plan.pdf", moved.pdf())], replaces=document)
        documents.set_context(
            self.owner,
            newer,
            {"date": "2027-01-20", "starts": "09:30", "ends": "12:30"},
        )
        newer.refresh_from_db()
        self.assertEqual(documents.plan(newer)["changed"], 2)
        documents.publish(self.owner, newer, self.settle(newer)["fingerprint"])
        newer.refresh_from_db()
        revision = newer.revisions.get()
        self.assertEqual(revision.item_id, document.revisions.get().item_id)
        self.assertEqual(
            set(Recipient.objects.filter(revision=revision).values_list("user_id", flat=True)),
            {users[0].pk, users[1].pk},
        )
        self.assertEqual(documents.my_seats(users[0])[0]["position"], expected[1]["position"])
        self.assertEqual(len(documents.my_seats(users[0])), 1)  # the replaced plan no longer shows

    def replacement(self, document, title="End-semester exam", date="2027-01-20"):
        """The same sheet again as a new version of this plan, not published yet."""
        document.refresh_from_db()
        newer = self.upload("seating", [("plan.pdf", seating_sheet()[0].pdf())], title, document)
        documents.set_context(self.owner, newer, {"date": date, "starts": "09:30", "ends": "12:30"})
        newer.refresh_from_db()
        return newer

    def replace(self, document, **changes):
        newer = self.replacement(document, **changes)
        documents.publish(self.owner, newer, self.settle(newer)["fingerprint"])
        return newer

    def test_a_student_whose_seat_stays_the_same_still_reads_it_in_the_notice(self):
        document, expected, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        notice = Recipient.objects.get(user=users[0], revision__documents=document)
        client = Client()
        client.force_login(users[0])

        def seat():
            rows = client.get("/api/inbox").json()
            return next(row["personal"] for row in rows if row["id"] == notice.revision.item_id)

        before = seat()
        self.assertIn(expected[0]["position"], before[0])
        # Nobody moved, so this version has no notice of its own.
        same = self.replace(document)
        self.assertFalse(same.revisions.exists())
        self.assertEqual(seat(), before)
        # A student of another batch got a seat, so this version has a notice for other batches.
        self.student(expected[3]["roll"], expected[3]["name"], "Noether", "Ring")
        wider = self.replace(same)
        self.assertNotEqual(wider.revisions.get().item_id, notice.revision.item_id)
        self.assertFalse(Recipient.objects.filter(user=users[0], revision__documents=wider).exists())
        self.assertEqual(seat(), before)
        self.assertIn(f"Room {expected[0]['room']}", emails.post(notice)[1])
        # Somebody who really lost the seat is told so by the old notice too.
        Seat.objects.filter(document=wider, student__user=users[0]).delete()
        self.assertEqual(seat(), ["You do not have a seat in the current version of this plan."])

    def test_a_corrected_notice_still_shows_every_student_their_seat(self):
        document, expected, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        item = document.revisions.get().item
        staff, student = Client(), Client()
        staff.force_login(self.owner)
        student.force_login(users[0])

        def correct(body, tell):
            values = {"item_id": item.pk, "kind": "exam", "title": item.title, "body": body, "summary": body}
            saved = staff.post("/api/posts", values, content_type="application/json")
            self.assertEqual(saved.status_code, 201, saved.content)
            route = f"/api/revisions/{saved.json()['revision_id']}/publish"
            sent = staff.post(route, {"tell": tell}, content_type="application/json")
            self.assertEqual(sent.status_code, 200, sent.content)
            [row] = [row for row in student.get("/api/inbox").json() if row["id"] == item.pk]
            self.assertIn(expected[0]["position"], row["personal"][0])
            return Recipient.objects.get(user=users[0], revision=saved.json()["revision_id"])

        correct("Bring water.", False)
        text = emails.post(correct("Bring a pen.", True))[1]
        self.assertTrue(text.startswith(f"What changed: Bring a pen.\n\nRoom {expected[0]['room']}"), text)
        # A new plan afterwards says that the plan changed, not the words.
        newer = self.replace(document, date="2027-01-25")
        told = Recipient.objects.get(user=users[0], revision__documents=newer)
        self.assertEqual(told.revision.item, item)
        self.assertTrue(emails.post(told)[1].startswith("The seating plan has changed."))

    def test_a_cancelled_exam_can_be_taken_down(self):
        document, _, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        newer = self.replace(document, date="2027-01-25")
        importer = User.objects.create_user(username="only.imports", email="only@example.invalid")
        role = Role.objects.create(name="Imports", capabilities=["documents.import"])
        college = Scope.objects.get(pk=1)
        Assignment.objects.create(user=importer, role=role, scope=college, assigned_by=self.owner, reason="T")
        with self.assertRaises(PermissionDenied):
            documents.withdraw(importer, newer, "Cancelled")
        with self.assertRaisesRegex(ValidationError, "newer version"):
            documents.withdraw(self.owner, document, "Cancelled")
        with self.assertRaises(ValidationError):
            documents.withdraw(self.owner, newer, " ")
        item = document.revisions.get().item
        staff = Client()
        staff.force_login(self.owner)
        answer = staff.post(
            f"/api/documents/{newer.pk}/withdraw",
            json.dumps({"reason": "The exam moves to February."}),
            content_type="application/json",
        )
        self.assertEqual((answer.status_code, answer.json()["status"]), (200, "withdrawn"), answer.content)
        # The version before it does not come back, and the notice says why the seats are gone.
        self.assertEqual({documents.my_seats(user) == [] for user in users}, {True})
        told = publishing.operative(item)
        self.assertIn("The exam moves to February.", told.body)
        self.assertEqual(set(told.recipients.values_list("user", flat=True)), {u.pk for u in users})
        client = Client()
        client.force_login(users[0])
        [row] = [r for r in client.get("/api/inbox").json() if r["id"] == item.pk]
        self.assertEqual((row["title"][:23], row["personal"]), ("Seating plan taken down", []))
        self.assertNotIn("Room", emails.post(told.recipients.get(user=users[0]))[1])
        # The notice is an ordinary post now.
        publishing.take_down(self.owner, item, "Old news")
        self.assertFalse(CalendarEvent.objects.filter(seat__document=newer, deleted=False).exists())

    def test_taking_down_an_exam_that_is_over_tells_nobody(self):
        document, _, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        item, count = document.revisions.get().item, Recipient.objects.count()
        with patch(
            "django.utils.timezone.now", return_value=documents.at(datetime.date(2027, 1, 21), "09:00")
        ):
            documents.withdraw(self.owner, document, "Wrong plan")
            with self.assertRaisesRegex(ValidationError, "Upload the plan again"):
                publishing.put_back(self.owner, item)
        item.refresh_from_db()
        self.assertTrue(item.withdrawn)
        self.assertEqual(Recipient.objects.count(), count)

    def test_a_draft_that_follows_a_plan_taken_down_tells_everybody(self):
        document, _, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        draft = self.replacement(document)
        documents.withdraw(self.owner, document, "Too early")
        self.assertEqual(documents.plan(draft)["notify"], len(users))
        documents.publish(self.owner, draft, self.settle(draft)["fingerprint"])
        self.assertEqual(draft.revisions.get().recipients.count(), len(users))
        self.assertEqual(len(documents.my_seats(users[0])), 1)

    def test_a_version_that_moves_nobody_does_not_leave_the_old_notice_behind(self):
        document, _, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        same = self.replace(document)
        self.assertFalse(same.revisions.exists())
        later = self.replace(same, date="2027-01-25")
        self.assertEqual(later.revisions.get().item, document.revisions.get().item)
        client = Client()
        client.force_login(users[0])
        notices = ContentItem.objects.filter(revisions__documents__kind="seating").distinct()
        self.assertEqual(notices.count(), 1)
        self.assertIn("25", publishing.operative(notices.get()).body)

    def test_a_reason_cannot_replace_the_date_or_a_time_that_works(self):
        document, expected, _ = self.seating_ready()
        for context, code in (
            ({"date": ""}, "missing_date"),
            ({"date": "2027-01-20", "starts": ""}, "missing_starts"),
            ({"starts": "12:30", "ends": "09:30"}, "bad_times"),
        ):
            with self.subTest(code):
                documents.set_context(self.owner, document, context)
                document.refresh_from_db()
                state = documents.review(document)
                found = next(i for i in state["issues"] if i["code"] == code)
                self.assertTrue(found["must_fix"])
                with self.assertRaisesMessage(ValidationError, found["message"]):
                    documents.resolve_issue(self.owner, document, found["id"], "Fine as it is")
                with self.assertRaises(ValidationError):
                    documents.publish(self.owner, document, state["fingerprint"])
        documents.set_context(self.owner, document, {"starts": "09:30", "ends": "12:30"})
        document.refresh_from_db()
        extra = {"roll": expected[0]["roll"], "name": "", "room": "999", "position": "Seat 1"}
        documents.edit_row(self.owner, document, "new", extra, "Added by hand")
        document.refresh_from_db()
        twice = [i for i in documents.review(document)["issues"] if i["code"] == "duplicate_roll"]
        self.assertEqual([i["must_fix"] for i in twice], [True, True])
        document.refresh_from_db()
        self.assertEqual(document.status, "review")

    def test_an_accepted_problem_does_not_cover_a_later_one(self):
        document, expected, users = self.seating_ready()
        key = next(r["key"] for r in documents.review(document)["rows"] if r["roll"] == expected[0]["roll"])

        def edit(**values):
            documents.edit_row(self.owner, document, key, values, "The printed plan says so")
            document.refresh_from_db()

        def answered(code):
            return [bool(i["resolution"]) for i in documents.review(document)["issues"] if i["code"] == code]

        edit(name="Someone Different")
        self.settle(document)
        self.assertEqual((answered("name_differs"), answered("not_in_portal")), ([True], [True]))
        # The same row, now with another student whose name differs too.
        self.student("E25B070555", "Quite Another")
        edit(roll="E25B070555")
        self.assertEqual(answered("name_differs"), [False])
        self.settle(document)
        # As many unknown students as before, but not the same ones.
        Student.objects.filter(user=users[1]).update(registration="GONE1")
        self.student(expected[5]["roll"], expected[5]["name"])
        self.assertEqual(answered("not_in_portal"), [False])
        state = self.settle(document)
        documents.publish(self.owner, document, state["fingerprint"])
        document.refresh_from_db()
        # What was accepted stays on record, also when the students change afterwards.
        Student.objects.filter(user=users[2]).update(registration="GONE2")
        self.assertEqual(answered("not_in_portal"), [True])

    def release(self, document):
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        document.refresh_from_db()
        return document

    def row_key(self, document, roll):
        return next(r["key"] for r in documents.review(document)["rows"] if r["roll"] == roll)

    def test_a_new_date_for_other_batches_replaces_the_old_notice(self):
        document, expected, users = self.seating_ready()
        old = self.release(document).revisions.get().item
        self.student(expected[3]["roll"], expected[3]["name"], "Noether", "Ring")
        newer = self.replace(document, date="2027-01-25")
        revision = newer.revisions.get()
        self.assertNotEqual(revision.item_id, old.pk)
        self.assertEqual(revision.recipients.count(), 4)
        old.refresh_from_db()
        self.assertTrue(old.withdrawn)
        with self.assertRaisesMessage(ValidationError, "newer version"):
            publishing.put_back(self.owner, old)

    def test_a_new_exam_name_is_told_and_needs_the_right_to_publish(self):
        document, _, users = self.seating_ready()
        self.release(document)
        importer = self.gauss_exam_publisher()
        Assignment.objects.filter(user=importer, role__name="Gauss exams").delete()
        same = self.replacement(document)
        self.assertEqual(documents.plan(same)["changed"], 0)
        with self.assertRaises(PermissionDenied):
            documents.publish(importer, same, self.settle(same)["fingerprint"])
        documents.discard(self.owner, same, "Not this one")
        renamed = self.replacement(document, title="Mid-semester exam")
        self.assertEqual(documents.plan(renamed)["changed"], 3)
        self.release(renamed)
        self.assertEqual(renamed.revisions.get().recipients.count(), 3)

    def test_values_that_do_not_fit_are_pointed_out_before_publishing(self):
        document, expected, _ = self.seating_ready()
        key = self.row_key(document, expected[0]["roll"])
        with self.assertRaisesMessage(ValidationError, "40"):
            documents.edit_row(self.owner, document, key, {"room": "R" * 41}, "Moved to the hall")
        next(s for s in document.result["seats"] if s["key"] == key)["position"] = "P" * 201
        document.save()
        found = next(i for i in documents.review(document)["issues"] if i["code"].startswith("too_long"))
        self.assertEqual((found["must_fix"], found["row"]), (True, key))
        documents.edit_row(self.owner, document, key, {"position": "Bench 1"}, "Shortened")
        document.refresh_from_db()
        self.assertFalse([c for c in codes(documents.review(document)) if c.startswith("too_long")])

    def test_what_the_colours_say_reaches_the_review(self):
        document, expected, _ = self.seating_ready()
        key = self.row_key(document, expected[0]["roll"])
        document.result["issues"].append(
            {**documents.issue("colour_mismatch", "warning", "Look", key), "id": "c1"}
        )
        self.assertIn("colour_mismatch", codes(documents.review(document)))

    def test_names_count_as_the_same_only_when_one_holds_the_other(self):
        for one, two in [
            ("Asha Rao", "Rao Asha"),
            ("Asha Rao", "Asha Devi Rao"),
            ("A. Rao", "Asha Rao"),
            ("José Rao", "Jose Rao"),
            ("", "Asha Rao"),
            ("Asharao", "Asha Rao"),
        ]:
            self.assertTrue(documents.same_name(one, two), (one, two))
        for one, two in [("Asha Rao", "Ravi Rao"), ("Asha Kumar Rao", "Asha Sen"), ("B. Rao", "Asha Rao")]:
            self.assertFalse(documents.same_name(one, two), (one, two))

    def test_a_short_storage_outage_does_not_fail_an_import(self):
        files_ = [SimpleUploadedFile("plan.pdf", seating_sheet()[0].pdf())]
        document = documents.create(self.owner, "seating", "Exam", files_)
        Upload.objects.filter(document_file__document=document).update(scan="clean")
        broken = EndpointConnectionError(endpoint_url="https://storage.example")
        with patch("portal.upload_storage.client") as client:
            client.return_value.get_object.side_effect = broken
            self.assertEqual(documents.refresh(document).status, "scanning")
        self.assertEqual(documents.refresh(document).status, "review")

    def test_a_plan_gets_one_new_version_at_a_time(self):
        document, _, _ = self.seating_ready()
        self.release(document)
        store = files.store

        def meanwhile(*args):
            DocumentImport.objects.create(
                kind="seating", title="Theirs", author=self.owner, replaces=document
            )
            return store(*args)

        with (
            patch("portal.documents.files.store", side_effect=meanwhile),
            self.assertRaisesMessage(ValidationError, "already uploaded"),
        ):
            self.replacement(document)
        self.assertEqual(document.replacements.count(), 1)

    def test_a_row_that_is_left_out_still_names_its_student(self):
        document, expected, users = self.seating_ready()
        key = self.row_key(document, expected[0]["roll"])
        documents.exclude_row(self.owner, document, key, "Sits elsewhere")
        document.refresh_from_db()
        row = next(r for r in documents.review(document)["rows"] if r["key"] == key)
        self.assertEqual(row["student"]["name"], users[0].get_full_name())

    def test_a_deactivated_student_is_not_counted_or_told(self):
        document, _, users = self.seating_ready()
        self.release(document)
        User.objects.filter(pk=users[0].pk).update(is_active=False)
        newer = self.replacement(document)
        state = documents.plan(newer)
        self.assertEqual((state["changed"], state["removed"]), (0, 0))
        self.assertIn("1 student has a deactivated account", str(documents.review(newer)["issues"]))
        self.release(newer)
        self.assertFalse(newer.revisions.exists())

    def test_a_deactivated_student_has_a_seat_once_the_account_is_back(self):
        document, expected, users = self.seating_ready()
        # The publisher may not write to this batch, and does not have to: nobody there is told.
        away = self.student(expected[3]["roll"], expected[3]["name"], "Noether", "Ring", active=False)
        importer = self.gauss_exam_publisher()

        def publish(plan):
            documents.publish(importer, plan, self.settle(plan)["fingerprint"])

        publish(document)
        newer = self.replacement(document, title="Another name")
        publish(newer)
        self.assertEqual(
            {r.user for plan in (document, newer) for r in plan.revisions.get().recipients.all()}, set(users)
        )
        User.objects.filter(pk=away.pk).update(is_active=True)
        self.assertEqual(documents.my_seats(away)[0]["position"], expected[3]["position"])
        # From now on the student counts like everybody else.
        later = self.replacement(newer, title="Another name", date="2027-01-21")
        self.assertEqual(documents.plan(later)["changed"], 4)
        with self.assertRaises(PermissionDenied):
            documents.withdraw(importer, newer, "Wrong day")

    def test_a_plan_that_went_out_asks_nothing_more(self):
        document, expected, users = self.seating_ready()
        self.release(document)
        accepted = len(documents.review(document)["issues"])
        User.objects.filter(pk=users[0].pk).update(is_active=False)
        User.objects.filter(pk=users[1].pk).update(first_name="Renamed", last_name="Person")
        self.student(expected[3]["roll"], expected[3]["name"])
        client = Client()
        client.force_login(self.owner)
        shown = client.get(f"/api/documents/{document.pk}").json()
        self.assertEqual((shown["open_blocking"], shown["open_warnings"]), (0, 0))
        self.assertEqual(len(shown["issues"]), accepted)
        # Whoever was added later has no seat in this version.
        self.assertEqual(shown["plan"], {"students": 2, "not_in_portal": len(expected) - 3})

    def test_the_list_keeps_every_published_plan(self):
        document, _, _ = self.seating_ready()
        self.release(document)
        self.replace(document)
        DocumentImport.objects.bulk_create(
            DocumentImport(kind="seating", title=f"Old {n}", author=self.owner, status="discarded")
            for n in range(201)
        )
        client = Client()
        client.force_login(self.owner)
        with CaptureQueriesContext(connection) as asked:
            listed = client.get("/api/documents?kind=seating").json()
        self.assertEqual(len(listed), 202)
        self.assertTrue(next(d for d in listed if d["id"] == str(document.pk))["replaced"])
        self.assertLess(len(asked), 30)

    def test_an_accepted_double_seat_does_not_cover_another_pair(self):
        document, expected, _ = self.seating_ready()

        def seat(roll, like):
            place = {f: like[f] for f in ("room", "position")}
            key = self.row_key(document, roll)
            documents.edit_row(self.owner, document, key, place, "Sits there")
            document.refresh_from_db()

        def answered():
            found = [i for i in documents.review(document)["issues"] if i["code"] == "duplicate_seat"]
            return [bool(i["resolution"]) for i in found]

        seat(expected[1]["roll"], expected[0])
        self.settle(document)
        self.assertTrue(all(answered()))
        seat(expected[1]["roll"], {"room": "77", "position": "Bench 1"})
        seat(expected[2]["roll"], expected[0])
        self.assertEqual(answered(), [False, False])

    def test_students_in_no_batch_are_pointed_out_and_need_the_whole_college(self):
        document, expected, users = self.seating_ready()
        Membership.objects.filter(student__user=users[0]).update(ends=timezone.now())
        found = next(i for i in documents.review(document)["issues"] if i["code"] == "no_batch")
        self.assertEqual(found["level"], "warning")
        self.assertIn(expected[0]["roll"], found["message"])
        state = self.settle(document)
        with self.assertRaisesMessage(PermissionDenied, "in no batch now"):
            documents.publish(self.gauss_exam_publisher(), document, state["fingerprint"])
        self.release(document)

    def test_an_exam_that_is_over_or_clashes_with_another_is_pointed_out(self):
        document, expected, users = self.seating_ready()
        documents.set_context(self.owner, document, {"date": "2026-01-20"})
        document.refresh_from_db()
        over = next(i for i in documents.review(document)["issues"] if i["code"] == "exam_over")
        self.assertEqual((over["level"], over["must_fix"]), ("warning", False))
        self.assertIn("20 Jan 2026", over["message"])
        documents.set_context(self.owner, document, {"date": "2027-01-20"})
        document.refresh_from_db()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])

        def clashes(other):
            other.refresh_from_db()
            return [i["message"] for i in documents.review(other)["issues"] if i["code"] == "other_exam"]

        def exam(title, replaces=None, **times):
            files = [("plan.pdf", seating_sheet()[0].pdf())]
            other = self.upload("seating", files, title, replaces)
            documents.set_context(self.owner, other, {"date": "2027-01-20", **times})
            return other

        second = exam("Physics", starts="12:00", ends="13:00")
        [message] = clashes(second)
        self.assertIn(f"{len(users)} students already have a seat in “End-semester exam”", message)
        self.assertIn(expected[0]["roll"], message)
        documents.set_context(self.owner, second, {"starts": "12:30", "ends": "13:30"})
        self.assertEqual(clashes(second), [])  # one starts when the other ends
        document.refresh_from_db()
        newer = exam("End-semester exam", document, starts="10:00", ends="13:00")
        self.assertEqual(clashes(newer), [])  # it takes the place of the plan it overlaps

    def test_an_upload_that_failed_does_not_stop_the_next_correction(self):
        document, _, _ = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        document.refresh_from_db()

        def correct():
            raw = SimpleUploadedFile("plan.pdf", seating_sheet()[0].pdf())
            return documents.create(self.owner, "seating", "Corrected", [raw], document)

        failed = correct()
        Upload.objects.filter(document_file__document=failed).update(scan="infected")
        self.assertEqual(documents.refresh(failed).status, "failed")
        waiting = correct()
        with self.assertRaisesMessage(ValidationError, "Publish or discard it first"):
            correct()
        client = Client()
        client.force_login(self.owner)
        for one in (failed, waiting):  # the second one still waits for its scan
            answer = client.post(
                f"/api/documents/{one.pk}/discard",
                {"reason": "Wrong file"},
                content_type="application/json",
            )
            self.assertEqual((answer.status_code, answer.json()["status"]), (200, "discarded"))
        self.assertEqual(correct().status, "scanning")
        with self.assertRaisesMessage(ValidationError, "Only a document under review"):
            documents.discard(self.owner, document, "A published plan stays")

    def test_the_schedule_holds_only_the_readers_own_seat(self):
        document, expected, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        client = Client()

        def seats(user):
            client.force_login(user)
            return client.get("/api/my-schedule").json()["seats"]

        for person, user in zip(expected[:2], users[:2], strict=True):
            self.assertEqual(
                [(s["exam"], s["position"]) for s in seats(user)], [(document.title, person["position"])]
            )
        self.assertEqual(seats(self.owner), [])  # staff who can read the whole plan have no seat in it

    def test_a_week_keeps_its_exams_after_they_are_over(self):
        document, _, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        week = documents.monday(documents.today())
        earlier = week - datetime.timedelta(days=7)
        Seat.objects.filter(document=document).update(
            starts=documents.at(earlier, "10:00"), ends=documents.at(earlier, "12:00")
        )
        client = Client()

        def schedule(user, asked=None):
            client.force_login(user)
            return client.get("/api/my-schedule", {"week": asked.isoformat()} if asked else {}).json()

        found = schedule(users[0], earlier)
        self.assertEqual([s["exam"] for s in found["exams"]], [document.title])
        self.assertEqual(found["seats"], [])  # Examinations shows only what is still to come
        self.assertEqual(schedule(users[0])["exams"], [])  # without a week, it is this one
        self.assertEqual(schedule(self.owner, earlier)["exams"], [])

    def test_permissions_and_private_paths(self):
        document, _, users = self.seating_ready()
        with self.assertRaises(PermissionDenied):
            documents.create(self.publisher, "seating", "x", [SimpleUploadedFile("a.pdf", b"%PDF-")])
        publisher = Client()
        publisher.force_login(self.publisher)
        self.assertEqual(publisher.get("/api/documents").status_code, 403)
        self.assertEqual(publisher.get(f"/api/documents/{document.pk}").status_code, 403)
        source = document.result["upload"]
        self.assertEqual(publisher.get(f"/api/documents/{document.pk}/source/{source}").status_code, 403)
        self.assertEqual(publisher.get(f"/api/files/{source}").status_code, 403)
        student = Client()
        student.force_login(users[0])
        self.assertEqual(student.get(f"/api/documents/{document.pk}").status_code, 403)
        role = Role.objects.create(name="Exam office", rank=5, capabilities=["documents.import"])
        Assignment.objects.create(
            user=self.publisher,
            role=role,
            scope=Scope.objects.get(pk=1),
            assigned_by=self.owner,
            reason="Synthetic",
        )
        self.assertEqual(publisher.get(f"/api/documents/{document.pk}").status_code, 200)
        response = publisher.get(f"/api/documents/{document.pk}/source/{source}")
        self.assertEqual((response.status_code, response["Cache-Control"]), (200, "private, no-store"))
        anonymous = Client()
        self.assertIn(anonymous.get("/api/my-schedule").status_code, {401, 403})

    def test_api_review_round_trip(self):
        document, _, _ = self.seating_ready()
        client = Client()
        client.force_login(self.owner)
        body = client.get(f"/api/documents/{document.pk}").json()
        self.assertEqual(body["status"], "review")
        self.assertEqual(len(body["rows"]), len(seating_sheet()[1]))
        self.assertEqual(body["plan"]["students"], 3)
        target = next(i for i in body["issues"] if i["level"] == "warning")
        reply = client.post(
            f"/api/documents/{document.pk}/resolve",
            {"issue": target["id"], "reason": ""},
            content_type="application/json",
        )
        self.assertEqual(reply.status_code, 200, reply.content)
        self.assertTrue(next(i for i in reply.json()["issues"] if i["id"] == target["id"])["resolution"])
        reply = client.post(
            f"/api/documents/{document.pk}/publish",
            {"fingerprint": body["fingerprint"]},
            content_type="application/json",
        )
        self.assertEqual(reply.status_code, 400)

    # timetable ----------------------------------------------------------------------------------

    def timetable_ready(self, sheet=None):
        sheet, _ = sheet or timetable_sheet()
        document = self.upload("timetable", [("tt.xlsx", sheet.xlsx())], title="Sem 3 timetable")
        return document

    def test_timetable_labels_map_by_name_and_alias(self):
        document = self.timetable_ready()
        mapping = documents.review(document)["mapping"]
        self.assertEqual(mapping["batch"]["gauss batch"]["id"], self.batches["Gauss"][0].pk)
        self.assertEqual(
            mapping["group"]["noether batch/field"]["id"], self.batches["Noether"][1]["Field"].pk
        )
        renamed, _ = timetable_sheet()
        for block in renamed.blocks:
            if block.text == "Gauss Batch":
                block.text = "G-Section"
        other = self.timetable_ready((renamed, None))
        self.assertIn("unmapped_batch_g section", codes(documents.review(other), "blocking"))
        documents.map_label(self.owner, other, "batch", "g section", self.batches["Gauss"][0].pk)
        other.refresh_from_db()
        self.assertEqual(
            documents.review(other)["mapping"]["batch"]["g section"]["id"], self.batches["Gauss"][0].pk
        )
        self.assertTrue(LabelAlias.objects.filter(kind="batch", label="g section").exists())

    def test_timetable_links_only_subjects_offered_in_its_period(self):
        document = self.timetable_ready()
        for values in ({"category": 1}, {"area": 1}):
            with self.assertRaisesMessage(ValidationError, "Unexpected details"):
                documents.set_context(self.owner, document, values)
        gauss = self.batches["Gauss"][0]
        taught = Subject.objects.create(code="STATS", name="Stats")
        idle = Subject.objects.create(code="GEO", name="Geometry")
        self.assertEqual(list(documents.offered_subjects(document).filter(pk__in=[taught.pk, idle.pk])), [])
        academic.create_offering(self.owner, {"subject": taught, "period": gauss.period, "batches": [gauss]})
        client = Client()
        client.force_login(self.owner)
        body = client.get(f"/api/documents/{document.pk}").json()
        self.assertEqual(set(body["options"]), {"batches", "groups", "subjects"})
        offered = [s["label"] for s in body["options"]["subjects"]]
        self.assertIn("STATS · Stats", offered)
        self.assertNotIn("GEO · Geometry", offered)
        mapping = documents.review(document)["mapping"]["subject"]
        self.assertEqual((mapping["stats"]["id"], mapping["geo"]["id"]), (taught.pk, None))
        with self.assertRaisesMessage(ValidationError, "Choose a subject offered"):
            documents.map_label(self.owner, document, "subject", "geo", idle.pk)

    def test_timetable_publication_targets_lab_groups(self):
        prime = self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        ring = self.student("E25B070102", "Ring Student", "Noether", "Ring")
        document = self.timetable_ready()
        state = self.settle(document)
        documents.publish(self.owner, document, state["fingerprint"])
        self.assertEqual(ClassSession.objects.filter(document=document).count(), 9)
        self.assertEqual(
            set(document.coverages.values_list("starts", "ends")),
            {(datetime.date(2026, 11, 2), datetime.date(2026, 11, 8))},  # the week the sheet names
        )
        self.assertEqual(document.revisions.count(), 2)
        self.assertEqual(
            set(document.revisions.values_list("item__area__category__name", flat=True)), {"Timetable"}
        )
        week = datetime.date(2026, 11, 2)
        mine = documents.my_sessions(prime, week)["sessions"]
        theirs = documents.my_sessions(ring, week)["sessions"]
        self.assertIn("Stats", [s["subject"] for s in mine])
        self.assertNotIn("Stats", [s["subject"] for s in theirs])
        self.assertIn("GEO", [s["subject"] for s in theirs])
        self.assertIn("Contest", [s["subject"] for s in mine])
        self.assertIn("Contest", [s["subject"] for s in theirs])
        local = lambda v: datetime.datetime.fromisoformat(v).astimezone(documents.zone()).strftime("%a %H:%M")  # noqa: E731
        nt = next(s for s in theirs if s["subject"] == "Number Theory" and s["kind"] == "Tutorial")
        self.assertEqual((local(nt["starts"]), local(nt["ends"])), ("Mon 12:00", "Mon 14:00"))
        staff = timetables.week(self.owner, self.batches["Gauss"][0].pk, "2026-11-02")["sessions"]
        self.assertEqual(
            [(s["subject"], s["labs"]) for s in staff if s["kind"] in {"Lab", "Tutorial"}],
            [("Stats", ["Prime"]), ("Number Theory", ["Square"])],
        )
        self.assertLessEqual({s["id"] for s in mine}, {s["id"] for s in staff})
        self.assertEqual(timetables.day("2026-11-02")["rooms"], ["601", "602", "603", "604", "605", "606"])
        revision = document.revisions.filter(item__area__scope__batch=self.batches["Gauss"][0]).get()
        self.assertTrue(Recipient.objects.filter(revision=revision, user=prime).exists())
        self.assertFalse(Recipient.objects.filter(revision=revision, user=ring).exists())
        self.assertTrue(any("Stats Lab" in line for line in documents.personal_lines(revision, prime)))

    def test_timetable_new_version_notifies_only_changed_batches(self):
        self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        document = self.timetable_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        changed, _ = timetable_sheet()
        for block in changed.blocks:
            if block.text.startswith("GEO Lab"):
                block.text = "GEO Lab\n(Ring = 607)"  # a room change for Noether only
        newer = self.upload("timetable", [("tt.xlsx", changed.xlsx())], title="Room change")
        newer.refresh_from_db()
        planned = documents.plan(newer)
        self.assertEqual([b["label"] for b in planned["batches"] if b["changed"]], ["Year 2 · Batch Noether"])
        self.assertEqual(planned["replaces"][0]["title"], "Sem 3 timetable")
        self.assertEqual(planned["notify"], 0)  # only Gauss has a student
        documents.publish(self.owner, newer, self.settle(newer)["fingerprint"])
        self.assertEqual(
            list(newer.revisions.values_list("item__area__scope__batch__name", flat=True)), ["Noether"]
        )

    def test_changing_the_documents_week_needs_acknowledging(self):
        document = self.timetable_ready()
        self.assertNotIn("week_changed", codes(documents.review(document)))
        dates = lambda first, last: {"starts_on": first, "ends_on": last}  # noqa: E731
        documents.set_context(self.owner, document, dates("2026-10-26", "2026-12-20"))
        document.refresh_from_db()
        self.assertNotIn("week_changed", codes(documents.review(document)))  # still includes that week
        documents.set_context(self.owner, document, dates("2026-12-21", "2026-12-27"))
        document.refresh_from_db()
        first = next(i for i in documents.review(document)["issues"] if i["code"] == "week_changed")
        self.assertEqual(first["level"], "warning")
        self.assertIn("2 Nov 2026", first["message"])
        documents.resolve_issue(self.owner, document, first["id"], "")
        documents.set_context(self.owner, document, dates("2026-12-28", "2027-01-03"))
        document.refresh_from_db()
        again = next(i for i in documents.review(document)["issues"] if i["code"] == "week_changed")
        self.assertIsNone(again["resolution"])  # different dates must be acknowledged again

    def test_edits_that_double_book_a_group_block(self):
        document = self.timetable_ready()
        state = documents.review(document)
        stats = next(r for r in state["rows"] if r["subject"] == "Stats")
        documents.edit_row(self.owner, document, stats["key"], {"start": "09:00", "end": "10:00"}, "Moved")
        document.refresh_from_db()
        self.assertIn("double_booked", codes(documents.review(document), "blocking"))

    def test_calendar_sync_reports_itself_off_without_configuration(self):
        client = Client()
        client.force_login(self.owner)
        body = client.get("/api/calendar/status").json()
        self.assertFalse(body["configured"])
        self.assertIn("GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE", body["detail"])


class FakeCalendar:
    """Just enough of the Google Calendar API to check what the connector asks for."""

    def __init__(self):
        self.calendars, self.events, self.acl, self.lists, self.calls, self.fail = (
            {},
            {},
            set(),
            set(),
            [],
            [],
        )
        self.lose_next_create = False
        self.made = 0

    def __call__(self, request):
        import base64
        import json as jsonlib

        import httpx

        if request.url.host == "oauth2.googleapis.com":
            assertion = dict(x.split("=", 1) for x in request.content.decode().split("&"))["assertion"]
            payload = assertion.split(".")[1]
            claims = jsonlib.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            return httpx.Response(200, json={"access_token": "as:" + claims["sub"], "expires_in": 3600})
        who = request.headers["Authorization"].removeprefix("Bearer as:")
        path = request.url.path.removeprefix("/calendar/v3/")
        self.calls.append((request.method, path, who))
        if self.fail:
            return httpx.Response(self.fail.pop(0), json={"error": {"errors": [{"reason": "backendError"}]}})
        parts = path.split("/")
        body = jsonlib.loads(request.content) if request.content else {}
        if path == "calendars":
            cid = f"cal{len(self.calendars) + 1}@group.calendar.google.com"
            self.calendars[cid] = body
            return httpx.Response(200, json={"id": cid})
        if path == "users/me/calendarList" and request.method == "GET":
            return httpx.Response(200, json={"items": [{"id": k, **c} for k, c in self.calendars.items()]})
        if path == "users/me/calendarList":
            self.lists.add((who, body["id"]))
            return httpx.Response(200, json={"id": body["id"]})
        calendar = who if parts[1] == "primary" else parts[1]
        if len(parts) == 2 and request.method == "PATCH":
            self.calendars[calendar].update(body)
            return httpx.Response(200, json={"id": calendar})
        if parts[2] == "acl":
            if request.method == "POST":
                self.acl.add((calendar, body["scope"]["value"]))
                return httpx.Response(200, json={"id": "user:" + body["scope"]["value"]})
            self.acl.discard((calendar, parts[3].removeprefix("user:")))
            return httpx.Response(204)
        if len(parts) == 3 and request.method == "GET":
            wanted = request.url.params["privateExtendedProperty"].split("=", 1)[1]
            items = [
                {"id": eid}
                for (cal, eid), e in self.events.items()
                if cal == calendar and e["extendedProperties"]["private"]["portal"] == wanted
            ]
            return httpx.Response(200, json={"items": items})
        if len(parts) == 3:
            self.made += 1
            eid = f"ev{self.made}"
            self.events[(calendar, eid)] = body
            if self.lose_next_create:  # Google made it but the answer never arrived
                self.lose_next_create = False
                return httpx.Response(503, json={"error": {"errors": [{"reason": "backendError"}]}})
            return httpx.Response(200, json={"id": eid})
        key = (calendar, parts[3])
        if key not in self.events:
            return httpx.Response(404, json={"error": {"errors": [{"reason": "notFound"}]}})
        if request.method == "DELETE":
            del self.events[key]
            return httpx.Response(204)
        self.events[key] = body
        return httpx.Response(200, json={"id": parts[3]})


class CalendarSyncTests(DocumentFlowTests):
    """Runs the document flow's helpers with calendar sync configured against FakeCalendar."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        cls.keydir = tempfile.TemporaryDirectory()
        cls.keyfile = f"{cls.keydir.name}/synthetic-service-account.json"
        with open(cls.keyfile, "w") as out:
            json.dump(
                {
                    "type": "service_account",
                    "client_email": "sync@synthetic.iam.example",
                    "private_key": pem.decode(),
                    "private_key_id": "synthetic",
                },
                out,
            )
        cls.settings_override = override_settings(
            GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE=cls.keyfile,
            GOOGLE_CALENDAR_OWNER="timetable@example.edu",
            GOOGLE_CALENDAR_DOMAIN="example.edu",
        )
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        cls.keydir.cleanup()
        super().tearDownClass()

    def setUp(self):
        import httpx

        super().setUp()
        self.google = FakeCalendar()
        google_calendar.transport = httpx.MockTransport(self.google)
        google_calendar._tokens.clear()
        self.addCleanup(setattr, google_calendar, "transport", None)

    def drain(self, limit=500):
        done = 0
        while done < limit and google_calendar.process_one():
            done += 1
        return done

    # The inherited flow tests run here too, now with sync configured. These add the calendar checks.

    def test_class_calendars_are_shared_once_and_events_are_not_duplicated(self):
        prime = self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        ring = self.student("E25B070102", "Ring Student", "Noether", "Ring")
        outsider = self.student("E25B070103", "Other Domain", "Noether", "Ring")
        outsider.email = "other@example.invalid"
        outsider.save()
        document = self.timetable_ready()
        today = self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        groups = LabGroup.objects.filter(batch__in=[b for b, _ in self.batches.values()])
        self.assertEqual(CalendarShare.objects.count(), groups.count())
        self.google.lose_next_create = True
        self.drain()
        self.assertEqual(
            CalendarEvent.objects.exclude(status="synced").count(), 1
        )  # the lost create waits to retry
        CalendarEvent.objects.update(next_attempt=timezone.now())
        self.drain()
        self.assertFalse(CalendarEvent.objects.exclude(status="synced").exists())
        self.assertEqual(len(self.google.calendars), groups.count())
        expected_events = sum(
            len(set(s.lab_groups.all()) | set(LabGroup.objects.filter(batch__in=s.batches.all())))
            for s in ClassSession.objects.filter(document=document)
        )
        self.assertEqual(len(self.google.events), expected_events)  # the lost create was found, not repeated
        prime_cal = CalendarShare.objects.get(lab_group__name="Prime").calendar_id
        ring_cal = CalendarShare.objects.get(lab_group__name="Ring").calendar_id
        self.assertIn((prime_cal, prime.email), self.google.acl)
        self.assertIn((prime.email, prime_cal), self.google.lists)
        self.assertNotIn((prime_cal, ring.email), self.google.acl)
        self.assertNotIn((ring_cal, outsider.email), self.google.acl)
        stats = [
            e
            for (cal, _), e in self.google.events.items()
            if cal == prime_cal and e["summary"] == "Stats Lab"
        ]
        self.assertEqual(stats[0]["location"], "Room 605, 606")
        self.assertEqual(stats[0]["start"]["timeZone"], "Asia/Kolkata")
        calls = len(self.google.calls)
        CalendarEvent.objects.update(status="queued", next_attempt=timezone.now())
        self.drain()
        writes = lambda: [c[0] for c in self.google.calls[calls:] if c[0] in {"POST", "PUT", "DELETE"}]  # noqa: E731
        self.assertEqual(writes(), [])

        # Moving one class later in the week replaces its events only, and taking it down puts them back.
        today.return_value = datetime.date(2026, 11, 3)
        monday = {k for k, e in self.google.events.items() if e["start"]["dateTime"] < "2026-11-02T18"}
        copy = documents.copy(self.owner, document)
        geo = next(r for r in documents.rows(copy) if r["subject"] == "GEO" and r["day"] == 1)
        documents.edit_row(self.owner, copy, geo["key"], {"rooms": ["607"]})
        copy.refresh_from_db()
        documents.publish(self.owner, copy, self.settle(copy)["fingerprint"])
        self.drain()
        self.assertEqual(sorted(set(writes())), ["DELETE", "POST"])
        self.assertEqual(writes().count("POST"), 2)  # one for each of Noether's lab groups
        rooms = lambda: {e["location"] for e in self.google.events.values() if e["summary"] == "GEO Lecture"}  # noqa: E731
        self.assertEqual(rooms(), {"Room 607"})
        self.assertLessEqual(monday, set(self.google.events))  # past days stay as they were
        documents.withdraw(self.owner, copy, "Wrong room")
        self.drain()
        self.assertEqual(rooms(), {"Room 602"})
        self.assertEqual(len(self.google.events), expected_events)

    def test_readers_of_a_class_calendar_follow_the_lab_group(self):
        prime = self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        gone = self.student("E25B070102", "Gone Student", "Gauss", "Prime")
        self.student("E25B070103", "Ring Student", "Noether", "Ring")
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])

        def run():
            CalendarEvent.objects.update(next_attempt=timezone.now())
            call_command("process_calendar_jobs", limit=500, verbosity=0, stdout=io.StringIO())

        run()
        old, new = (CalendarShare.objects.get(lab_group__name=n).calendar_id for n in ("Prime", "Ring"))
        self.assertLessEqual({(old, prime.email), (old, gone.email)}, self.google.acl)
        calls = len(self.google.calls)
        run()
        self.assertEqual(len(self.google.calls), calls)  # nobody moved, so Google is not asked

        now = timezone.now()
        batch, groups = self.batches["Noether"]
        Membership.objects.filter(student__user=prime).update(ends=now)
        Membership.objects.create(student=prime.student, batch=batch, lab_group=groups["Ring"], starts=now)
        academic.set_student_active(
            self.owner, {"student": gone.student, "active": False, "reason": "Synthetic"}
        )
        run()
        self.assertFalse({(old, prime.email), (old, gone.email)} & self.google.acl)
        self.assertIn((new, prime.email), self.google.acl)

        # A calendar that failed before still closes for whoever leaves, but is not tried forever.
        CalendarShare.objects.filter(calendar_id=new).update(status="failed", attempts=1)
        Membership.objects.filter(student__user=prime).update(ends=timezone.now())
        run()
        self.assertNotIn((new, prime.email), self.google.acl)
        spent = {"status": "failed", "attempts": google_calendar.MAX_ATTEMPTS}
        CalendarShare.objects.filter(calendar_id=new).update(shared_with=["x@example.edu"], **spent)
        self.assertEqual(google_calendar.queue_members(), 0)

    def test_a_refused_address_does_not_keep_the_calendar_from_the_others(self):
        import httpx

        names = ("Ada", "Bela", "Cora", "Dora")
        ada, bela, cora, dora = (
            self.student(f"E25B07010{n}", f"{name} Student", "Gauss", "Prime")
            for n, name in enumerate(names, 1)
        )
        for user, name in zip((ada, bela, cora, dora), names):
            user.email = f"{name.lower()}@example.edu"
            user.save()
        no = httpx.Response(400, json={"error": {"errors": [{"reason": "invalidSharingRequest"}]}})
        # Bela cannot be given access. Cora can, but the calendar cannot be put in her list.
        refused = {("acl", bela.email), ("calendarList", cora.email)}

        def google(request):
            who = request.headers.get("Authorization", "").removeprefix("Bearer as:")
            part = request.url.path.rsplit("/", 1)[-1]
            named = json.loads(request.content)["scope"]["value"] if part == "acl" else who
            return no if request.method == "POST" and (part, named) in refused else self.google(request)

        google_calendar.transport = httpx.MockTransport(google)
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        self.drain()
        share = CalendarShare.objects.get(lab_group__name="Prime")
        self.assertEqual(share.shared_with, [ada.email, dora.email])
        self.assertEqual(share.status, "failed")
        self.assertIn("refused the address of 2 students", share.error)
        self.assertNotIn("@", share.error)
        # Cora is not left with access that nobody would take away later.
        self.assertNotIn((share.calendar_id, cora.email), self.google.acl)
        self.assertEqual(google_calendar.queue_members(), 0)
        # A day later it is tried again by itself.
        refused.clear()
        CalendarShare.objects.update(next_attempt=timezone.now() - datetime.timedelta(days=2))
        self.assertEqual(google_calendar.queue_members(), 1)
        self.drain()
        share.refresh_from_db()
        self.assertEqual((share.status, len(share.shared_with)), ("synced", 4))

    def published_timetable(self):
        self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        return document

    def test_an_event_removed_while_it_is_being_made_does_not_stay_at_google(self):
        self.published_timetable()
        while google_calendar._claim(CalendarShare):
            CalendarShare.objects.filter(status="running").update(status="synced", calendar_id="cal")
        real, event = google_calendar.sync_event, CalendarEvent.objects.order_by("pk").first()
        CalendarEvent.objects.exclude(pk=event.pk).delete()

        def removed_meanwhile(row):
            real(row)
            google_calendar._remove(CalendarEvent.objects.filter(pk=row.pk))

        with patch.object(google_calendar, "sync_event", removed_meanwhile):
            google_calendar.process_one()
        event.refresh_from_db()
        self.assertEqual(len(self.google.events), 1)
        self.assertEqual((event.status, event.deleted), ("queued", True))
        self.assertTrue(event.google_id)  # what Google answered is still known
        self.drain()
        event.refresh_from_db()
        self.assertEqual((event.status, len(self.google.events)), ("synced", 0))

    def test_new_and_renamed_lab_groups_get_their_calendar_and_name(self):
        self.published_timetable()
        self.drain()
        batch, groups = self.batches["Gauss"]
        prime = groups["Prime"]

        def save(labs, removed=()):
            data = {"batch": batch, "labs": labs, "removed": list(removed), "split": "none"}
            reviewed = batches.check_labs(self.owner, data)["reviewed"]
            batches.save_labs(self.owner, {**data, "reviewed": reviewed})
            self.drain()

        kept = [{"id": lab.pk, "name": lab.name} for lab in batch.lab_groups.open()]
        for lab in kept:
            lab["name"] = "Primes" if lab["id"] == prime.pk else lab["name"]
        save([*kept, {"id": None, "name": "Fresh"}])
        fresh = CalendarShare.objects.get(lab_group__name="Fresh")
        summaries = {key: value["summary"] for key, value in self.google.calendars.items()}
        self.assertEqual(summaries[fresh.calendar_id], "Classes · Gauss · Fresh")
        self.assertEqual(
            summaries[CalendarShare.objects.get(lab_group=prime).calendar_id], "Classes · Gauss · Primes"
        )
        self.assertTrue([key for key in self.google.events if key[0] == fresh.calendar_id])

        batches.update(self.owner, {"batch": batch, "name": "Euler", "capacity": None})
        self.drain()
        self.assertEqual(self.google.calendars[fresh.calendar_id]["summary"], "Classes · Euler · Fresh")

        # A lab that was in use only through its batch keeps its record until its events are gone.
        save(
            [{"id": lab["id"], "name": lab["name"]} for lab in kept],
            [{"id": fresh.lab_group_id, "to": None}],
        )
        self.assertFalse([key for key in self.google.events if key[0] == fresh.calendar_id])
        self.assertFalse(CalendarEvent.objects.exclude(status="synced").exists())

    def test_lab_groups_that_take_over_a_name_get_their_own_calendar(self):
        self.published_timetable()
        self.drain()
        batch, groups = self.batches["Gauss"]
        prime, square = groups["Prime"], groups["Square"]

        def save(labs, removed=()):
            data = {"batch": batch, "labs": labs, "removed": list(removed), "split": "none"}
            reviewed = batches.check_labs(self.owner, data)["reviewed"]
            batches.save_labs(self.owner, {**data, "reviewed": reviewed})
            google_calendar.queue_members()
            self.drain()
            return Audit.objects.filter(action="academic.batch.labs").latest("pk").details["renamed"]

        def calendar(lab):
            key = CalendarShare.objects.get(lab_group=lab).calendar_id
            readers = [email for shared, email in self.google.acl if shared == key]
            events = sum(shared == key for shared, _ in self.google.events)
            return self.google.calendars[key]["summary"], bool(events), len(readers)

        # Two labs swap their names. The student stays in the same lab.
        renamed = save([{"id": prime.pk, "name": "Square"}, {"id": square.pk, "name": "Prime"}])
        self.assertEqual(renamed, {"Prime": "Square", "Square": "Prime"})
        self.assertEqual(calendar(prime), ("Classes · Gauss · Square", True, 1))
        self.assertEqual(calendar(square), ("Classes · Gauss · Prime", True, 0))
        # A new lab takes the name and the student of one that goes.
        labs = [{"id": square.pk, "name": "Prime"}, {"id": None, "name": "Square"}]
        self.assertEqual(save(labs, [{"id": prime.pk, "to": "Square"}]), {})
        fresh = batch.lab_groups.open().get(name="Square")
        self.assertEqual(calendar(fresh), ("Classes · Gauss · Square", True, 1))
        self.assertEqual(calendar(prime)[1:], (False, 0))
        # Saving the same again is no change.
        count = Audit.objects.count()
        save([{"id": lab.pk, "name": lab.name} for lab in batch.lab_groups.open()])
        self.assertEqual(Audit.objects.count(), count)

    def test_an_unexpected_problem_does_not_stop_the_other_jobs(self):
        self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        real, first = google_calendar.sync_share, CalendarShare.objects.order_by("pk").first()

        def broken(share):
            if share.pk == first.pk:
                raise KeyError("private@example.edu")
            real(share)

        with (
            patch.object(google_calendar, "sync_share", broken),
            self.assertLogs("portal.google_calendar", "ERROR") as log,
        ):
            self.drain()
        self.assertNotIn("private", str(log.output))
        first.refresh_from_db()
        self.assertEqual((first.status, first.attempts), ("queued", 1))
        self.assertFalse(CalendarShare.objects.exclude(pk=first.pk).exclude(status="synced").exists())

    def test_a_job_that_was_interrupted_is_done_again(self):
        self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        with patch.object(google_calendar, "sync_share", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                google_calendar.process_one()
        share = CalendarShare.objects.get(status="running")
        self.drain()
        share.refresh_from_db()
        self.assertEqual(share.status, "running")  # somebody may still be working on it
        CalendarShare.objects.filter(pk=share.pk).update(next_attempt=timezone.now())
        CalendarEvent.objects.update(next_attempt=timezone.now())
        self.drain()
        share.refresh_from_db()
        self.assertEqual((share.status, share.attempts), ("synced", 2))
        self.assertFalse(CalendarEvent.objects.exclude(status="synced").exists())
        # One that stops its worker every time ends as failed, where staff see it and can retry.
        CalendarShare.objects.filter(pk=share.pk).update(
            status="running", attempts=google_calendar.MAX_ATTEMPTS, next_attempt=timezone.now()
        )
        self.drain()
        self.assertEqual(google_calendar.status()["failures"], ["This job was interrupted too often."])
        self.assertEqual(google_calendar.retry_failed(), 1)

    def test_exam_events_follow_new_versions_and_failures_are_reported(self):
        document, expected, users = self.seating_ready()
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        self.drain()
        mine = [e for (cal, _), e in self.google.events.items() if cal == users[0].email]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["location"], "Room 901")
        self.assertIn(expected[0]["position"], mine[0]["description"])
        moved, _ = seating_sheet()
        a = next(b for b in moved.blocks if expected[0]["roll"] in b.text)
        c = next(b for b in moved.blocks if expected[1]["roll"] in b.text)
        a.text, c.text = c.text, a.text
        document.refresh_from_db()
        newer = self.upload("seating", [("plan.pdf", moved.pdf())], replaces=document)
        documents.set_context(
            self.owner,
            newer,
            {"date": "2027-01-20", "starts": "09:30", "ends": "12:30"},
        )
        newer.refresh_from_db()
        documents.publish(self.owner, newer, self.settle(newer)["fingerprint"])
        self.google.fail = [503, 403]
        self.drain()
        self.drain()
        failed = CalendarEvent.objects.filter(status="failed")
        self.assertEqual(failed.count(), 1)
        self.assertEqual(google_calendar.status()["failures"], ["Google answered 403 (backendError)."])
        self.assertEqual(google_calendar.retry_failed(), 1)
        CalendarEvent.objects.update(next_attempt=timezone.now())
        self.drain()
        self.assertFalse(CalendarEvent.objects.exclude(status="synced").exists())
        mine = [e for (cal, _), e in self.google.events.items() if cal == users[0].email]
        self.assertEqual(len(mine), 1)  # the old version's event was deleted, the new one made
        self.assertIn(expected[1]["position"], mine[0]["description"])
        client = Client()
        client.force_login(self.owner)
        self.assertTrue(client.get("/api/calendar/status").json()["configured"])
        publisher = Client()
        publisher.force_login(self.publisher)
        self.assertEqual(publisher.get("/api/calendar/status").status_code, 403)

    def work(self):
        for model in (CalendarEvent, CalendarShare):
            model.objects.update(next_attempt=timezone.now())
        call_command("process_calendar_jobs", limit=500, verbosity=0, stdout=io.StringIO())

    def exams_of(self, email):
        return [e for (calendar, _), e in self.google.events.items() if calendar == email]

    def test_exams_follow_a_student_to_a_new_address(self):
        document, _, users = self.seating_ready()
        self.release(document)
        self.work()
        user, old = users[0], users[0].email
        PortalState.objects.update(student_domains=["example.edu"])
        details = {"user_id": user.pk, "email": "right.person@example.edu", "reason": "Wrong address"}
        grant = student_signin.issue(self.owner, details)
        StudentRecovery.objects.filter(pk=grant.pk).update(redeemed_at=timezone.now())
        who = {"sub": "991", "email": details["email"], "hd": "example.edu", "email_verified": True}
        student_signin.bind(who, grant.pk)
        self.work()
        self.assertEqual((len(self.exams_of(old)), len(self.exams_of(details["email"]))), (0, 1))
        documents.withdraw(self.owner, document, "The exam is cancelled")
        self.work()
        self.assertFalse(self.google.events)

    def test_an_address_that_changes_while_its_exam_is_written_leaves_nothing_behind(self):
        document, _, users = self.seating_ready()
        self.release(document)
        CalendarEvent.objects.exclude(owner=users[0]).delete()
        user, old = users[0], users[0].email
        fake, changed = self.google, []

        def google(request):
            answer = fake(request)
            if request.url.path.endswith("/events") and request.method == "POST" and not changed:
                changed.append(1)
                User.objects.filter(pk=user.pk).update(email="new@example.edu")
                user.refresh_from_db()
                google_calendar.address_changed(user, old)
            return answer

        google_calendar.transport = httpx.MockTransport(google)
        self.work()
        self.work()
        self.assertTrue(changed)
        self.assertEqual((len(self.exams_of(old)), len(self.exams_of("new@example.edu"))), (0, 1))

    def test_an_account_that_is_off_gets_its_exams_when_it_is_back(self):
        document, _, users = self.seating_ready()
        self.release(document)
        change = {"student": users[0].student, "reason": "Left the college"}
        academic.set_student_active(self.owner, {**change, "active": False})
        self.work()
        self.assertFalse(self.exams_of(users[0].email))
        self.assertEqual(CalendarEvent.objects.filter(status="skipped").count(), 1)
        academic.set_student_active(self.owner, {**change, "active": True})
        self.work()
        self.assertEqual(len(self.exams_of(users[0].email)), 1)

    def test_an_account_turned_off_after_a_first_try_gets_only_what_google_has(self):
        document, _, users = self.seating_ready()
        self.release(document)
        for user, answer_lost in zip(users, (False, True)):
            # The first request looks for the event, and the second one makes it.
            self.google.fail, self.google.lose_next_create = [] if answer_lost else [503], answer_lost
            soon = timezone.now() - datetime.timedelta(hours=1)
            CalendarEvent.objects.filter(owner=user).update(next_attempt=soon)
            self.assertEqual(self.drain(1), 1)
            self.assertEqual(CalendarEvent.objects.get(owner=user).status, "queued")
            self.assertEqual(len(self.exams_of(user.email)), int(answer_lost))
        for active, expected in ((False, ["skipped", "synced"]), (True, ["synced", "synced"])):
            for user in users[:2]:
                change = {"student": user.student, "active": active, "reason": "Left the college"}
                academic.set_student_active(self.owner, change)
            self.work()
            found = [CalendarEvent.objects.get(owner=user).status for user in users[:2]]
            self.assertEqual(found, expected)
            written = [len(self.exams_of(user.email)) for user in users[:2]]
            self.assertEqual(written, [status == "synced" for status in expected])

    def test_a_plan_taken_down_while_sync_is_off_leaves_no_events(self):
        document, _, _ = self.seating_ready()
        self.release(document)
        self.work()
        self.assertEqual(len(self.google.events), 3)
        with override_settings(GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE=""):
            documents.withdraw(self.owner, document, "The exam is cancelled")
        self.work()
        self.assertFalse(self.google.events)

    def test_lost_answers_leave_no_second_calendar_and_no_reader(self):
        prime = self.student("E25B070101", "Prime Student", "Gauss", "Prime")
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        self.release(document)
        fake, lost = self.google, []

        def google(request):
            answer = fake(request)
            if request.method == "POST" and request.url.path.endswith("/calendars") and not lost:
                lost.append(1)
                raise httpx.ReadTimeout("lost")
            if request.method == "POST" and request.url.path.endswith("/calendarList"):
                return httpx.Response(503, json={})
            return answer

        google_calendar.transport = httpx.MockTransport(google)
        self.work()
        self.work()
        names = [c["summary"] for c in fake.calendars.values()]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(lost)
        # Google let this student in, but the portal never heard that it was done.
        self.assertIn(prime.email, {email for _, email in fake.acl})
        Membership.objects.filter(student__user=prime).update(ends=timezone.now())
        google_calendar.transport = httpx.MockTransport(fake)
        self.work()
        self.assertNotIn(prime.email, {email for _, email in fake.acl})

    def test_batches_without_lab_groups_are_named(self):
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        self.release(document)
        self.assertNotIn("Year 2 · Batch Gauss", google_calendar.status()["without_groups"])
        LabGroup.objects.filter(batch=self.batches["Gauss"][0]).update(archived_at=timezone.now())
        self.assertIn("Year 2 · Batch Gauss", google_calendar.status()["without_groups"])
        batches.remove(self.owner, self.batches["Gauss"][0], "Not needed")
        self.assertNotIn("Year 2 · Batch Gauss", google_calendar.status()["without_groups"])

    def test_calendar_sync_reports_itself_off_without_configuration(self):
        with override_settings(GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE=""):
            super().test_calendar_sync_reports_itself_off_without_configuration()

    def test_a_holiday_takes_its_events_away_and_removing_it_puts_them_back(self):
        document = self.timetable_ready()
        self.enterContext(patch("portal.documents.today", return_value=datetime.date(2026, 11, 2)))
        documents.publish(self.owner, document, self.settle(document)["fingerprint"])
        self.drain()
        before = sorted(e["start"]["dateTime"] for e in self.google.events.values())
        tuesday = [start for start in before if start.startswith("2026-11-03")]
        self.assertTrue(tuesday)
        day = datetime.date(2026, 11, 3)
        values = {"name": "Holiday", "starts": day, "ends": day, "tell": False}
        holiday = academic.save_holiday(self.owner, values)
        self.drain()
        after = sorted(e["start"]["dateTime"] for e in self.google.events.values())
        self.assertEqual(after, [start for start in before if start not in tuesday])
        academic.remove_holiday(self.owner, {"holiday": holiday})
        self.drain()
        self.assertEqual(sorted(e["start"]["dateTime"] for e in self.google.events.values()), before)
