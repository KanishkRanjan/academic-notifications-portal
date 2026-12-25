"""Read the staff roster template without evaluating spreadsheet formulas."""

import base64
import csv
import io
import zipfile
from datetime import date, time, timedelta

from django.core.exceptions import ValidationError
from openpyxl import load_workbook


HEADERS = {
    "name": "name",
    "email": "email",
    "roll no.": "registration",
    "roll no": "registration",
    "roll number": "registration",
    "batch": "batch",
    "lab group": "lab",
    "minor": "minor",
    "minor group": "minor_group",
}
REQUIRED = {"name", "email", "registration"}
STUDENTS = 2000
# Colours and borders can reach far outside the table. They are looked past, but not without an end.
LAST_LINE, LAST_COLUMN = 50_000, 50


def table_rows(kind, content):
    if kind == "csv":
        text = io.StringIO(content.lstrip("\ufeff"), newline=None)  # Old Macs end a line with \r alone.
        first = text.readline()
        text.seek(0)
        # Excel separates with the list separator of the computer it runs on.
        yield from csv.reader(text, strict=True, delimiter=max(",;\t", key=first.count))
        return
    raw = base64.b64decode(content, validate=True)
    if len(raw) > 1_000_000:
        raise ValidationError("Choose an Excel file smaller than 1 MB.")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if len(archive.infolist()) > 150 or sum(item.file_size for item in archive.infolist()) > 12_000_000:
            raise ValidationError("The Excel workbook is too large.")
        if any(item.filename.lower().endswith("vbaproject.bin") for item in archive.infolist()):
            raise ValidationError("Use an Excel workbook without macros.")
    workbook = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
    try:
        if len(workbook.worksheets) != 1:
            raise ValidationError("Use a workbook with one roster sheet.")
        sheet = workbook.worksheets[0]
        sheet.reset_dimensions()
        for number, cells in enumerate(sheet.iter_rows(max_col=LAST_COLUMN), 1):
            values = []
            for cell in cells:
                if cell.data_type in {"f", "e"}:
                    raise ValidationError("Replace spreadsheet formulas or errors with plain text.")
                value = cell.value
                if isinstance(value, (date, time, timedelta)):
                    raise ValidationError(
                        f"Row {number} has a date or time in it. Format that cell as text and type it again."
                    )
                if isinstance(value, float) and value.is_integer():
                    value = int(value)  # Some programs store 247 as 247.0.
                if value is None:
                    values.append("")
                elif isinstance(value, int) and cell.number_format and set(cell.number_format) == {"0"}:
                    values.append(str(value).zfill(min(len(cell.number_format), 40)))
                else:
                    values.append(str(value))
            yield values
    finally:
        workbook.close()


def trimmed(values):
    """The cells of a row without spaces around them, and without the empty ones at its end."""
    values = [value.strip() for value in values]
    while values and not values[-1]:
        values.pop()
    return values


def read(kind, content):
    try:
        reader = map(trimmed, table_rows(kind, content))
        fields = [HEADERS.get(" ".join(value.casefold().split())) for value in next(reader, [])]
        if None in fields or not REQUIRED <= set(fields) or len(set(fields)) != len(fields):
            raise ValidationError(
                "Name the columns in the first row “Name”, “Email” and “Roll No.”. You can also use “Batch”, "
                "“Lab group”, “Minor” and “Minor group”."
            )
        rows = []
        for number, values in enumerate(reader, 2):
            if number > LAST_LINE:
                raise ValidationError(
                    "The sheet goes on far below the students. Copy the students into a new sheet."
                )
            if not values:
                continue
            if len(rows) == STUDENTS:
                raise ValidationError("Use at most 2,000 roster rows.")
            if any("\ufffd" in value for value in values):
                raise ValidationError(
                    f"Row {number} has letters that could not be read. In Excel, save the file as "
                    "“CSV UTF-8” or as an Excel workbook (.xlsx), and choose it again."
                )
            if len(values) > len(fields):
                raise ValidationError(f"Row {number} has extra values outside the roster columns.")
            rows.append({"line": number, **dict(zip(fields, values))})
        if not rows:
            raise ValidationError("The roster file contains no students.")
        return rows
    except ValidationError:
        raise
    except Exception:  # A damaged workbook can fail anywhere in the ZIP, XML and Excel readers.
        raise ValidationError("Could not read the roster. Use the provided CSV or Excel template.") from None
