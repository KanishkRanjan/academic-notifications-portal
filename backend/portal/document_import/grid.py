"""Read a spreadsheet export (PDF text layer or XLSX) into cells with exact geometry.

Nothing here guesses from a flat text stream: every value comes from a cell whose borders were
drawn in the PDF or merged in the workbook, and every character must land in exactly one cell.
Scanned or photographed pages have no text layer and are rejected rather than read by OCR.
"""

import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError

MAX_BYTES = 15_000_000
MAX_PAGES = 40
TABLE_SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
WHITE = "ffffff"
THIN = 3  # points; a filled rectangle narrower than this is a border


@dataclass
class Cell:
    page: int
    x0: float
    x1: float
    top: float
    bottom: float
    lines: list = field(default_factory=list)
    fill: str | None = None
    ink: str | None = None
    ref: str = ""
    unsure: bool = False  # grew over empty neighbours without a border that shows where it ends
    painted: bool = False  # but its own colour shows it

    @property
    def text(self):
        return "\n".join(self.lines).strip()

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.top + self.bottom) / 2

    def source(self):
        return {
            "page": self.page,
            "box": [round(v, 1) for v in (self.x0, self.top, self.x1, self.bottom)],
            "ref": self.ref,
        }


@dataclass
class Grid:
    format: str
    cells: list
    pages: list  # [{"width", "height"}]
    stream: list  # raw text per page in drawing order, for independent counts
    loose: list  # [(page, text, box)] text that fell outside every cell
    overflow: list  # [(page, text, box)] text runs that crossed a cell border
    title: str = ""
    tolerance: float = 2.0
    fills: list = field(default_factory=list)  # [(page, x0, top, x1, bottom, colour)] drawn backgrounds
    hidden: list = field(default_factory=list)  # what a workbook hides, in words

    def bands(self):
        """Rows of cells that start at the same edge, page by page, top to bottom."""
        bands = []
        for cell in sorted(self.cells, key=lambda c: (c.page, c.top, c.x0)):
            band = bands[-1] if bands else None
            if band and band[0].page == cell.page and cell.top - band[0].top <= self.tolerance:
                band.append(cell)
            else:
                bands.append([cell])
        return [sorted(band, key=lambda c: c.x0) for band in bands]


def colour(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = (value, value, value)
    if isinstance(value, (tuple, list)):
        if len(value) == 4:  # CMYK
            c, m, y, k = value
            value = ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
        if len(value) != 3:
            return None
        return "".join(f"{round(max(0, min(1, float(v))) * 255):02x}" for v in value)
    return None


def _check_size(raw):
    if len(raw) > MAX_BYTES:
        raise ValidationError("Choose a document smaller than 15 MB.")


def read_pdf(raw):
    _check_size(raw)
    if not raw.startswith(b"%PDF-"):
        raise ValidationError("This file is not a PDF.")
    import pdfplumber
    from pdfminer.pdfparser import PDFSyntaxError

    try:
        pdf = pdfplumber.open(io.BytesIO(raw))
    except (PDFSyntaxError, ValueError) as error:
        raise ValidationError("The PDF could not be read.") from error
    with pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise ValidationError(f"Use a PDF with at most {MAX_PAGES} pages.")
        cells, pages, stream, loose, overflow, drawn = [], [], [], [], [], []
        text_pages = 0
        for number, page in enumerate(pdf.pages, 1):
            pages.append({"width": float(page.width), "height": float(page.height)})
            chars = [c for c in page.chars if c["text"].strip()]
            stream.append("".join(c["text"] for c in page.chars))
            if chars:
                text_pages += 1
            boxes = []
            for table in page.find_tables(TABLE_SETTINGS):
                boxes.extend(table.cells)
            fills = [
                r
                for r in page.rects
                if r.get("fill") and colour(r.get("non_stroking_color")) and not _is_thin(r)
            ]
            page_cells = [Cell(number, b[0], b[2], b[1], b[3]) for b in boxes]
            drawn.extend(
                (number, r["x0"], r["top"], r["x1"], r["bottom"], colour(r["non_stroking_color"]))
                for r in fills
                if colour(r["non_stroking_color"]) != WHITE
            )
            for cell in page_cells:
                cell.ref = f"Page {number}"
                inside = [
                    r
                    for r in fills
                    if r["x0"] - 1 <= cell.cx <= r["x1"] + 1 and r["top"] - 1 <= cell.cy <= r["bottom"] + 1
                ]
                if inside:  # the last rectangle drawn is the one on top
                    shown = colour(inside[-1].get("non_stroking_color"))
                    cell.fill = None if shown == WHITE else shown
            borders = _borders(page)
            page_cells = _merge_unbordered(
                page_cells,
                lambda vertical, at, a, b: _border_seen(borders[vertical], at, a, b),
                lambda cell: any(_cell_at([cell], char) for char in chars),
            )
            _assign_runs(number, page, chars, page_cells, loose, overflow)
            cells.extend(page_cells)
        if not text_pages:
            raise ValidationError(
                "This PDF has no text layer, so it looks like a scan or photo. Upload the export from the "
                "spreadsheet (File → Download → PDF) or the original sheet as .xlsx."
            )
        title = (pdf.metadata or {}).get("Title", "")
        return Grid(
            "pdf",
            cells,
            pages,
            stream,
            loose,
            overflow,
            title=title if isinstance(title, str) else "",
            fills=drawn,
        )


def _is_thin(rect):
    return min(rect["x1"] - rect["x0"], rect["bottom"] - rect["top"]) < THIN


def _borders(page):
    """The drawn borders as {vertical: [(position, from, to)]}.

    Some programs draw a border as a line, some as the outline of a rectangle and some as a very thin
    filled rectangle.
    """
    found = {True: [], False: []}

    def add(x0, x1, top, bottom):
        if x1 - x0 < bottom - top:
            found[True].append(((x0 + x1) / 2, top, bottom))
        else:
            found[False].append(((top + bottom) / 2, x0, x1))

    for line in page.lines:
        if line.get("stroke", True) and colour(line.get("stroking_color")) not in (None, WHITE):
            if min(abs(line["x1"] - line["x0"]), abs(line["bottom"] - line["top"])) < 1:
                add(line["x0"], line["x1"], line["top"], line["bottom"])
    for rect in page.rects:
        x0, x1, top, bottom = rect["x0"], rect["x1"], rect["top"], rect["bottom"]
        if rect.get("stroke") and colour(rect.get("stroking_color")) not in (None, WHITE):
            for x in (x0, x1):
                add(x, x, top, bottom)
            for y in (top, bottom):
                add(x0, x1, y, y)
        elif rect.get("fill") and colour(rect.get("non_stroking_color")) not in (None, WHITE):
            if _is_thin(rect):
                add(x0, x1, top, bottom)
    return found


def _border_seen(borders, at, a, b, tol=1.5):
    """True when borders cover at least half of the edge from a to b at position `at`."""
    covered = sum(
        max(0.0, min(b, end) - max(a, start)) for place, start, end in borders if abs(place - at) <= tol
    )
    return covered >= (b - a) * 0.5


def _merge_unbordered(cells, seen, inked, tol=1.5):
    """Join neighbouring cells that a reader sees as one block.

    Table detection treats the edges of background rectangles as borders too, because some exports
    draw no line between cells of different colours. Where two cells share a whole edge with no
    visible border along it, have the same background, and at most one of them holds text, the edge
    is invisible and the cells are one block, as when a timetable session is painted row by row.
    `seen(vertical, at, a, b)` says whether a border is drawn; `inked(cell)` whether a cell has text.
    """
    left = list(cells)
    sides = _Sides(left, tol)
    place = {id(cell): n for n, cell in enumerate(left)}
    text = {id(cell): inked(cell) for cell in left}
    edges = _Edges(left, tol)
    grown = set()

    def one_block(one, two):
        if one.page != two.page or one.fill != two.fill or (text[id(one)] and text[id(two)]):
            return False
        if abs(one.top - two.top) <= tol and abs(one.bottom - two.bottom) <= tol:
            first, second = (one, two) if one.x0 < two.x0 else (two, one)
            return abs(first.x1 - second.x0) <= tol and not seen(True, second.x0, first.top, first.bottom)
        if abs(one.x0 - two.x0) <= tol and abs(one.x1 - two.x1) <= tol:
            upper, lower = (one, two) if one.top < two.top else (two, one)
            return abs(upper.bottom - lower.top) <= tol and not seen(False, lower.top, upper.x0, upper.x1)
        return False

    # Always the first two cells in reading order, so that the result does not depend on the search.
    at = 0
    while at < len(left):
        one = left[at]
        if one is None:
            at += 1
            continue
        near = sorted({place[id(cell)] for cell in edges.beside(one)} - {at})
        other = next((n for n in near if one_block(one, left[n])), None)
        if other is None:
            at += 1
            continue
        at, other = min(at, other), max(at, other)
        one, two = left[at], left[other]
        edges.remove(one)
        edges.remove(two)
        one.x0, one.x1 = min(one.x0, two.x0), max(one.x1, two.x1)
        one.top, one.bottom = min(one.top, two.top), max(one.bottom, two.bottom)
        if two.lines and not one.lines:
            one.lines, one.ink, one.ref = two.lines, two.ink, two.ref
        text[id(one)] = text[id(one)] or text[id(two)]
        left[other] = None
        edges.add(one)
        grown.add(id(one))
    cells = [cell for cell in left if cell is not None]
    for cell in cells:
        if id(cell) not in grown:
            continue
        bare = [
            side
            for side, border in (
                ("x0", (True, cell.x0, cell.top, cell.bottom)),
                ("x1", (True, cell.x1, cell.top, cell.bottom)),
                ("top", (False, cell.top, cell.x0, cell.x1)),
                ("bottom", (False, cell.bottom, cell.x0, cell.x1)),
            )
            if not seen(*border)
        ]
        cell.unsure = bool(bare)
        cell.painted = cell.fill is not None and not any(sides.same_colour(cell, side) for side in bare)
    return cells


class _Sides:
    """Tells whether a cell that has no border on one side has the same colour as what is beside it."""

    # The edge that touches each side from outside, and what that side runs along.
    ACROSS = {
        "x0": ("x1", "top", "bottom"),
        "x1": ("x0", "top", "bottom"),
        "top": ("bottom", "x0", "x1"),
        "bottom": ("top", "x0", "x1"),
    }

    def __init__(self, cells, tol):
        self.size, self.tol, self.found = max(2 * tol, 1), tol, {}
        for cell in cells:
            for edge, (_, start, end) in self.ACROSS.items():
                at = getattr(cell, edge)
                # Cells grow later, so this keeps the values they have now.
                kept = (at, getattr(cell, start), getattr(cell, end), cell.fill)
                self.found.setdefault((cell.page, edge, int(at // self.size)), []).append(kept)

    def same_colour(self, cell, side):
        edge, start, end = self.ACROSS[side]
        at, start, end = getattr(cell, side), getattr(cell, start), getattr(cell, end)
        near = int(at // self.size)
        return any(
            abs(place - at) <= self.tol
            and first < end - self.tol
            and last > start + self.tol
            and fill == cell.fill
            for key in (near - 1, near, near + 1)
            for place, first, last, fill in self.found.get((cell.page, edge, key), ())
        )


class _Edges:
    """Finds the cells that may share an edge with another one, without comparing every pair."""

    def __init__(self, cells, tol):
        self.size, self.found = max(2 * tol, 1), {}
        for cell in cells:
            self.add(cell)

    def _corners(self, cell):
        # Two neighbours share an upper left, upper right or lower left corner.
        return (("start", cell.x0, cell.top), ("right", cell.x1, cell.top), ("below", cell.x0, cell.bottom))

    def _key(self, page, kind, x, y):
        return page, kind, int(x // self.size), int(y // self.size)

    def add(self, cell):
        for corner in self._corners(cell):
            self.found.setdefault(self._key(cell.page, *corner), {})[id(cell)] = cell

    def remove(self, cell):
        for corner in self._corners(cell):
            self.found[self._key(cell.page, *corner)].pop(id(cell), None)

    def beside(self, cell):
        for kind, x, y in (
            ("start", cell.x1, cell.top),
            ("start", cell.x0, cell.bottom),
            ("right", cell.x0, cell.top),
            ("below", cell.x0, cell.top),
        ):
            page, _, column, row = self._key(cell.page, kind, x, y)
            for c in (column - 1, column, column + 1):
                for r in (row - 1, row, row + 1):
                    yield from self.found.get((page, kind, c, r), {}).values()


def _cell_at(cells, char):
    cx, cy = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
    for cell in cells:
        if cell.x0 <= cx <= cell.x1 and cell.top <= cy <= cell.bottom:
            return cell
    return None


def _spills(run):
    """A run already reaching past its cell is overflowing text, so its next word belongs to it."""
    if len({id(c["cell"]) for c in run["chars"]}) > 1:
        return True
    return any(
        c["cell"] is not None and (c["x0"] < c["cell"].x0 - 0.5 or c["x1"] > c["cell"].x1 + 0.5)
        for c in run["chars"]
    )


def _runs(chars, cells):
    """Join characters on one baseline into text runs.

    Letters closer than a fraction of the font size form one word, even across a cell border (text
    overflowing a cell). A space-sized gap joins words only inside one cell; across a border it ends
    the run, so neighbouring cells never share text.
    """
    runs = []
    for char in sorted(chars, key=lambda c: (round(c["top"]), c["x0"])):
        char = {**char, "cell": _cell_at(cells, char)}
        last = runs[-1] if runs else None
        gap = char["x0"] - last["x1"] if last else None
        same_line = last and abs(last["top"] - char["top"]) < 1 and gap > -1
        if same_line and gap < char["size"] * 0.12:
            last["text"] += char["text"]
        elif (
            same_line
            and gap < char["size"] * 0.6
            and (last["chars"][-1]["cell"] is char["cell"] or _spills(last))
        ):
            last["text"] += " " + char["text"]
        else:
            runs.append({"top": char["top"], "x1": char["x1"], "chars": [char], "text": char["text"]})
            continue
        last["chars"].append(char)
        last["x1"] = char["x1"]
    return runs


def _assign_runs(number, page, chars, cells, loose, overflow):
    owned = {id(cell): [] for cell in cells}
    for run in _runs(chars, cells):
        votes = Counter(id(c["cell"]) for c in run["chars"] if c["cell"] is not None)
        text = run["text"].strip()
        box = [
            round(min(c["x0"] for c in run["chars"]), 1),
            round(min(c["top"] for c in run["chars"]), 1),
            round(max(c["x1"] for c in run["chars"]), 1),
            round(max(c["bottom"] for c in run["chars"]), 1),
        ]
        if not votes:
            loose.append((number, text, box))
            continue
        if len(votes) > 1 or any(c["cell"] is None for c in run["chars"]):
            overflow.append((number, text, box))
        owned[votes.most_common(1)[0][0]].append(run)
    for cell in cells:
        runs = owned[id(cell)]
        lines = []
        for run in sorted(runs, key=lambda r: (round(r["top"]), r["chars"][0]["x0"])):
            if lines and abs(lines[-1][0] - run["top"]) < 1:
                lines[-1][1] += " " + run["text"]
            else:
                lines.append([run["top"], run["text"]])
        cell.lines = [re.sub(r"\s+", " ", text).strip() for _, text in lines if text.strip()]
        inks = Counter(colour(c.get("non_stroking_color")) for run in runs for c in run["chars"])
        cell.ink = inks.most_common(1)[0][0] if inks else None


def read_xlsx(raw):
    _check_size(raw)
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 300 or sum(i.file_size for i in archive.infolist()) > 60_000_000:
                raise ValidationError("The workbook is too large.")
            if any(i.filename.lower().endswith("vbaproject.bin") for i in archive.infolist()):
                raise ValidationError("Use a workbook without macros.")
        workbook = load_workbook(io.BytesIO(raw), keep_links=False)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError) as error:
        raise ValidationError("This file is not an Excel workbook.") from error
    cells, pages, stream = [], [], []
    hidden = [
        f"the tab “{ws.title}”" for ws in workbook.worksheets if ws.sheet_state != "visible" and _used(ws)
    ]
    visible = [ws for ws in workbook.worksheets if ws.sheet_state == "visible"]
    if not visible:
        raise ValidationError("The workbook has no visible sheet.")
    for number, sheet in enumerate(visible, 1):
        if sheet.max_row > 2000 or sheet.max_column > 200:
            raise ValidationError("Use a sheet with at most 2,000 rows and 200 columns.")
        pages.append(
            {"width": float(sheet.max_column + 1), "height": float(sheet.max_row + 1), "name": sheet.title}
        )
        rows = {r for r, shape in sheet.row_dimensions.items() if shape.hidden}
        columns = {
            c
            for shape in sheet.column_dimensions.values()
            if shape.hidden
            for c in range(shape.min or 0, (shape.max or 0) + 1)
        }
        # Where each row and column stands without the hidden ones, which have no height or width.
        down, along = _places(rows, sheet.max_row), _places(columns, sheet.max_column)
        lost_rows, lost_columns = set(), set()
        merged = {}
        covered = set()
        for rng in sheet.merged_cells.ranges:
            merged[(rng.min_row, rng.min_col)] = rng
            covered.update(
                (r, c)
                for r in range(rng.min_row, rng.max_row + 1)
                for c in range(rng.min_col, rng.max_col + 1)
                if (r, c) != (rng.min_row, rng.min_col)
            )
        raw_text = []
        edges = set()  # ("v", column_line, row) and ("h", row_line, column) where a border is drawn
        for row in sheet.iter_rows():
            for item in row:
                border = item.border
                if border is None or item.row in rows or item.column in columns:
                    continue
                x, y = along[item.column], down[item.row]
                if border.left is not None and border.left.style:
                    edges.add(("v", x, y))
                if border.right is not None and border.right.style:
                    edges.add(("v", x + 1, y))
                if border.top is not None and border.top.style:
                    edges.add(("h", y, x))
                if border.bottom is not None and border.bottom.style:
                    edges.add(("h", y + 1, x))
        sheet_cells = []
        for row in sheet.iter_rows():
            for item in row:
                if (item.row, item.column) in covered:
                    continue
                rng = merged.get((item.row, item.column))
                r1, c1 = (rng.max_row, rng.max_col) if rng else (item.row, item.column)
                x0, x1, top, bottom = along[item.column], along[c1 + 1], down[item.row], down[r1 + 1]
                if x0 == x1 or top == bottom:
                    if item.value is not None:
                        (lost_rows if top == bottom else lost_columns).add(
                            item.row if top == bottom else item.column
                        )
                    continue
                if item.data_type in {"f", "e"}:
                    raise ValidationError(
                        f"Cell {item.coordinate} on {sheet.title} holds a formula. Paste values instead."
                    )
                value = item.value
                if isinstance(value, float) and value.is_integer():
                    value = int(value)  # some programs write the number 1 as 1.0
                value = "" if value is None else str(value)
                raw_text.append(value)
                fill = None
                if item.fill is not None and item.fill.fill_type == "solid":
                    rgb = item.fill.fgColor.rgb if item.fill.fgColor.type == "rgb" else None
                    if isinstance(rgb, str) and len(rgb) >= 6:
                        fill = rgb[-6:].lower()
                        fill = None if fill == WHITE else fill
                ink = None
                if item.font is not None and item.font.color is not None and item.font.color.type == "rgb":
                    rgb = item.font.color.rgb
                    ink = rgb[-6:].lower() if isinstance(rgb, str) and len(rgb) >= 6 else None
                end = f"{get_column_letter(c1)}{r1}"
                ref = item.coordinate if end == item.coordinate else f"{item.coordinate}:{end}"
                lines = [re.sub(r"\s+", " ", part).strip() for part in value.splitlines()]
                sheet_cells.append(
                    Cell(
                        number,
                        float(x0),
                        float(x1),
                        float(top),
                        float(bottom),
                        [part for part in lines if part],
                        fill,
                        ink,
                        f"{sheet.title}!{ref}",
                    )
                )

        def drawn(vertical, at, a, b):
            units = range(int(a), int(b))
            shown = sum(1 for u in units if (("v", int(at), u) if vertical else ("h", int(at), u)) in edges)
            return shown * 2 >= len(units)

        cells.extend(_merge_unbordered(sheet_cells, drawn, lambda cell: bool(cell.lines), tol=0.1))
        stream.append("\n".join(raw_text))
        for lost, one, many in ((lost_rows, "row", "rows"), (lost_columns, "column", "columns")):
            if lost:
                hidden.append(f"{len(lost)} {one if len(lost) == 1 else many} in the tab “{sheet.title}”")
    return Grid(
        "xlsx",
        cells,
        pages,
        stream,
        [],
        [],
        title=workbook.properties.title or "",
        tolerance=0.5,
        hidden=hidden,
    )


def _places(hidden, last):
    places, at = {}, 1
    for n in range(1, last + 2):
        places[n] = at
        at += n not in hidden
    return places


def _used(sheet):
    rows = sheet.iter_rows(
        max_row=min(sheet.max_row, 2000), max_col=min(sheet.max_column, 200), values_only=True
    )
    return any(value is not None for row in rows for value in row)


def doubts(grid, result):
    """What the file itself leaves unsure: hidden parts, and values that may stand somewhere else."""
    found = []

    def add(level, code, message, source=None):
        found.append(
            {
                "id": f"g{len(found) + 1}",
                "level": level,
                "code": code,
                "message": message,
                "source": source,
                "row": None,
                "detail": "",
            }
        )

    if grid.hidden:
        add(
            "warning",
            "hidden_parts",
            f"Hidden parts of the file were not read: {', '.join(grid.hidden)}. If they belong to it, show them "
            "in the sheet and upload it again.",
        )
    # A class may be painted over several times. A seat is one place, so colour alone does not show it.
    seats, unsure = "seats" in result, {}
    for cell in grid.cells:
        if cell.unsure and cell.lines and (seats or not cell.painted):
            unsure.setdefault(cell.page, []).append(cell)
    hit = []
    for row in result["seats"] if seats else result["sessions"]:
        x0, top, _, bottom = row["source"]["box"]
        # The value itself, or a label to the left of it that says which row it is in.
        if any(
            cell.x0 <= x0 and cell.top < bottom and cell.bottom > top
            for cell in unsure.get(row["source"]["page"], [])
        ):
            hit.append(row["source"])
    if hit:
        what = "seats" if seats else "classes"
        add(
            "blocking",
            "no_borders",
            f"Some cells have no borders, so it is not sure where {len(hit)} {what} begin and end. Put borders "
            f"around every cell and upload the file again, or check these {what} one by one.",
            hit[0],
        )
    return found


def read(raw, filename):
    name = filename.lower()
    if name.endswith(".pdf"):
        return read_pdf(raw)
    if name.endswith(".xlsx"):
        return read_xlsx(raw)
    raise ValidationError("Upload the PDF export or the .xlsx sheet.")
