import csv
from datetime import datetime, date
from pathlib import Path
from collections.abc import Iterator

from openpyxl import load_workbook


def detect_encoding(path: Path) -> str:
    with open(path, "rb") as f:
        chunk = f.read(65536)
    for enc in ("utf-8-sig", "cp1251"):
        try:
            chunk.decode(enc)
            return enc
        except UnicodeDecodeError as error:
            if error.start >= len(chunk) - 4:
                try:
                    chunk[:error.start].decode(enc)
                    return enc
                except UnicodeDecodeError:
                    pass
            continue
    raise ValueError("Не удалось определить кодировку")

CANDIDATES = [";", ",", "\t", "|"]

def detect_delimiter(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            header = line
            break
    else:
        return ","

    counts = {d: _count_outside_quotes(header, d) for d in CANDIDATES}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _count_outside_quotes(line: str, char: str) -> int:
    in_quotes = False
    count = 0
    for symbol in line:
        if symbol == '"':
            in_quotes = not in_quotes
        elif symbol == char and not in_quotes:
            count += 1
    return count

def read_csv_rows(path: Path):
    encoding = detect_encoding(path)

    delimiter = ","
    with open(path, encoding=encoding, newline="") as f:
        for line in f:
            if line.strip():
                delimiter = detect_delimiter(line)
                break

    with open(path, encoding=encoding, newline="") as f:
        reader = csv.reader(f, delimiter=delimiter)
        for row in reader:
            row_number = reader.line_num
            cells = [cell.strip() for cell in row]
            if not any(cells):
                continue

            yield row_number, cells

def cell_to_str(cell) -> str:
    if cell is None:
        return ""

    if isinstance(cell, (datetime, date)):
        return cell.strftime("%d.%m.%Y")
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))

    return str(cell).strip()

def read_xlsx_rows(path: Path):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        width = None
        for row_number, row in enumerate(ws.iter_rows(values_only=True), start=1):
            cells = [cell_to_str(value) for value in row]
            if not any(cells):
                continue
            if width is None:
                width = len(cells)
                while width and not cells[width - 1]:
                    width -= 1
            elif len(cells) < width:
                cells += [""] * (width - len(cells))

            yield row_number, cells
    finally:
        wb.close()

def read_rows(path: Path) -> Iterator[tuple[int, list[str]]]:
    readers = {
        ".csv": read_csv_rows,
        ".xlsx": read_xlsx_rows,
    }
    reader = readers.get(path.suffix.lower())
    if reader is None:
        raise ValueError(f"Неподдерживаемый формат файла: {path.suffix!r}")

    return reader(path)
