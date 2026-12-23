"""Invented sheets that the staff guide uploads for its pictures. Run by scripts/staff-guide."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PICTURES = ROOT / "docs" / "staff-guide" / "pictures"
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import pypdfium2  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from PIL import ImageOps  # noqa: E402

from document_samples import BLUE, GREEN, GREY, ORANGE, PINK, TEAL, YELLOW, Sheet  # noqa: E402

SLOTS = [f"{hour:02d}:00-{hour + 1:02d}:00" for hour in range(9, 15)]


def timetable():
    """Two batches with two lab groups each. One lab group has a name that the portal does not know, and
    one class has no room, so that both questions are in the pictures."""
    sheet = Sheet([36, 74, 64] + [92] * len(SLOTS), [16] + [30] * 12, title="Timetable 4-8 January 2027")
    for column, label in enumerate(["Day", "Batch", "Sub Batch", *SLOTS]):
        sheet.add(0, column, label)
    for index, day in enumerate(["Mon", "Tue", "Wed"]):
        top = 1 + index * 4
        sheet.add(top, 0, day, rows=4)
        sheet.add(top, 1, "Curie 2026", rows=2)
        sheet.add(top + 2, 1, "Raman 2026", rows=2)
        for row, group in enumerate(["Curie 1", "Curie 2", "Raman 1", "R2"]):
            sheet.add(top + row, 2, group)

    def add(row, slot, text, rows=1, cols=1, fill=YELLOW):
        sheet.add(row, 3 + slot, text, rows=rows, cols=cols, fill=fill)

    add(1, 0, "Calculus Lec\n(Room no 101)", rows=2)
    add(3, 0, "Physics Lec\n(Room no 102)", rows=2, fill=TEAL)
    add(1, 2, "Programming Lab\n(Room no 204)", cols=2, fill=GREEN)
    add(4, 2, "Physics Lab\n(Room no 210)", cols=2, fill=PINK)
    add(5, 1, "Physics Lec\n(Room no 102)", rows=2, fill=TEAL)
    add(7, 1, "Calculus Lec\n(Room no 101)", rows=2)
    add(6, 3, "Programming Lab\n(Room no 204)", cols=2, fill=GREEN)
    add(9, 0, "Programming Lec\n(Room no 101)", rows=4, fill=GREEN)
    add(11, 2, "Calculus Tut")
    return sheet


def seating():
    """One room for the twelve demo students of Curie 2026, two roll numbers that no student has, and a
    note beside the heading that is not a seat."""
    names = [
        *("Diya Iyer", "Kabir Sethi", "Meera Nair", "Rohan Kulkarni", "Anaya Bose", "Vihaan Pillai"),
        *("Ishita Joshi", "Arjun Rao", "Tara Dutta", "Dev Menon", "Nisha Chawla", "Karan Saxena"),
    ]
    people = [(f"X26D9900{number:02d}", name) for number, name in enumerate(names, 1)]
    people += [("X26D990098", "Ravi Gill"), ("X26D990099", "Leela Paul")]
    sheet = Sheet([60] + [96] * 6, [28, 16] + [30] * 3, title="Seating plan")
    sheet.add(0, 0, "Room 401\nFRONT / BOARD", cols=6, fill=YELLOW)
    sheet.add(0, 6, "402")
    sheet.add(1, 0, "")
    for column in range(1, 6):
        sheet.add(1, column, "1 (Doorside)" if column == 1 else str(column), fill=GREY)
    for seat in range(3):
        sheet.add(2 + seat, 0, f"Seat {seat + 1}", fill=GREY)
        for column in range(5):
            index = seat * 5 + column
            text = "{1}\n{0}".format(*people[index]) if index < len(people) else "—"
            sheet.add(2 + seat, column + 1, text, fill=BLUE if column % 2 else ORANGE)
    return sheet


def students():
    """Six new students for one new batch with two lab groups."""
    book = Workbook()
    sheet = book.active
    sheet.append(["Name", "Email", "Roll No.", "Batch", "Lab group"])
    names = ["Asha Rao", "Kabir Sen", "Nisha Iyer", "Arjun Das", "Tara Menon", "Dev Shah"]
    for index, name in enumerate(names):
        email = f"{name.lower().replace(' ', '.')}@example.invalid"
        sheet.append([name, email, f"X26D9901{index + 1:02d}", "Darwin 2026", f"Darwin {index % 2 + 1}"])
    return book


def picture(pdf, name):
    page = pypdfium2.PdfDocument(pdf)[0].render(scale=3).to_pil()
    edge = ImageOps.invert(page.convert("L")).getbbox()
    page.crop([edge[0] - 6, edge[1] - 6, edge[2] + 6, edge[3] + 6]).save(PICTURES / f"{name}.png")


def write(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for sheet, name, example in [
        (timetable(), "Year 1 timetable", "timetables-example"),
        (seating(), "Seating plan", "seating-example"),
    ]:
        pdf = sheet.pdf()
        (folder / f"{name}.pdf").write_bytes(pdf)
        picture(pdf, example)
    students().save(folder / "New students.xlsx")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
