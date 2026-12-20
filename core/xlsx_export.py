"""Pure-Python OOXML (.xlsx) workbook generator with RTL Arabic support."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote
from xml.sax.saxutils import escape

from django.http import HttpResponse


def _col_letter(col_idx: int) -> str:
    """Convert 1-based column index to Excel column letters (1 -> A, 27 -> AA)."""
    letters = []
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _sanitize_sheet_title(title: str, idx: int) -> str:
    bad_chars = set(r'[]:*?/\\')
    cleaned = "".join("_" if ch in bad_chars else ch for ch in (title or f"Sheet{idx}")).strip()
    return (cleaned or f"Sheet{idx}")[:31]


def _render_cell_xml(ref: str, value, style_idx: int = 0) -> str:
    style_attr = f' s="{style_idx}"' if style_idx else ""
    if value is None or value == "":
        return f'<c r="{ref}"{style_attr}/>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"{style_attr}><v>{1 if value else 0}</v></c>'
    if isinstance(value, (int, float, Decimal)):
        num_str = str(value)
        if num_str.lower() in ("nan", "inf", "-inf"):
            num_str = "0"
        return f'<c r="{ref}" t="n"{style_attr}><v>{num_str}</v></c>'
    if isinstance(value, datetime):
        text = value.strftime("%Y-%m-%d %H:%M")
    elif isinstance(value, date):
        text = value.strftime("%Y-%m-%d")
    else:
        text = str(value)
    return f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _render_sheet_xml(headers: list[str], rows: list[list]) -> str:
    col_widths = [max(len(str(h or "")), 10) for h in headers]
    for row in rows[:500]:
        for idx, val in enumerate(row):
            if idx < len(col_widths):
                col_widths[idx] = min(48, max(col_widths[idx], len(str(val or "")) + 2))

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w + 4}" customWidth="1"/>'
        for i, w in enumerate(col_widths)
    )

    row_xml_parts = []
    if headers:
        hdr_cells = "".join(
            _render_cell_xml(f"{_col_letter(c_idx + 1)}1", h, style_idx=1)
            for c_idx, h in enumerate(headers)
        )
        row_xml_parts.append(f'<row r="1" ht="24" customHeight="1">{hdr_cells}</row>')

    start_row = 2 if headers else 1
    for r_offset, row in enumerate(rows):
        r_num = start_row + r_offset
        cells = "".join(
            _render_cell_xml(f"{_col_letter(c_idx + 1)}{r_num}", val)
            for c_idx, val in enumerate(row)
        )
        row_xml_parts.append(f'<row r="{r_num}">{cells}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0" rightToLeft="1"/></sheetViews>'
        '<sheetFormatPr defaultRowHeight="18"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
        '</worksheet>'
    )


def build_xlsx_bytes(sheets: list[tuple[str, list[str], list[list]]]) -> bytes:
    """Build an in-memory .xlsx archive from [(sheet_title, headers, rows), ...]."""
    safe_sheets = [
        (_sanitize_sheet_title(title, idx + 1), headers, rows)
        for idx, (title, headers, rows) in enumerate(sheets)
    ]
    if not safe_sheets:
        safe_sheets = [("Data", ["Message"], [["No data"]])]

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(safe_sheets))
        )
        + '</Types>'
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )

    wb_sheets = "".join(
        f'<sheet name="{escape(title)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
        for i, (title, _, _) in enumerate(safe_sheets)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{wb_sheets}</sheets>'
        '</workbook>'
    )

    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(safe_sheets))
        )
        + f'<Relationship Id="rId{len(safe_sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + '</Relationships>'
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Arial"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF0B3646"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFCBD5E1"/></left><right style="thin"><color rgb="FFCBD5E1"/></right><top style="thin"><color rgb="FFCBD5E1"/></top><bottom style="thin"><color rgb="FFCBD5E1"/></bottom></border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"><alignment horizontal="center" vertical="center"/></xf>'
        '</cellXfs>'
        '</styleSheet>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        for i, (_, headers, rows) in enumerate(safe_sheets):
            zf.writestr(
                f"xl/worksheets/sheet{i + 1}.xml",
                _render_sheet_xml(headers, rows).encode("utf-8"),
            )
    return buf.getvalue()


def build_xlsx_response(filename: str, sheets: list[tuple[str, list[str], list[list]]]) -> HttpResponse:
    """Return a downloadable Django HttpResponse containing an .xlsx workbook."""
    data = build_xlsx_bytes(sheets)
    safe_name = filename if filename.lower().endswith(".xlsx") else f"{filename}.xlsx"
    response = HttpResponse(
        data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f"attachment; filename=\"export.xlsx\"; filename*=UTF-8''{quote(safe_name)}"
    return response
