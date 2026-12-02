"""작은 마크다운 → 블록 → docx / HTML. (제안서 조립·위키 저장 공용)

지원: # ## ### 제목, 문단, - 목록, 1. 목록, | 표 |, **굵게**, {{자리표시}} 줄, 근거 표시 [DOC-0012 p.3]
"""
from __future__ import annotations

import html
import re

CITE = re.compile(r"\[(DOC-\d{4}) p\.(\d+)\]")


def parse(md: str) -> list:
    lines = md.replace("\r", "").split("\n")
    out, i = [], 0
    para: list[str] = []

    def flush():
        if para:
            out.append(("p", " ".join(x.strip() for x in para)))
            para.clear()

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            flush()
            i += 1
            continue
        m = re.match(r"^\{\{\s*(.+?)\s*\}\}$", s)
        if m:
            flush()
            out.append(("slot", m.group(1)))
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush()
            out.append((f"h{min(3, len(m.group(1)))}", m.group(2).strip()))
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush()
            row = lambda x: [c.strip() for c in x.strip().strip("|").split("|")]  # noqa: E731
            head = row(s)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(row(lines[i]))
                i += 1
            out.append(("table", head, rows))
            continue
        if re.match(r"^[-*]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]).strip())
                i += 1
            out.append(("ul", items))
            continue
        if re.match(r"^\d+[.)]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]).strip())
                i += 1
            out.append(("ol", items))
            continue
        para.append(s)
        i += 1
    flush()
    return out


def citations(md: str) -> list[tuple[str, int]]:
    return [(d, int(p)) for d, p in CITE.findall(md)]


# ---------------------------------------------------------------- HTML

def inline_html(s: str, cite_href=None) -> str:
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    if cite_href:
        s = CITE.sub(lambda m: f'<a class="cite" href="{cite_href(m.group(1), m.group(2))}">{m.group(1)} p.{m.group(2)}</a>', s)
    else:
        s = CITE.sub(lambda m: f'<span class="cite">{m.group(1)} p.{m.group(2)}</span>', s)
    return s


def to_html(blocks: list, cite_href=None) -> str:
    h = []
    for b in blocks:
        k = b[0]
        if k in ("h1", "h2", "h3"):
            h.append(f"<{k}>{inline_html(b[1], cite_href)}</{k}>")
        elif k == "p":
            h.append(f"<p>{inline_html(b[1], cite_href)}</p>")
        elif k in ("ul", "ol"):
            h.append(f"<{k}>" + "".join(f"<li>{inline_html(x, cite_href)}</li>" for x in b[1]) + f"</{k}>")
        elif k == "table":
            h.append("<table><thead><tr>" + "".join(f"<th>{inline_html(c)}</th>" for c in b[1]) + "</tr></thead><tbody>"
                     + "".join("<tr>" + "".join(f"<td>{inline_html(str(c), cite_href)}</td>" for c in r) + "</tr>" for r in b[2])
                     + "</tbody></table>")
    return "\n".join(h)


# ---------------------------------------------------------------- docx

def to_docx(blocks: list, path, cover: list[str] | None = None, slots: dict | None = None, author: str = "") -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    doc = Document()

    def ko(target, size=None, bold=None, color=None):
        f = target.font
        f.name = "맑은 고딕"
        rpr = target.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rf)
        rf.set(qn("w:eastAsia"), "맑은 고딕")
        if size:
            f.size = Pt(size)
        if bold is not None:
            f.bold = bold
        if color:
            f.color.rgb = RGBColor(*color)

    for name, size in (("Normal", 10.5), ("Heading 1", 15), ("Heading 2", 12.5), ("Heading 3", 11)):
        ko(doc.styles[name], size)
        if name != "Normal":
            doc.styles[name].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

    def runs(par, text, size=None):
        # **굵게**와 [DOC p.N] 근거 표시(회색 작은 글자)를 run으로 나눈다
        parts = re.split(r"(\*\*.+?\*\*|\[DOC-\d{4} p\.\d+\])", text)
        for part in parts:
            if not part:
                continue
            if part.startswith("**") and part.endswith("**"):
                ko(par.add_run(part[2:-2]), size, True)
            elif CITE.fullmatch(part):
                ko(par.add_run(part), 8, False, (0x2E, 0x6D, 0xA4))
            else:
                ko(par.add_run(part), size)

    def table(head, rows):
        t = doc.add_table(rows=0, cols=len(head))
        t.style = "Table Grid"
        for r, bold in [(head, True)] + [(x, False) for x in rows]:
            cells = t.add_row().cells
            for i, v in enumerate(r[: len(head)]):
                cells[i].text = ""
                p = cells[i].paragraphs[0]
                if bold:
                    ko(p.add_run(str(v)), 9.5, True)
                else:
                    runs(p, str(v), 9.5)
        doc.add_paragraph()

    if cover:
        for _ in range(7):
            doc.add_paragraph()
        for i, ln in enumerate(cover):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            ko(p.add_run(ln), 20 if i == 0 else 12, i == 0)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    slots = slots or {}
    for b in blocks:
        k = b[0]
        if k == "h1":
            doc.add_heading(b[1], level=1)
        elif k == "h2":
            doc.add_heading(b[1], level=2)
        elif k == "h3":
            doc.add_heading(b[1], level=3)
        elif k == "p":
            runs(doc.add_paragraph(), b[1])
        elif k in ("ul", "ol"):
            for x in b[1]:
                runs(doc.add_paragraph(style="List Bullet" if k == "ul" else "List Number"), x)
        elif k == "table":
            table(b[1], b[2])
        elif k == "slot":
            sub = slots.get(b[1])
            if sub:
                for sb in sub:
                    if sb[0] == "table":
                        table(sb[1], sb[2])
                    elif sb[0] == "p":
                        runs(doc.add_paragraph(), sb[1])
            else:
                runs(doc.add_paragraph(), f"[자리표시 '{b[1]}' 없음]")
        elif k == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    if author:
        doc.core_properties.author = author
    doc.save(path)
