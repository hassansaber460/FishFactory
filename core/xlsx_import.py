"""Pure-Python OOXML (.xlsx) reader & parser with zero external dependencies."""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET


_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _col_index_from_ref(cell_ref: str) -> int:
    """Convert Excel cell ref like 'C12' to 0-based column index."""
    col = 0
    for ch in cell_ref:
        if ch.isalpha():
            col = col * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return max(0, col - 1)


def parse_xlsx_bytes(raw_bytes: bytes, *, max_rows_per_sheet: int = 5000) -> list[dict]:
    """Parse any .xlsx file bytes into a list of sheets: [{'name': str, 'rows': list[list[str]]}]."""
    if not raw_bytes or not raw_bytes.startswith(b"PK"):
        raise ValueError("الملف المرفوع ليس ملف Excel (.xlsx) صالحًا.")

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError("بنية ملف Excel غير مكتملة (xl/workbook.xml غير موجود).")

        # 1. Shared strings table (optional)
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{_NS_MAIN}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{_NS_MAIN}}}t")]
                shared_strings.append("".join(parts))

        # 2. Relationship map (rId -> target path)
        rid_to_target: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if target.startswith("/"):
                    target = target.lstrip("/")
                elif not target.startswith("xl/"):
                    target = f"xl/{target}"
                rid_to_target[rid] = target

        # 3. Workbook sheet list
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_specs: list[tuple[str, str]] = []
        for idx, sh in enumerate(wb_root.findall(f".//{{{_NS_MAIN}}}sheet"), start=1):
            sh_name = sh.attrib.get("name") or f"Sheet{idx}"
            rid = sh.attrib.get(f"{{{_NS_REL}}}id") or ""
            target = rid_to_target.get(rid) or f"xl/worksheets/sheet{idx}.xml"
            if target in names:
                sheet_specs.append((sh_name, target))

        if not sheet_specs:
            # Fallback to any worksheet xml files
            for n in sorted(names):
                if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"):
                    sheet_specs.append((n.rsplit("/", 1)[-1].replace(".xml", ""), n))

        # 4. Parse each worksheet
        parsed_sheets: list[dict] = []
        for sh_name, sh_path in sheet_specs:
            ws_root = ET.fromstring(zf.read(sh_path))
            rows_out: list[list[str]] = []
            max_cols = 0

            for row_el in ws_root.findall(f".//{{{_NS_MAIN}}}row"):
                if len(rows_out) >= max_rows_per_sheet:
                    break
                row_map: dict[int, str] = {}
                for c_el in row_el.findall(f"{{{_NS_MAIN}}}c"):
                    ref = c_el.attrib.get("r", "")
                    col_idx = _col_index_from_ref(ref) if ref else (max(row_map.keys()) + 1 if row_map else 0)
                    ctype = c_el.attrib.get("t", "")

                    val_str = ""
                    if ctype == "inlineStr":
                        is_el = c_el.find(f"{{{_NS_MAIN}}}is")
                        if is_el is not None:
                            val_str = "".join(t.text or "" for t in is_el.iter(f"{{{_NS_MAIN}}}t"))
                    else:
                        v_el = c_el.find(f"{{{_NS_MAIN}}}v")
                        raw_v = (v_el.text or "") if v_el is not None else ""
                        if ctype == "s":
                            try:
                                val_str = shared_strings[int(raw_v)]
                            except (ValueError, IndexError):
                                val_str = raw_v
                        elif ctype == "b":
                            val_str = "نعم" if raw_v == "1" else "لا"
                        else:
                            val_str = raw_v

                    row_map[col_idx] = val_str.strip()
                    if col_idx + 1 > max_cols:
                        max_cols = col_idx + 1

                if row_map:
                    row_list = [row_map.get(i, "") for i in range(max(row_map.keys()) + 1)]
                    if any(cell != "" for cell in row_list):
                        rows_out.append(row_list)

            # Normalize row lengths
            if max_cols > 0:
                rows_out = [r + [""] * (max_cols - len(r)) for r in rows_out]

            parsed_sheets.append({"name": sh_name, "rows": rows_out})

    return parsed_sheets
