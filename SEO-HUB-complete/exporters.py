"""
exporters.py

Turn the final Markdown report into the four download formats.

.md    passthrough
.docx  python-docx, headings and tables preserved
.xlsx  openpyxl, every Markdown table becomes its own sheet
.pdf   markdown -> HTML -> xhtml2pdf, with fallbacks so the button is never dead

Nothing here talks to Claude or to Google. It only formats text, which keeps it
testable on its own.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime


# ------------------------------------------------------------------ parsing

def parse_markdown(md: str) -> list[dict]:
    """Flatten Markdown into ordered blocks: heading, paragraph, bullet, table, code."""
    blocks: list[dict] = []
    lines = (md or "").replace("\r\n", "\n").split("\n")
    i = 0
    para: list[str] = []
    bullets: list[str] = []

    def flush():
        nonlocal para, bullets
        if para:
            blocks.append({"kind": "paragraph", "text": " ".join(para).strip()})
            para = []
        if bullets:
            blocks.append({"kind": "bullet", "items": bullets[:]})
            bullets = []

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush()
            i += 1
            code: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            blocks.append({"kind": "code", "text": "\n".join(code)})
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            flush()
            blocks.append({"kind": "heading", "level": len(m.group(1)),
                           "text": clean_inline(m.group(2))})
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and \
                re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush()
            header = split_row(stripped)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i].strip()))
                i += 1
            width = max([len(header)] + [len(r) for r in rows])
            header += [""] * (width - len(header))
            rows = [r + [""] * (width - len(r)) for r in rows]
            blocks.append({"kind": "table", "header": header, "rows": rows})
            continue

        m = re.match(r"^[-*+]\s+(.*)$", stripped) or re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if m:
            if para:
                blocks.append({"kind": "paragraph", "text": " ".join(para).strip()})
                para = []
            bullets.append(clean_inline(m.group(1)))
            i += 1
            continue

        if not stripped or stripped == "---":
            flush()
            i += 1
            continue

        if bullets:
            flush()
        para.append(clean_inline(stripped))
        i += 1

    flush()
    return blocks


def split_row(row: str) -> list[str]:
    return [clean_inline(c.strip()) for c in row.strip().strip("|").split("|")]


def clean_inline(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"_([^_]+)_", r"\1", text)
    return text.replace("`", "").strip()


def safe_sheet_name(name: str, used: set[str]) -> str:
    name = re.sub(r"[\[\]:*?/\\]", " ", name).strip() or "Sheet"
    name = name[:28]
    base, n = name, 2
    while name.lower() in used:
        name = f"{base[:26]}_{n}"
        n += 1
    used.add(name.lower())
    return name


# -------------------------------------------------------------------- DOCX

def to_docx(md: str, title: str, meta: dict) -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)

    doc.add_heading(title, level=0)
    p = doc.add_paragraph()
    run = p.add_run(" | ".join(f"{k}: {v}" for k, v in meta.items()))
    run.font.size = Pt(8.5)
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    for block in parse_markdown(md):
        kind = block["kind"]
        if kind == "heading":
            doc.add_heading(block["text"], level=min(block["level"], 4))
        elif kind == "paragraph":
            doc.add_paragraph(block["text"])
        elif kind == "bullet":
            for item in block["items"]:
                doc.add_paragraph(item, style="List Bullet")
        elif kind == "code":
            run = doc.add_paragraph().add_run(block["text"])
            run.font.name = "Consolas"
            run.font.size = Pt(8.5)
        elif kind == "table":
            header, rows = block["header"], block["rows"]
            table = doc.add_table(rows=1, cols=len(header))
            table.style = "Light Grid Accent 1"
            cells = table.rows[0].cells
            for idx, cell in enumerate(header):
                cells[idx].text = cell
                for pr in cells[idx].paragraphs:
                    for r in pr.runs:
                        r.bold = True
            for row in rows:
                rc = table.add_row().cells
                for idx, cell in enumerate(row):
                    rc[idx].text = cell
            doc.add_paragraph()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# -------------------------------------------------------------------- XLSX

def to_xlsx(md: str, title: str, meta: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    used: set[str] = set()
    head_fill = PatternFill("solid", fgColor="1F3864")
    head_font = Font(color="FFFFFF", bold=True, size=10)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    blocks = parse_markdown(md)

    ws = wb.active
    ws.title = safe_sheet_name("Report", used)
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = " | ".join(f"{k}: {v}" for k, v in meta.items())
    ws["A2"].font = Font(size=9, color="666666")
    row = 4
    for block in blocks:
        kind = block["kind"]
        if kind == "heading":
            ws.cell(row=row, column=1, value=block["text"]).font = Font(
                bold=True, size=max(9, 14 - block["level"]))
        elif kind == "paragraph":
            ws.cell(row=row, column=1, value=block["text"]).alignment = wrap
        elif kind == "bullet":
            for item in block["items"]:
                ws.cell(row=row, column=1, value=f"- {item}").alignment = wrap
                row += 1
            continue
        elif kind == "code":
            c = ws.cell(row=row, column=1, value=block["text"])
            c.font = Font(name="Consolas", size=9)
            c.alignment = wrap
        elif kind == "table":
            ws.cell(row=row, column=1, value="[table exported to its own sheet]")
        row += 1
    ws.column_dimensions["A"].width = 120

    last_heading, n = "Table", 0
    for block in blocks:
        if block["kind"] == "heading":
            last_heading = block["text"]
        elif block["kind"] == "table":
            n += 1
            tws = wb.create_sheet(safe_sheet_name(f"{n}. {last_heading}", used))
            tws.append(block["header"])
            for cidx in range(1, len(block["header"]) + 1):
                cell = tws.cell(row=1, column=cidx)
                cell.fill, cell.font, cell.border = head_fill, head_font, border
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            for r in block["rows"]:
                tws.append(r)
            for cidx in range(1, len(block["header"]) + 1):
                longest = max([len(str(block["header"][cidx - 1]))] +
                              [len(str(r[cidx - 1])) for r in block["rows"]] or [10])
                tws.column_dimensions[get_column_letter(cidx)].width = min(max(14, longest + 2), 60)
                for rr in range(2, len(block["rows"]) + 2):
                    tws.cell(row=rr, column=cidx).alignment = wrap
                    tws.cell(row=rr, column=cidx).border = border
            tws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------- PDF

CSS = """
@page { size: A4; margin: 1.6cm 1.4cm; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 9.5pt; color: #1a1a1a; }
h1 { font-size: 18pt; color: #1F3864; border-bottom: 2px solid #1F3864; padding-bottom: 4pt; }
h2 { font-size: 13pt; color: #1F3864; margin-top: 14pt; }
h3 { font-size: 11pt; color: #333; margin-top: 10pt; }
.meta { font-size: 8pt; color: #666; margin-bottom: 14pt; }
table { width: 100%; border-collapse: collapse; margin: 8pt 0; font-size: 8pt; }
th { background: #1F3864; color: #fff; padding: 4pt; text-align: left; }
td { border: 0.5pt solid #bfbfbf; padding: 4pt; vertical-align: top; }
li { margin-bottom: 2pt; }
pre { background: #f4f4f4; padding: 6pt; font-family: Courier; font-size: 8pt; }
"""


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def markdown_to_html(md: str, title: str, meta: dict) -> str:
    parts = [f"<h1>{_esc(title)}</h1>",
             f"<div class='meta'>{_esc(' | '.join(f'{k}: {v}' for k, v in meta.items()))}</div>"]
    for block in parse_markdown(md):
        kind = block["kind"]
        if kind == "heading":
            lvl = min(block["level"] + 1, 6)
            parts.append(f"<h{lvl}>{_esc(block['text'])}</h{lvl}>")
        elif kind == "paragraph":
            parts.append(f"<p>{_esc(block['text'])}</p>")
        elif kind == "bullet":
            parts.append("<ul>" + "".join(f"<li>{_esc(i)}</li>" for i in block["items"]) + "</ul>")
        elif kind == "code":
            parts.append(f"<pre>{_esc(block['text'])}</pre>")
        elif kind == "table":
            head = "".join(f"<th>{_esc(c)}</th>" for c in block["header"])
            body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>"
                           for row in block["rows"])
            parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    return (f"<html><head><meta charset='utf-8'><style>{CSS}</style></head>"
            f"<body>{''.join(parts)}</body></html>")


def to_pdf(md: str, title: str, meta: dict) -> bytes:
    html = markdown_to_html(md, title, meta)

    try:
        from xhtml2pdf import pisa
        buf = io.BytesIO()
        if not pisa.CreatePDF(io.StringIO(html), dest=buf, encoding="utf-8").err:
            return buf.getvalue()
    except Exception:  # noqa: BLE001
        pass

    try:
        from weasyprint import HTML
        return HTML(string=html).write_pdf()
    except Exception:  # noqa: BLE001
        pass

    from fpdf import FPDF
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(0, 8, title)
    pdf.set_font("Helvetica", size=9)
    for block in parse_markdown(md):
        text = block.get("text") or "\n".join(block.get("items", [])) or ""
        if block["kind"] == "table":
            text = "\n".join(" | ".join(r) for r in [block["header"]] + block["rows"])
        if text:
            pdf.multi_cell(0, 5, text.encode("latin-1", "replace").decode("latin-1"))
            pdf.ln(2)
    return bytes(pdf.output())


# --------------------------------------------------------------------- ZIP

def build_bundle(reports: list[dict]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rep in reports:
            base, md = rep["name"], rep["md"]
            title, meta = rep["title"], rep["meta"]
            z.writestr(f"{base}/{base}.md", md)
            z.writestr(f"{base}/{base}.docx", to_docx(md, title, meta))
            z.writestr(f"{base}/{base}.xlsx", to_xlsx(md, title, meta))
            z.writestr(f"{base}/{base}.pdf", to_pdf(md, title, meta))
        z.writestr("MANIFEST.txt",
                   f"Generated {datetime.now():%Y-%m-%d %H:%M}\n" +
                   "\n".join(r["name"] for r in reports))
    return buf.getvalue()
