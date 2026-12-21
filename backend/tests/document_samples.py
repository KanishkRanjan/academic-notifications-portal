"""Synthetic seating plans and timetables, rendered like a Google Sheets export to PDF and to XLSX.

Every name and roll number here is invented. One spec renders to both formats so tests can check
that the two readers agree, and the spec reproduces what real exports do: per-cell background
rectangles under stroked borders, blocks painted row by row with no inner border, text overflowing
into a neighbouring cell, roll numbers wrapped across lines and rooms continuing on the next page.
"""

import io
from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.styles import Border, Font, PatternFill, Side
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

BLUE, ORANGE, GREY, YELLOW = "ddebf7", "fce4d6", "e7e6e6", "fff2cc"
BLUE_INK, BROWN_INK = "1f4e79", "974706"


@dataclass
class Block:
    row: int
    col: int
    text: str = ""
    rows: int = 1
    cols: int = 1
    fill: str | None = None
    ink: str = "000000"
    painted: bool = False  # filled unit by unit with no inner borders, text in the last unit
    border: bool = True


@dataclass
class Sheet:
    widths: list
    heights: list
    blocks: list = field(default_factory=list)
    page_breaks: list = field(default_factory=list)  # row indices that start a new PDF page
    title: str = ""

    def add(self, row, col, text="", **kw):
        self.blocks.append(Block(row, col, text, **kw))

    def covered(self):
        return {
            (r, c)
            for b in self.blocks
            for r in range(b.row, b.row + b.rows)
            for c in range(b.col, b.col + b.cols)
        }

    def grid_cells(self, first=0, last=None):
        """Empty bordered cells everywhere no block sits, as an export with all borders draws them."""
        taken = self.covered()
        last = len(self.heights) if last is None else last
        return [
            Block(r, c, fill="ffffff")
            for r in range(first, last)
            for c in range(len(self.widths))
            if (r, c) not in taken
        ]

    # PDF ----------------------------------------------------------------------------------------

    def pdf(self, page=(792, 1224), margin=40):
        out = io.BytesIO()
        pdf = canvas.Canvas(out, pagesize=page)
        if self.title:
            pdf.setTitle(self.title)
        starts = [0, *self.page_breaks, len(self.heights)]
        for first, last in zip(starts, starts[1:]):
            tops, y = {}, margin
            for r in range(first, last):
                tops[r] = y
                y += self.heights[r]
            tops[last] = y
            lefts, x = {}, margin
            for c, w in enumerate(self.widths):
                lefts[c] = x
                x += w
            lefts[len(self.widths)] = x
            here = [b for b in self.blocks if first <= b.row < last]
            here = self.grid_cells(first, last) + here
            flip = lambda v: page[1] - v  # noqa: E731
            for b in here:  # backgrounds first, like the export
                if not b.fill:
                    continue
                pdf.setFillColor(HexColor("#" + b.fill))
                units = [(r, b.col) for r in range(b.row, b.row + b.rows)] if b.painted else [(b.row, b.col)]
                for r, c in units:  # a painted block is filled row by row
                    rs, cs = (1, b.cols) if b.painted else (b.rows, b.cols)
                    x0, x1 = lefts[c], lefts[c + cs]
                    t0, t1 = tops[r], tops[min(r + rs, last)]
                    pdf.rect(x0, flip(t1), x1 - x0, t1 - t0, stroke=0, fill=1)
            for b in here:
                if not b.text:
                    continue
                pdf.setFillColor(HexColor("#" + b.ink))
                pdf.setFont("Helvetica-Bold", 7)
                lines = b.text.split("\n")
                if b.painted:  # text sits in the last unit row, as when only one cell holds it
                    r = b.row + b.rows - 1
                    t0, t1 = tops[r], tops[r + 1]
                else:
                    t0, t1 = tops[b.row], tops[min(b.row + b.rows, last)]
                cx = (lefts[b.col] + lefts[b.col + b.cols]) / 2
                cy = (t0 + t1) / 2 - (len(lines) - 1) * 4.5
                for i, line in enumerate(lines):
                    pdf.drawCentredString(cx, flip(cy + i * 9 + 2.5), line)
            pdf.setStrokeColor(HexColor("#000000"))
            pdf.setLineWidth(0.5)
            for b in here:
                if not b.border:
                    continue
                x0, x1 = lefts[b.col], lefts[b.col + b.cols]
                t0, t1 = tops[b.row], tops[min(b.row + b.rows, last)]
                pdf.line(x0, flip(t0), x1, flip(t0))
                pdf.line(x0, flip(t1), x1, flip(t1))
                pdf.line(x0, flip(t0), x0, flip(t1))
                pdf.line(x1, flip(t0), x1, flip(t1))
            pdf.showPage()
        pdf.save()
        return out.getvalue()

    # XLSX ---------------------------------------------------------------------------------------

    def xlsx(self):
        book = Workbook()
        sheet = book.active
        sheet.title = "Sheet1"
        if self.title:
            book.properties.title = self.title
        thin = Side(style="thin", color="000000")
        for b in self.grid_cells() + self.blocks:
            r0, c0 = b.row + 1, b.col + 1
            r1, c1 = r0 + b.rows - 1, c0 + b.cols - 1
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    cell = sheet.cell(r, c)
                    if b.fill and b.fill != "ffffff":
                        cell.fill = PatternFill("solid", fgColor="FF" + b.fill.upper())
                    if b.border:
                        cell.border = Border(
                            left=thin if c == c0 else None,
                            right=thin if c == c1 else None,
                            top=thin if r == r0 else None,
                            bottom=thin if r == r1 else None,
                        )
            if not b.text and not b.fill:
                continue
            target = sheet.cell(r1 if b.painted else r0, c0)
            target.value = b.text or None
            target.font = Font(bold=True, color="FF" + b.ink.upper())
            if b.painted:
                for r in range(r0, r1 + 1):  # painted units stay separate cells, one row each
                    if c1 > c0:
                        sheet.merge_cells(start_row=r, start_column=c0, end_row=r, end_column=c1)
            elif b.rows > 1 or b.cols > 1:
                sheet.merge_cells(start_row=r0, start_column=c0, end_row=r1, end_column=c1)
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()


# Seating plan ---------------------------------------------------------------------------------

FIRST = ["Asha", "Ravi", "Meera", "Kabir", "Nisha", "Arjun", "Tara", "Vikram", "Isha", "Dev", "Leela", "Omar"]
LAST = ["Rao", "Sen", "Iyer", "Khan", "Das", "Menon", "Shah", "Nair", "Bose", "Gill", "Paul", "Kapoor"]


def person(n):
    return f"{FIRST[n % len(FIRST)]} {LAST[(n * 7) % len(LAST)]}"


def roll(n, series):
    return f"E25B07{9000 + n:04d}" if series == "E25" else f"E26B07F{9000 + n:04d}"


def seating_sheet():
    """Three rooms in the three layouts; Room 902 continues onto page two."""
    widths = [60] + [68] * 9
    heights = []
    sheet = Sheet(widths, heights, title="Synthetic seating arrangement")
    # groups are "Batch/Sub-batch" with the word "Batch" dropped, or the whole-row label
    expected = []
    n = 0

    def row(height=28):
        heights.append(height)
        return len(heights) - 1

    # Room 901: Bench rows, three column groups with Left/Middle/Right.
    r = row(28)
    sheet.add(r, 0, "◄ Room 901 ►\n◄ FRONT / BOARD ►", cols=10, fill=YELLOW)
    r = row(14)
    sheet.add(r, 0, "Bench", fill=GREY)
    sheet.add(r, 1, "ROW 1 (Doorside)", cols=2, fill="595959", ink="ffffff")
    sheet.add(r, 4, "ROW 2 (Middle)", cols=3, fill="595959", ink="ffffff")
    sheet.add(r, 8, "ROW 3", cols=2, fill="595959", ink="ffffff")
    r = row(14)
    for col, label in [
        (1, "Left"),
        (2, "Right"),
        (4, "Left"),
        (5, "Middle"),
        (6, "Right"),
        (8, "Left"),
        (9, "Right"),
    ]:
        sheet.add(r, col, label, fill=GREY)
    columns = {
        1: "Row 1 (Doorside) · Left",
        2: "Row 1 (Doorside) · Right",
        4: "Row 2 (Middle) · Left",
        5: "Row 2 (Middle) · Middle",
        6: "Row 2 (Middle) · Right",
        8: "Row 3 · Left",
        9: "Row 3 · Right",
    }
    for bench in range(1, 5):
        r = row()
        sheet.add(r, 0, str(bench))
        for col, label in columns.items():
            if bench == 4 and col == 9:
                sheet.add(r, col, "—")
                continue
            series = "E25" if col in (1, 4, 6, 8) else "E26"
            n += 1
            name, number = person(n), roll(n, series)
            if n == 3:
                text = f"{name} E\n{number[1:]}"  # roll number wrapped after its first letter
            elif series == "E26":
                text = f"{number}\n{name}"  # roll number first
            else:
                text = f"{name}\n{number}"
            sheet.add(
                r,
                col,
                text,
                fill=BLUE if series == "E25" else ORANGE,
                ink=BLUE_INK if series == "E25" else BROWN_INK,
            )
            expected.append(
                {"roll": number, "name": name, "room": "901", "position": f"{label} · Bench {bench}"}
            )

    # Room 902: numbered columns and Seat rows; continues on the next page.
    r = row(28)
    sheet.add(r, 1, "◄ Room 902 ►\n◄ FRONT / BOARD ►", cols=7, fill=YELLOW)
    sheet.add(r, 8, "903")  # a stray note beside the heading
    r = row(14)
    sheet.add(r, 1, "")
    for i, col in enumerate(range(2, 8), 1):
        sheet.add(r, col, "1 (Doorside)" if i == 1 else str(i), fill=GREY)
    for seat_no in range(1, 5):
        if seat_no == 3:
            sheet.page_breaks.append(len(heights))
        r = row()
        sheet.add(r, 1, f"Seat {seat_no}", fill=GREY)
        for i, col in enumerate(range(2, 8), 1):
            if seat_no == 1 and i == 1:
                sheet.add(r, col, "—")
                continue
            series = "E25" if i % 2 else "E26"
            n += 1
            name, number = person(n), roll(n, series)
            sheet.add(r, col, f"{name}\n{number}", fill=BLUE if series == "E25" else ORANGE)
            label = "Column 1 (Doorside)" if i == 1 else f"Column {i}"
            expected.append(
                {"roll": number, "name": name, "room": "902", "position": f"{label} · Seat {seat_no}"}
            )

    # Room 904: L1-L3 and R1-R3 with an aisle.
    r = row(28)
    sheet.add(r, 1, "◄ Room 904 ►\n◄ FRONT / BOARD ►", cols=7, fill=YELLOW)
    r = row(14)
    for col, label in [(2, "L1"), (3, "L2"), (4, "L3"), (6, "R1"), (7, "R2"), (8, "R3")]:
        sheet.add(r, col, label, fill=GREY)
    for seat_no in range(1, 4):
        r = row()
        sheet.add(r, 1, f"Seat {seat_no}", fill=GREY)
        for col, label in [(2, "L1"), (3, "L2"), (4, "L3"), (6, "R1"), (7, "R2"), (8, "R3")]:
            series = "E26" if col in (2, 4, 7) else "E25"
            n += 1
            name, number = person(n), roll(n, series)
            sheet.add(
                r,
                col,
                f"{number}\n{name}" if series == "E26" else f"{name}\n{number}",
                fill=BLUE if series == "E25" else ORANGE,
            )
            expected.append(
                {"roll": number, "name": name, "room": "904", "position": f"{label} · Seat {seat_no}"}
            )
    return sheet, expected


# Timetable ------------------------------------------------------------------------------------

SLOTS = [
    "08:30-09:00",
    "09:00-09:30",
    "09:30-10:00",
    "10:00-10:30",
    "10:30-11:00",
    "11:00-11:30",
    "11:30-12:00",
    "12:00-12:30",
    "12:30-13:00",
    "13:00-13:30",
    "13:30-014:00",
]
GREEN, PINK, TEAL, RED = "6aa84f", "ec75cf", "a2c4c9", "e06666"


def timetable_sheet():
    """Two days, two batches of two sub-batches each, with every quirk of the real export."""
    widths = [36, 60, 60] + [52] * len(SLOTS)
    heights = [14] + [24] * 8 + [24]
    sheet = Sheet(widths, heights, title="Synthetic Sem 3 Timetable - 2-6 November 2026")
    sheet.add(0, 0, "Day")
    sheet.add(0, 1, "Batch")
    sheet.add(0, 2, "Sub Batch")
    for i, label in enumerate(SLOTS):
        sheet.add(0, 3 + i, label)
    for d, day in enumerate(["Mon", "Tue"]):
        base = 1 + d * 4
        sheet.add(base, 0, day, rows=4)
        sheet.add(base, 1, "Gauss Batch", rows=2)
        sheet.add(base + 2, 1, "Noether Batch", rows=2)
        for k, group in enumerate(["Prime", "Square", "Ring", "Field"]):
            sheet.add(base + k, 2, group)
    col = lambda slot: 3 + SLOTS.index(slot)  # noqa: E731
    # Monday
    sheet.add(1, col("09:00-09:30"), "ALG Lec\n(Room no 601)", rows=2, cols=2, fill=YELLOW)  # whole batch
    sheet.add(3, col("08:30-09:00"), "GEO Lab\n(Ring = 603)", cols=3, fill=GREEN)
    sheet.add(4, col("09:00-09:30"), "Maths 3 Tut\n(Field:- 604)", cols=2, fill="efefef")
    sheet.add(1, col("10:00-10:30"), "BREAK", rows=8)  # one break column across both days
    sheet.add(1, col("10:30-11:00"), "Stats Lab\n(Room no 605 & 606)", cols=3, fill=PINK)
    # painted across Square and Ring with no inner border, text in the Ring row
    sheet.add(
        2, col("12:00-12:30"), "Number Theory TUT\n(Room no 601)", rows=2, cols=4, fill=TEAL, painted=True
    )
    sheet.add(4, col("12:00-12:30"), "Lunch", cols=4)
    # Tuesday
    sheet.add(5, col("09:00-09:30"), "ALG Lec\n(Room no 601)", rows=4, cols=2, fill=YELLOW)
    sheet.add(5, col("12:00-12:30"), rows=4, cols=3)  # one outline; the colour change splits it
    sheet.add(5, col("12:00-12:30"), "Number Theory\n(Room no 601)", rows=2, cols=3, fill=RED, border=False)
    sheet.add(7, col("12:00-12:30"), "GEO Lec\n(Room no 602)", rows=2, cols=3, fill=PINK, border=False)
    sheet.add(9, 0, "Wed")
    sheet.add(9, 1, "All Batches · Sem 3")  # wider than its cell: overflows in the PDF
    sheet.add(9, col("09:00-09:30"), "Contest", cols=10, fill="ead1dc")
    expected = [
        ("Mon", "09:00", "10:00", "ALG", "Lecture", ["601"], ["Gauss/Prime", "Gauss/Square"]),
        ("Mon", "08:30", "10:00", "GEO", "Lab", ["603"], ["Noether/Ring"]),
        ("Mon", "09:00", "10:00", "Maths 3", "Tutorial", ["604"], ["Noether/Field"]),
        ("Mon", "10:30", "12:00", "Stats", "Lab", ["605", "606"], ["Gauss/Prime"]),
        ("Mon", "12:00", "14:00", "Number Theory", "Tutorial", ["601"], ["Gauss/Square", "Noether/Ring"]),
        (
            "Tue",
            "09:00",
            "10:00",
            "ALG",
            "Lecture",
            ["601"],
            ["Gauss/Prime", "Gauss/Square", "Noether/Ring", "Noether/Field"],
        ),
        ("Tue", "12:00", "13:30", "Number Theory", "Class", ["601"], ["Gauss/Prime", "Gauss/Square"]),
        ("Tue", "12:00", "13:30", "GEO", "Lecture", ["602"], ["Noether/Ring", "Noether/Field"]),
        ("Wed", "09:00", "14:00", "Contest", "Class", [], ["All Batches · Sem 3"]),
    ]
    return sheet, expected
