"""Weekly timetables: day and batch rows against time-slot columns, sessions as merged cells."""

import datetime
import re
import unicodedata
from collections import defaultdict

from ..dates import FIRST, LAST
from .issues import Issues

SLOT = re.compile(r"^\s*(\d{1,3})\s*[:.]\s*(\d{2})\s*[-–—to]+\s*(\d{1,3})\s*[:.]\s*(\d{2})\s*$", re.I)
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
BREAKS = re.compile(r"^(break|lunch|lunch break|tea break|recess)$", re.I)
KINDS = [
    (re.compile(r"\b(lec|lecture)\b\.?", re.I), "Lecture"),
    (re.compile(r"\b(lab|practical)\b\.?", re.I), "Lab"),
    (re.compile(r"\b(tut|tutorial)\b\.?", re.I), "Tutorial"),
]
# "601", "402B", "LH 101", "A-204" or "Lab 301". Any other text with a number has to be checked.
ROOM = re.compile(r"(?<!\w)(?:(?:[A-Z]{1,3}|Lab|Hall)[ -]?)?\d{3,4}[A-Z]?\b")
ROOM_WORDS = re.compile(r"\brooms?\b(?:\s*(?:nos?|number)(?![^\W\d_])\.?)?|\bnos?\b\.?|\band\b", re.I)
BUILDING = re.compile(r"^[A-Z]{1,3}-\d")
MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        1,
    )
}
RANGE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:([A-Za-z]{3,9})\s*(?:,?\s*\d{4}\s*)?)?[-–to]+\s*(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})"
    r",?\s+(\d{4})\b"
)


def week_from_text(*texts):
    """First date of a range such as '26-30 October 2026' in a title or file name."""
    for text in texts:
        for m in RANGE.finditer(text or ""):
            first, first_month, _, month, year = m.groups()
            number, last = (
                next((v for k, v in MONTHS.items() if k.startswith(name[:3].lower())), None)
                for name in (first_month or month, month)
            )
            if number and last and FIRST <= int(year) <= LAST:
                try:
                    # A week from December to January carries the year in which it ends.
                    return datetime.date(int(year) - (number > last), number, int(first))
                except ValueError:
                    continue
    return None


def minutes(h, m):
    return int(h) * 60 + int(m)


def clock(value):
    return f"{value // 60:02d}:{value % 60:02d}"


def normal(text):
    """Text to compare names by: letters of every script, digits, and the signs in “C++” and “C#”."""
    text = unicodedata.normalize("NFC", (text or "").casefold())
    signs = {n for m in re.finditer(r"(?<=[^\W_])[+#]+(?!\w)", text) for n in range(*m.span())}
    kept = (
        c
        if n in signs or unicodedata.category(c)[0] in "LMN"
        else ""
        if unicodedata.category(c) == "Cf"
        else " "
        for n, c in enumerate(text)
    )
    return " ".join("".join(kept).split())


def describe(text):
    """Split 'ADA Lab (Enigma = 403)' into subject, kind, rooms and the group named beside the room."""
    flat = re.sub(r"\s+", " ", text).strip()
    head, _, tail = flat.partition("(")
    tail = tail.rstrip(") ").strip()
    kind = "Class"
    for pattern, name in KINDS:
        if pattern.search(head):
            kind = name
            head = pattern.sub(" ", head)
            break
    subject = re.sub(r"\s+", " ", head).strip(" -:,")
    named, place = None, tail
    m = None if BUILDING.match(tail) else re.match(r"^([A-Za-z][A-Za-z ]*?)\s*(?:=|:-|:|-)\s*", tail)
    if m and not re.match(r"^room( no\.?)?$", m.group(1).strip(), re.I):
        named, place = m.group(1).strip(), tail[m.end() :]
    place = ROOM_WORDS.sub(",", place)
    rooms = list(dict.fromkeys(ROOM.findall(place)))
    if not subject:
        subject = flat
    return {
        "subject": subject,
        "kind": kind,
        "rooms": rooms,
        "named_group": named,
        "text": flat,
    }, bool(rooms and re.search(r"[^\W_]", ROOM.sub("", place)))


class Columns:
    """The headings of one page: its day and batch columns, and its time slots."""

    def __init__(self, header, issues):
        self.page, self.labels, self.slots = header[0].page, {}, []
        for cell in header:
            m = SLOT.match(cell.text)
            if not m:
                key = normal(cell.text)
                if "sub" in key:
                    self.labels["group"] = cell
                elif "batch" in key or "section" in key or "class" in key:
                    self.labels["batch"] = cell
                elif "day" in key:
                    self.labels["day"] = cell
                continue
            h1, m1, h2, m2 = m.groups()
            start, end = minutes(h1, m1), minutes(h2, m2)
            if len(h1) > 2 or len(h2) > 2:
                issues.warn(
                    "time_typo", f"Read the heading “{cell.text}” as {clock(start)}–{clock(end)}.", cell
                )
            if not (0 <= start < end <= 24 * 60) or int(m1) > 59 or int(m2) > 59:
                issues.block("bad_time", f"The heading “{cell.text}” is not a valid time range.", cell)
                self.usable = False
                continue
            self.slots.append({"x0": cell.x0, "x1": cell.x1, "start": start, "end": end, "label": cell.text})
        for previous, slot in zip(self.slots, self.slots[1:]):
            if slot["start"] < previous["end"]:
                issues.block(
                    "slot_order",
                    f"The heading “{slot['label']}” was read as {clock(slot['start'])}–{clock(slot['end'])}, "
                    f"but the one before it ends at {clock(previous['end'])}. Write afternoon times as 13:30, "
                    "then upload the sheet again.",
                    page=self.page,
                )
            elif slot["start"] != previous["end"]:
                issues.warn(
                    "slot_gap",
                    f"Time headings jump from {clock(previous['end'])} to {clock(slot['start'])}.",
                    page=self.page,
                )
        for need in ("day", "batch"):
            if need not in self.labels:
                self.usable = False
                issues.block(
                    "missing_column", f"The timetable has no “{need.title()}” column heading.", page=self.page
                )
        self.usable = self.usable and bool(self.slots)

    usable = True

    def of(self, cell):
        for key, heading in self.labels.items():
            if heading.x0 < cell.cx < heading.x1:
                return key
        return None

    def carry_on(self, cells, tol):
        """Whether these cells of a page without headings stand under the same columns."""
        return all(
            any(abs(c.x0 - h.x0) <= tol and abs(c.x1 - h.x1) <= tol for c in cells)
            for h in self.labels.values()
        )


def parse(grid, filename=""):
    """Read every page or tab. One without headings of its own can only be the rest of the page before."""
    issues = Issues()
    headers = {}
    for band in grid.bands():
        if band[0].page not in headers and sum(1 for c in band if SLOT.match(c.text)) >= 2:
            headers[band[0].page] = band
    nothing = {"week_start": None, "slots": [], "rows": [], "sessions": []}
    if not headers:
        issues.block("no_time_header", "No row of time slots such as “09:00-09:30” was found.")
        return {**nothing, "issues": issues.items}
    columns, slots, rows, days, sessions = None, [], [], [], []
    for number in sorted({c.page for c in grid.cells if c.text}):
        cells = [c for c in grid.cells if c.page == number]
        header = headers.get(number)
        if header:
            columns = Columns(header, issues)
            if not columns.usable:
                continue
            slots += [s for s in columns.slots if s not in slots]
        elif not (
            grid.format == "pdf" and columns and columns.usable and columns.carry_on(cells, grid.tolerance)
        ):
            issues.warn(
                "page_not_read",
                f"{_page_name(grid, number)} has no row of time slots, so no classes were read from it.",
                page=number,
            )
            continue
        top = header[0].bottom if header else 0
        page_rows, page_days = _read_page(grid, number, top, columns, sessions, issues)
        taught = {(normal(r["batch"]), normal(r["group"]), r["day"]) for r in rows}
        if any((normal(r["batch"]), normal(r["group"]), r["day"]) in taught for r in page_rows if r["day"]):
            issues.block(
                "page_repeats",
                f"{_page_name(grid, number)} has a batch and day that an earlier one has too, and the classes "
                "of both were read. If it is another week or an old copy, upload a file without it.",
                page=number,
            )
        rows += page_rows
        days += page_days
    if not slots:
        return {**nothing, "issues": issues.items}
    week = week_from_text(grid.title, filename)
    for page_number, text, box in grid.loose:
        issues.warn(
            "loose_text",
            f"Text “{text}” on page {page_number} is outside every cell.",
            page=page_number,
            box=box,
        )
    for page_number, text, box in grid.overflow:
        issues.note(
            "overflow",
            f"Text “{text}” runs across a cell border; it was read with its main cell.",
            page=page_number,
            box=box,
        )
    _check(sessions, issues)
    if week and days and week.weekday() != min(d["index"] for d in days):
        issues.warn(
            "week_mismatch",
            f"The title gives a week starting {week:%A %d %B %Y}, but the first day listed is "
            f"{min(days, key=lambda d: d['index'])['label']}.",
        )
    for session in sessions:
        session["date"] = (
            (week + datetime.timedelta(days=session["day"] - week.weekday())).isoformat() if week else None
        )
    return {
        "week_start": week.isoformat() if week else None,
        "slots": [{"start": clock(s["start"]), "end": clock(s["end"]), "label": s["label"]} for s in slots],
        "rows": [{"batch": r["batch"], "group": r["group"]} for r in rows],
        "sessions": sessions,
        "issues": issues.items,
    }


def _page_name(grid, number):
    name = grid.pages[number - 1].get("name") if number <= len(grid.pages) else None
    return f"The tab “{name}”" if name else f"Page {number}"


def _read_page(grid, page, top, columns, sessions, issues):
    """Add the classes of one page to `sessions`. Returns its rows and days."""
    slots, tol = columns.slots, grid.tolerance
    first_slot = slots[0]["x0"]
    below = [c for c in grid.cells if c.page == page and c.top >= top - tol]
    labels = defaultdict(list)
    blocks = []
    for cell in below:
        if cell.x1 <= first_slot + tol:
            key = columns.of(cell)
            if key and cell.text:
                labels[key].append(cell)
            elif cell.text:
                issues.warn(
                    "stray_text", f"Text “{cell.text}” is outside the day, batch and sub-batch columns.", cell
                )
        else:
            blocks.append(cell)
    days = []
    for cell in labels["day"]:
        key = normal(cell.text)[:3]
        if key not in DAYS:
            issues.block("unknown_day", f"“{cell.text}” is not a day of the week.", cell)
            continue
        days.append({"index": DAYS[key], "label": cell.text, "cell": cell})
    rows = []
    for cell in labels["group"] or []:
        batch = next((b for b in labels["batch"] if b.top < cell.cy < b.bottom), None)
        rows.append({"cell": cell, "batch": batch.text if batch else "", "group": cell.text})
    for batch in labels["batch"]:
        if not any(r["cell"].top >= batch.top - tol and r["cell"].bottom <= batch.bottom + tol for r in rows):
            rows.append({"cell": batch, "batch": batch.text, "group": ""})
    rows.sort(key=lambda r: r["cell"].top)

    def time_at(x, edge):
        best = min(slots, key=lambda s: abs(s[edge] - x))
        return best["start" if edge == "x0" else "end"] if abs(best[edge] - x) <= tol else None

    boundaries = sorted({s["x0"] for s in slots} | {s["x1"] for s in slots})
    for number, x0, y0, x1, bottom, _ in grid.fills:
        if number != page or x0 < first_slot - tol or y0 < top - tol:
            continue
        if not any(abs(x0 - b) <= tol for b in boundaries) or not any(abs(x1 - b) <= tol for b in boundaries):
            issues.block(
                "fill_misaligned",
                "A coloured block does not line up with the time columns; a cell border may be missing.",
                page=number,
                box=[round(v, 1) for v in (x0, y0, x1, bottom)],
            )
    for cell in sorted(blocks, key=lambda c: (c.top, c.x0)):
        if not cell.text:
            if cell.fill:
                issues.warn(
                    "coloured_without_text",
                    "A coloured block has no text. If it is a class, add it by hand; otherwise ignore it.",
                    cell,
                )
            continue
        if BREAKS.match(cell.text.strip()):
            continue
        start, end = time_at(cell.x0, "x0"), time_at(cell.x1, "x1")
        if start is None or end is None:
            issues.block(
                "misaligned_block",
                f"“{cell.text}” does not line up with the time headings.",
                cell,
            )
            continue
        day = [d for d in days if d["cell"].top - tol <= cell.top and cell.bottom <= d["cell"].bottom + tol]
        if len(day) != 1:
            issues.block("no_day", f"“{cell.text}” is not inside exactly one day.", cell)
            continue
        covered = [
            r for r in rows if r["cell"].top >= cell.top - tol and r["cell"].bottom <= cell.bottom + tol
        ]
        if not covered:
            issues.block("no_rows", f"“{cell.text}” does not cover any batch row.", cell)
            continue
        shades = {
            f[5]
            for f in grid.fills
            if f[0] == cell.page
            and cell.x0 < (f[1] + f[3]) / 2 < cell.x1
            and cell.top < (f[2] + f[4]) / 2 < cell.bottom
        }
        if len(shades) > 1 or cell.text.count("(") > 1:
            issues.block(
                "merged_classes",
                f"“{cell.text}” looks like more than one class in a single cell; a border may be missing.",
                cell,
            )
            continue
        info, unsure = describe(cell.text)
        groups = [
            {"batch": r["batch"], "group": r["group"], "all": "all" in normal(r["batch"]).split()}
            for r in covered
        ]
        session = {
            "key": f"c{len(sessions) + 1}",
            "day": day[0]["index"],
            "day_label": day[0]["label"],
            "start": clock(start),
            "end": clock(end),
            "groups": groups,
            **info,
            "source": cell.source(),
        }
        sessions.append(session)
        names = {normal(g["group"]) for g in groups} | {normal(g["batch"]) for g in groups}
        # "(A-101)" is a room, unless the group of this row is called A.
        unsure = unsure or any(normal(room.split("-")[0]) in names for room in info["rooms"] if "-" in room)
        if not info["rooms"]:
            issues.warn(
                "no_room", f"{info['text']} on {day[0]['label']} {clock(start)} has no room.", session=session
            )
        elif unsure:
            issues.warn(
                "room_text",
                f"{info['text']} on {day[0]['label']} {clock(start)} was read with room "
                f"{', '.join(info['rooms'])}. Check it, because the text in the brackets may mean something else.",
                session=session,
            )
        if info["named_group"]:
            if normal(info["named_group"]) not in names:
                issues.warn(
                    "group_mismatch",
                    f"“{info['text']}” names {info['named_group']} but sits in the row of "
                    f"{', '.join(g['group'] or g['batch'] for g in groups)}.",
                    session=session,
                )
    for row in rows:
        inside = [d for d in days if d["cell"].top - tol <= row["cell"].cy <= d["cell"].bottom + tol]
        row["day"] = inside[0]["label"][:3].casefold() if len(inside) == 1 else None
    return rows, days


def _overlap(a, b):
    return a["day"] == b["day"] and a["start"] < b["end"] and b["start"] < a["end"]


def _check(sessions, issues):
    for i, a in enumerate(sessions):
        for b in sessions[i + 1 :]:
            if not _overlap(a, b):
                continue
            shared = {(g["batch"], g["group"]) for g in a["groups"]} & {
                (g["batch"], g["group"]) for g in b["groups"]
            }
            if shared:
                issues.block(
                    "double_booked",
                    f"{a['text']} and {b['text']} overlap for the same group on {a['day_label']}.",
                    session=b,
                    other=a,
                )
            rooms = set(a["rooms"]) & set(b["rooms"])
            if rooms and normal(a["subject"]) != normal(b["subject"]):
                issues.warn(
                    "room_clash",
                    f"Room {', '.join(sorted(rooms))} hosts {a['text']} and {b['text']} at the same time on "
                    f"{a['day_label']}.",
                    session=b,
                    other=a,
                )
