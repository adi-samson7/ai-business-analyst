"""Read a CSV or XLSX file into a DataFrame of strings. Typing happens in the cleaner."""

from __future__ import annotations

import csv
import datetime as dt
import zipfile
from pathlib import Path

import pandas as pd

from app.errors import UserError

SUPPORTED = {".csv", ".tsv", ".txt", ".xlsx"}
# An .xlsx is a zip file; refuse ones that unpack to something huge.
MAX_XLSX_UNPACKED_BYTES = 400 * 1024 * 1024


def read_table(path: Path, max_rows: int, max_columns: int) -> tuple[pd.DataFrame, dict]:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise UserError("Unsupported file type. Upload a .csv, .tsv or .xlsx file.")
    frame, info = _read_xlsx(path, max_rows) if suffix == ".xlsx" else _read_csv(path, max_rows)

    if frame.shape[1] == 0 or frame.shape[0] == 0:
        raise UserError("The file has no data rows.")
    if frame.shape[0] > max_rows:
        raise UserError(f"The file has more than {max_rows:,} rows. Upload a smaller file.", 413)
    if frame.shape[1] > max_columns:
        raise UserError(f"The file has more than {max_columns} columns.", 413)
    return frame, info


def _detect_encoding(path: Path) -> str:
    with path.open("rb") as handle:
        head = handle.read(4)
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            while handle.read(1 << 20):
                pass
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def _detect_delimiter(path: Path, encoding: str) -> str:
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        sample = handle.read(64 * 1024)
    if "\n" in sample:
        sample = sample[: sample.rfind("\n")]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        header = sample.split("\n", 1)[0]
        return max(",;\t|", key=header.count) if any(c in header for c in ";\t|") else ","


def _read_csv(path: Path, max_rows: int) -> tuple[pd.DataFrame, dict]:
    encoding = _detect_encoding(path)
    delimiter = _detect_delimiter(path, encoding)
    try:
        frame = pd.read_csv(
            path,
            sep=delimiter,
            encoding=encoding,
            encoding_errors="replace",
            dtype=str,
            keep_default_na=False,
            index_col=False,
            nrows=max_rows + 1,
        )
    except pd.errors.EmptyDataError as exc:
        raise UserError("The file is empty.") from exc
    except (pd.errors.ParserError, csv.Error, UnicodeError) as exc:
        raise UserError(f"Could not parse the CSV file: {exc}") from exc
    return frame.fillna(""), {"format": "csv", "encoding": encoding, "delimiter": delimiter}


def _cell_to_text(value: object) -> str:
    if value is None or (isinstance(value, float) and value != value) or value is pd.NaT:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0):
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    return str(value)


def _read_xlsx(path: Path, max_rows: int) -> tuple[pd.DataFrame, dict]:
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_XLSX_UNPACKED_BYTES:
                raise UserError("The spreadsheet is too large once unpacked.", 413)
        with pd.ExcelFile(path, engine="openpyxl") as book:
            sheets = [str(name) for name in book.sheet_names]
            raw = pd.read_excel(book, sheet_name=sheets[0], dtype=object, keep_default_na=False, nrows=max_rows + 1)
    except UserError:
        raise
    except Exception as exc:  # openpyxl raises many different types for broken files
        raise UserError("Could not read the spreadsheet. Is it a valid .xlsx file?") from exc
    data: dict[str, list[str]] = {}
    for index, header in enumerate(raw.columns):
        name, suffix = str(header), 2
        # Headers such as 1 and "1" become the same text; keep both columns.
        while name in data:
            name, suffix = f"{header}_{suffix}", suffix + 1
        data[name] = [_cell_to_text(v) for v in raw.iloc[:, index]]
    return pd.DataFrame(data, dtype=str), {"format": "xlsx", "sheet": sheets[0], "sheets": sheets}
