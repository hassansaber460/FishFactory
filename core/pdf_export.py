"""Arabic RTL HTML-to-PDF exporter using headless Chrome with a pure-Python PDF fallback."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from html import escape

from django.http import HttpResponse
from django.utils import timezone


def _find_chrome_binary() -> str | None:
    for candidate in (
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def _build_minimal_pdf_fallback(title: str, lines: list[str]) -> bytes:
    """Minimal valid %PDF-1.4 fallback when headless Chrome is unavailable."""
    safe_lines = [title[:80]] + [ln[:95] for ln in lines[:40]]
    text_ops = ["BT", "/F1 11 Tf", "40 760 Td", "14 TL"]
    for idx, ln in enumerate(safe_lines):
        ascii_ln = ln.encode("ascii", "replace").decode("ascii").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            text_ops.append(f"({ascii_ln}) Tj")
        else:
            text_ops.append(f"T* ({ascii_ln}) Tj")
    text_ops.append("ET")
    stream = "\n".join(text_ops).encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def render_tables_to_pdf_bytes(
    title: str,
    subtitle: str,
    sections: list[tuple[str, list[str], list[list]]],
) -> bytes:
    """Render one or more titled tables into a genuine Arabic RTL PDF document."""
    now_str = timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M")

    sections_html: list[str] = []
    fallback_lines: list[str] = [subtitle]
    for sec_title, headers, rows in sections:
        fallback_lines.append(f"--- {sec_title} ({len(rows)} rows) ---")
        ths = "".join(f"<th>{escape(str(h))}</th>" for h in headers)
        trs = []
        for row in rows[:500]:
            tds = "".join(f"<td>{escape(str('' if v is None else v))}</td>" for v in row)
            trs.append(f"<tr>{tds}</tr>")
        if not trs:
            trs.append(f'<tr><td colspan="{max(1, len(headers))}" style="text-align:center;color:#64748b;">لا توجد بيانات</td></tr>')
        sections_html.append(
            f"""
            <section class="sec">
              <h2>{escape(sec_title)} <span class="cnt">({len(rows)})</span></h2>
              <table>
                <thead><tr>{ths}</tr></thead>
                <tbody>{''.join(trs)}</tbody>
              </table>
            </section>
            """
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<title>{escape(title)}</title>
<style>
  @page {{ size: A4 landscape; margin: 12mm; }}
  body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; color: #0f172a; font-size: 11px; margin: 0; }}
  .hdr {{ border-bottom: 2px solid #0f766e; padding-bottom: 8px; margin-bottom: 14px; display: flex; justify-content: space-between; align-items: flex-end; }}
  .hdr h1 {{ margin: 0; font-size: 18px; color: #0f766e; }}
  .hdr .sub {{ color: #475569; font-size: 11px; margin-top: 3px; }}
  .hdr .meta {{ color: #64748b; font-size: 10px; text-align: left; }}
  .sec {{ margin-bottom: 16px; page-break-inside: auto; }}
  .sec h2 {{ font-size: 13px; color: #115e59; margin: 0 0 6px 0; border-right: 4px solid #0f766e; padding-right: 8px; }}
  .cnt {{ color: #64748b; font-weight: normal; font-size: 11px; }}
  table {{ width: 100%; border-collapse: collapse; table-layout: auto; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px 6px; text-align: right; word-break: break-word; }}
  thead th {{ background: #0f766e; color: #ffffff; font-weight: bold; }}
  tbody tr:nth-child(even) {{ background: #f8fafc; }}
</style>
</head>
<body>
  <div class="hdr">
    <div>
      <h1>ربوع الوطن — {escape(title)}</h1>
      <div class="sub">{escape(subtitle)}</div>
    </div>
    <div class="meta">تاريخ الإصدار: {escape(now_str)}</div>
  </div>
  {''.join(sections_html)}
</body>
</html>"""

    chrome_bin = _find_chrome_binary()
    if chrome_bin:
        with tempfile.TemporaryDirectory() as tmpdir:
            html_path = os.path.join(tmpdir, "report.html")
            pdf_path = os.path.join(tmpdir, "report.pdf")
            with open(html_path, "w", encoding="utf-8") as fh:
                fh.write(html_doc)
            try:
                subprocess.run(
                    [
                        chrome_bin,
                        "--headless",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        f"--print-to-pdf={pdf_path}",
                        "--no-pdf-header-footer",
                        html_path,
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
                if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0:
                    with open(pdf_path, "rb") as pf:
                        return pf.read()
            except Exception:
                pass

    return _build_minimal_pdf_fallback(title, fallback_lines)


def build_pdf_response(
    filename: str,
    title: str,
    subtitle: str,
    sections: list[tuple[str, list[str], list[list]]],
) -> HttpResponse:
    """Return an HttpResponse with a downloadable .pdf file."""
    pdf_bytes = render_tables_to_pdf_bytes(title, subtitle, sections)
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
