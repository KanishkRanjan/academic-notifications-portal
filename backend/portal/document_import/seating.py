"""Exam seating plans: rooms of labelled seat grids, one student (name and roll number) per cell."""

import re
from collections import Counter, defaultdict

from .issues import Issues

DEFAULT_ROLL = r"[A-Z]\d{2}[A-Z]\d{2}[A-Z]?\d{4}"
# "Room 901", "Room No. LH 101" or "Rooms: 4/12". The name goes on until a sign that cannot be part of it.
NOT_A_NAME = r"(?:wise|nos?|number|capacity|strength|seats?)\b"
ROOM = re.compile(
    rf"\b(?P<word>Rooms?)(?:[ \t]*(?:Nos?|Number)(?![^\W\d_])\.?)?[\s:.#(–—-]*(?!{NOT_A_NAME})"
    r"(?P<name>[^\W_](?:[\w ./&'’–—-]*[^\W_])?)(?P<rest>[^\n]*)",
    re.I,
)
SIZE = re.compile(r"\(?\s*(?:(?:capacity|strength|seats)\W*)?\d+\s*(?:seats?|students?|benches)?\W*", re.I)
ROW_LABEL = re.compile(r"^(?:(seat|bench|row)\s*)?(\d{1,3})$", re.I)
SENTENCE = 60  # a longer text alone in its row is a note, not a heading
EMPTY = {"", "—", "–", "-", "--", "x", "nil", "empty", "vacant", "n/a"}


def roll_pattern(pattern=None):
    return re.compile(pattern or DEFAULT_ROLL)


def find_rolls(text, pattern):
    """Roll numbers in a cell, rebuilt across line breaks; returns [(roll, start, end)] in raw indices."""
    index = [i for i, ch in enumerate(text) if not ch.isspace()]
    compact = "".join(text[i] for i in index)
    return [(m.group(), index[m.start()], index[m.end() - 1] + 1) for m in pattern.finditer(compact)]


def split_cell(text, pattern):
    rolls = find_rolls(text, pattern)
    name = text
    for _, start, end in reversed(rolls):
        name = name[:start] + " " + name[end:]
    return [r for r, _, _ in rolls], re.sub(r"\s+", " ", name).strip(" ,;:-")


def read_room(text):
    """The name of a room in its heading, and whether staff should look at it."""
    found = ROOM.search(text)
    if not found:
        return None
    name, rest = re.sub(r"\s+", " ", found["name"]), found["rest"]
    words = name.split()
    before = text[: found.start()].rpartition("\n")[2]
    unsure = (
        # Something of the line was left out, other than how many seats the room has.
        (re.search(r"[^\W_]", rest) and not SIZE.fullmatch(rest.strip()))
        # "901 End semester exam" may be a room and the name of the exam.
        or (name[0].isdigit() and any(re.search(r"[^\W\d_]{3}", w) for w in words))
        or len(words) > 4
        # "Do not leave the room before 10:00" is a sentence.
        or (found["word"].islower() and re.search(r"[^\W_]", before))
    )
    return name, bool(unsure)


def _label(text):
    text = re.sub(r"\b[A-Z]{3,}\b", lambda m: m.group().title(), re.sub(r"\s+", " ", text).strip())
    return f"Column {text}" if re.fullmatch(r"\d+(\s*\(.*\))?", text) else text


def parse(grid, pattern=None):
    pattern = roll_pattern(pattern)
    issues = Issues()
    seats, rooms = [], []
    room = None
    doubt = None  # why the next seats may belong to another room
    tol = grid.tolerance
    for band in grid.bands():
        filled = [c for c in band if c.text]
        if not filled:
            continue
        header = next((c for c in filled if read_room(c.text) and not find_rolls(c.text, pattern)), None)
        if header:
            doubt = None
            name, unsure = read_room(header.text)
            if unsure:
                issues.warn(
                    "room_name",
                    f"“{' '.join(header.text.split())}” was read as Room {name}. If the room has another name, "
                    "correct the heading in the sheet and upload it again.",
                    header,
                )
            room = {
                "name": name,
                "pages": [header.page],
                "source": header.source(),
                "columns": [],
                "data": False,
                "seats": 0,
                "empty": 0,
            }
            rooms.append(room)
            for cell in filled:
                if cell is not header:
                    issues.warn(
                        "stray_text",
                        f"Text “{cell.text}” sits beside the Room {room['name']} heading and is not a seat.",
                        cell,
                    )
            continue
        if room is None:
            for cell in filled:
                if find_rolls(cell.text, pattern):
                    issues.block("seat_outside_room", "A roll number appears before any room heading.", cell)
                else:
                    issues.note("ignored_text", f"Ignored heading text “{cell.text}”.", cell)
            continue
        if band[0].page not in room["pages"]:
            room["pages"].append(band[0].page)
            if grid.format == "xlsx":
                doubt = (f"the tab “{grid.pages[band[0].page - 1]['name']}”, which names no room", filled[0])
            else:
                issues.note(
                    "room_continues",
                    f"Room {room['name']} continues on page {band[0].page}; its column headings carry over.",
                    band[0],
                )
        label_cell = filled[0] if ROW_LABEL.match(filled[0].text) else None
        has_roll = any(find_rolls(c.text, pattern) for c in filled)
        only_labels = len(filled) > 1 and all(ROW_LABEL.match(c.text) for c in filled)
        if not has_roll and (not label_cell or (only_labels and not room["data"])):
            alone = filled[0].text if len(filled) == 1 else ""
            if len(alone) > SENTENCE:
                issues.note("ignored_text", f"Ignored the text “{alone}” in Room {room['name']}.", filled[0])
                continue
            if room["data"] and alone and alone not in (t for _, _, t in room["columns"]):
                doubt = (f"“{alone}”", filled[0])
            elif room["data"]:
                issues.warn(
                    "headings_changed",
                    f"New column headings appear partway through Room {room['name']}.",
                    filled[0],
                )
            if room["data"]:
                room["columns"] = []
                room["data"] = False
            room["columns"].extend((c.x0, c.x1, c.text) for c in filled)
            continue
        if doubt and has_roll:
            issues.block(
                "other_room",
                f"The seats after {doubt[0]} were read into Room {room['name']}. If they are in another room, "
                "write “Room” and its name above them in the sheet and upload it again.",
                doubt[1],
            )
            doubt = None
        room["data"] = True
        if label_cell is None:
            issues.block(
                "row_without_label",
                f"A row of seats in Room {room['name']} has no bench or seat number.",
                filled[0],
            )
            row_label = "Row ?"
        else:
            kind, number = ROW_LABEL.match(label_cell.text).groups()
            heading = [t for x0, x1, t in room["columns"] if x0 < label_cell.cx < x1]
            prefix = (kind or (heading[-1] if heading else "Row")).strip().title()
            row_label = f"{prefix} {number}"
        for cell in band:
            if cell is label_cell or (label_cell and cell.x1 <= label_cell.x0 + tol):
                continue
            text = cell.text
            column = [t for x0, x1, t in room["columns"] if x0 < cell.cx < x1]
            if text.casefold() in EMPTY:
                room["empty"] += bool(column)
                continue
            rolls, name = split_cell(text, pattern)
            if not rolls:
                issues.block(
                    "missing_roll",
                    f"Room {room['name']} · {row_label}: “{text}” has no complete roll number.",
                    cell,
                )
                continue
            if len(rolls) > 1:
                issues.block(
                    "several_rolls",
                    f"Room {room['name']} · {row_label} holds {len(rolls)} roll numbers in one seat.",
                    cell,
                )
                continue
            if re.search(r"\d", name):
                issues.block(
                    "unexpected_digits",
                    f"Room {room['name']} · {row_label}: “{text}” has digits outside the roll number.",
                    cell,
                )
            if not column:
                issues.block(
                    "unlabelled_column",
                    f"Seat {rolls[0]} in Room {room['name']} · {row_label} is under no column heading.",
                    cell,
                )
            column_label = " · ".join(_label(t) for t in column)
            room["seats"] += 1
            seats.append(
                {
                    "key": f"s{len(seats) + 1}",
                    "roll": rolls[0],
                    "name": name,
                    "room": room["name"],
                    "column": column_label,
                    "row": row_label,
                    "position": " · ".join(p for p in (column_label, row_label) if p),
                    "fill": cell.fill,
                    "source": cell.source(),
                }
            )
    _check(grid, pattern, seats, rooms, issues)
    for room in rooms:
        room.pop("columns")
        room.pop("data")
    return {"rooms": rooms, "seats": seats, "issues": issues.items}


def _check(grid, pattern, seats, rooms, issues):
    for page, text, box in grid.loose:
        if find_rolls(text, pattern):
            issues.block(
                "loose_roll",
                f"Roll number text “{text}” on page {page} is outside every cell.",
                page=page,
                box=box,
            )
        else:
            issues.warn(
                "loose_text", f"Text “{text}” on page {page} is outside every cell.", page=page, box=box
            )
    for page, text, box in grid.overflow:
        issues.warn(
            "overflow", f"Text “{text}” on page {page} runs across a cell border.", page=page, box=box
        )
    # Independent count: roll numbers in the raw drawing-order text of each page, with no geometry.
    found = Counter(seat["source"]["page"] for seat in seats)
    for issue in issues.items:
        if issue["code"] in {"several_rolls", "seat_outside_room"}:
            found[issue["source"]["page"]] += len(find_rolls(issue["detail"], pattern)) or 1
    for page, raw in enumerate(grid.stream, 1):
        expected = len(pattern.findall(re.sub(r"\s", "", raw)))
        if expected != found[page]:
            issues.block(
                "count_mismatch",
                f"Page {page} contains {expected} roll numbers but {found[page]} were placed in seats.",
                page=page,
            )
    by_roll = defaultdict(list)
    by_place = defaultdict(list)
    for seat in seats:
        by_roll[seat["roll"].upper()].append(seat)
        by_place[(seat["room"], seat["column"], seat["row"])].append(seat)
    for roll, group in by_roll.items():
        if len(group) > 1:
            places = "; ".join(f"Room {s['room']} · {s['position']}" for s in group)
            for seat in group:
                issues.block("duplicate_roll", f"{roll} is seated more than once: {places}.", seat=seat)
    for (room, column, row), group in by_place.items():
        if len(group) > 1:
            for seat in group:
                issues.block(
                    "duplicate_seat",
                    f"Room {room} · {column} · {row} is given to {len(group)} students.",
                    seat=seat,
                )
    series = defaultdict(Counter)
    for seat in seats:
        series[seat["roll"][:3]][seat["fill"]] += 1
    odd = defaultdict(list)
    for seat in seats:
        usual, count = series[seat["roll"][:3]].most_common(1)[0]
        if seat["fill"] != usual and count > 2:
            odd[seat["room"]].append(seat)
    for room, group in odd.items():
        issues.warn(
            "colour_mismatch",
            f"Room {room}: {len(group)} students sit in cells coloured like a different roll-number "
            "series. Check that the right students are in those columns.",
            seat=group[0],
        )
    for room in rooms:
        if not room["seats"]:
            issues.warn("empty_room", f"Room {room['name']} has no seated students.", page=room["pages"][0])
