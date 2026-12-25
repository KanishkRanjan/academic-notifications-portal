"""Read the staff roster template without evaluating spreadsheet formulas."""

import base64
import binascii
import csv
import io
import zipfile

from django.core.exceptions import ValidationError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


HEADERS = {
    "name": "name",
    "email": "email",
    "roll no.": "registration",
    "batch": "batch",
    "lab group": "lab",
    "minor": "minor",
    "minor group": "minor_group",
}
REQUIRED = {"name", "email", "roll no."}
STUDENTS = 2000
# Colours and borders can reach far outside the table. They are looked past, but not without an end.
LAST_LINE, LAST_COLUMN = 50_000, 50


def table_rows(kind, content):
    if kind == "csv":
        yield from csv.reader(io.StringIO(content.lstrip("\ufeff")), strict=True)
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
        for cells in sheet.iter_rows(max_col=LAST_COLUMN):
            values = []
            for cell in cells:
                if cell.data_type in {"f", "e"}:
                    raise ValidationError("Replace spreadsheet formulas or errors with plain text.")
                value = cell.value
                if value is None:
                    values.append("")
                elif isinstance(value, int) and cell.number_format and set(cell.number_format) == {"0"}:
                    values.append(str(value).zfill(min(len(cell.number_format), 40)))
                else:
                    values.append(str(value))
            while values and not values[-1]:
                values.pop()
            yield values
    finally:
        workbook.close()


def read(kind, content):
    try:
        reader = table_rows(kind, content)
        header = [value.strip().casefold() for value in next(reader, [])]
        if not REQUIRED <= set(header) <= set(HEADERS) or len(set(header)) != len(header):
            raise ValidationError(
                "Use Name, Email and Roll No. Optional columns are Batch, Lab group, Minor and Minor group."
            )
        rows = []
        for number, values in enumerate(reader, 2):
            if number > LAST_LINE:
                raise ValidationError(
                    "The sheet goes on far below the students. Copy the students into a new sheet."
                )
            if not any(value.strip() for value in values):
                continue
            if len(rows) == STUDENTS:
                raise ValidationError("Use at most 2,000 roster rows.")
            if any("\ufffd" in value for value in values):
                raise ValidationError(
                    f"Row {number} has letters that could not be read. In Excel, save the file as "
                    "“CSV UTF-8” or as an Excel workbook (.xlsx), and choose it again."
                )
            if len(values) > len(header):
                raise ValidationError(f"Row {number} has extra values outside the roster columns.")
            rows.append(
                {
                    "line": number,
                    **{HEADERS[key]: value.strip() for key, value in zip(header, values)},
                }
            )
        if not rows:
            raise ValidationError("The roster file contains no students.")
        return rows
    except (
        binascii.Error,
        csv.Error,
        zipfile.BadZipFile,
        InvalidFileException,
        KeyError,
        ValueError,
        SyntaxError,
    ):
        raise ValidationError("Could not read the roster. Use the provided CSV or Excel template.") from None
