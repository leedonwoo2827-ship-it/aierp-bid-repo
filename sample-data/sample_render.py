"""가상 문서 렌더러 — 같은 내용(블록 목록)을 docx / 디지털 PDF / 스캔본(PDF·이미지)으로 낸다.

블록 형식 (튜플):
  ("cover", [줄, ...])            표지 (가운데, 다음 쪽으로 넘어감)
  ("h1", 글) / ("h2", 글)         제목
  ("p", 글)                       문단
  ("bullets", [글, ...])          글머리표
  ("table", [머리], [[행], ...])  표
  ("kv", [(항목, 값), ...])       2열 표
  ("pagebreak",)

스캔본은 원문 텍스트(쪽별)를 함께 돌려준다 → OCR 정확도 측정용.
"""
from __future__ import annotations

import io
import os
import random
from dataclasses import dataclass, field

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = r"C:\Windows\Fonts\malgun.ttf"
FONT_B = r"C:\Windows\Fonts\malgunbd.ttf"
PAGE_W, PAGE_H = 595.0, 842.0  # A4, pt
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 62.0, 70.0, 70.0
SIZES = {"cover_title": 20, "cover": 13, "h1": 14.5, "h2": 12, "p": 10.5, "table": 9.2, "footer": 8.5}

_measure_cache: dict = {}


def _mfont(bold: bool) -> ImageFont.FreeTypeFont:
    key = bold
    if key not in _measure_cache:
        _measure_cache[key] = ImageFont.truetype(FONT_B if bold else FONT, 100)
    return _measure_cache[key]


def text_width(s: str, size: float, bold: bool = False) -> float:
    return _mfont(bold).getlength(s) * size / 100.0


def wrap(s: str, size: float, width: float, bold: bool = False) -> list[str]:
    """어절 단위 줄바꿈. 한 어절이 너무 길면 글자 단위로 자른다."""
    lines, cur = [], ""
    for word in s.split(" "):
        cand = (cur + " " + word) if cur else word
        if text_width(cand, size, bold) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        cur = ""
        while text_width(word, size, bold) > width:  # 긴 어절 자르기
            cut = len(word)
            while cut > 1 and text_width(word[:cut], size, bold) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


# ---------------------------------------------------------------- 레이아웃

@dataclass
class Page:
    ops: list = field(default_factory=list)   # ("t", x, y, text, size, bold) / ("l", x1, y1, x2, y2)
    lines: list = field(default_factory=list)  # 원문 텍스트 줄 (읽는 순서)


def layout(blocks: list, header: str = "", footer: bool = True) -> list[Page]:
    pages: list[Page] = []
    width = PAGE_W - 2 * MARGIN_X
    st = {"y": 0.0}

    def new_page():
        pages.append(Page())
        st["y"] = MARGIN_TOP
        if header and len(pages) > 1:
            pg = pages[-1]
            pg.ops.append(("t", MARGIN_X, MARGIN_TOP - 26, header, SIZES["footer"], False))
            pg.ops.append(("l", MARGIN_X, MARGIN_TOP - 20, PAGE_W - MARGIN_X, MARGIN_TOP - 20))
            pg.lines.append(header)

    def need(h: float):
        if not pages or st["y"] + h > PAGE_H - MARGIN_BOTTOM:
            new_page()

    def put(text: str, size: float, bold=False, indent=0.0, center=False, gap_after=0.0):
        lh = size * 1.62
        for ln in wrap(text, size, width - indent, bold):
            need(lh)
            x = MARGIN_X + indent
            if center:
                x = (PAGE_W - text_width(ln, size, bold)) / 2
            st["y"] += lh
            pages[-1].ops.append(("t", x, st["y"] - size * 0.35, ln, size, bold))
            pages[-1].lines.append(ln)
        st["y"] += gap_after

    for b in blocks:
        kind = b[0]
        if kind == "pagebreak":
            new_page()
        elif kind == "cover":
            new_page()
            st["y"] = PAGE_H * 0.28
            for i, ln in enumerate(b[1]):
                size = SIZES["cover_title"] if i == 0 else SIZES["cover"]
                put(ln, size, bold=(i == 0), center=True, gap_after=size * (1.4 if i == 0 else 0.6))
            new_page()
        elif kind == "h1":
            need(SIZES["h1"] * 4)
            st["y"] += SIZES["h1"] * 0.6
            put(b[1], SIZES["h1"], bold=True, gap_after=4)
            pages[-1].ops.append(("l", MARGIN_X, st["y"], PAGE_W - MARGIN_X, st["y"]))
            st["y"] += 6
        elif kind == "h2":
            need(SIZES["h2"] * 3)
            st["y"] += SIZES["h2"] * 0.4
            put(b[1], SIZES["h2"], bold=True, gap_after=2)
        elif kind == "p":
            put(b[1], SIZES["p"], gap_after=SIZES["p"] * 0.7)
        elif kind == "bullets":
            for it in b[1]:
                put("· " + it, SIZES["p"], indent=8)
            st["y"] += SIZES["p"] * 0.6
        elif kind in ("table", "kv"):
            if kind == "kv":
                head, rows = None, [[k, v] for k, v in b[1]]
                colw = [0.28, 0.72]
            else:
                head, rows = b[1], b[2]
                colw = b[3] if len(b) > 3 else None
            _table(pages, st, head, rows, colw, need, width)
            st["y"] += SIZES["p"] * 0.8
    if footer:
        for i, pg in enumerate(pages, 1):
            s = f"- {i} -"
            pg.ops.append(("t", (PAGE_W - text_width(s, SIZES["footer"])) / 2, PAGE_H - 40, s, SIZES["footer"], False))
            pg.lines.append(s)
    return pages


def _table(pages, st, head, rows, colw, need, width):
    size = SIZES["table"]
    ncol = len(head or rows[0])
    if not colw:
        # 열 너비: 내용 길이 비례 (최소 0.08)
        lens = [max(text_width(str(r[i]), size) for r in ([head] if head else []) + rows) + 10 for i in range(ncol)]
        tot = sum(lens)
        colw = [max(0.08, x / tot) for x in lens]
    s = sum(colw)
    colw = [w / s * width for w in colw]
    pad, lh = 4.0, size * 1.5

    def row_out(cells, bold):
        wrapped = [wrap(str(c), size, colw[i] - 2 * pad, bold) for i, c in enumerate(cells)]
        h = max(len(w) for w in wrapped) * lh + 2 * pad
        need(h)
        pg, y0 = pages[-1], st["y"]
        x = MARGIN_X
        for i, w in enumerate(wrapped):
            for k, ln in enumerate(w):
                pg.ops.append(("t", x + pad, y0 + pad + (k + 1) * lh - size * 0.4, ln, size, bold))
            x += colw[i]
        # 읽는 순서: 행 단위로 셀을 띄어쓰기로 잇는다
        pg.lines.append(" ".join(" ".join(w) for w in wrapped))
        x = MARGIN_X
        pg.ops.append(("l", MARGIN_X, y0, MARGIN_X + width, y0))
        pg.ops.append(("l", MARGIN_X, y0 + h, MARGIN_X + width, y0 + h))
        for i in range(ncol + 1):
            pg.ops.append(("l", x, y0, x, y0 + h))
            if i < ncol:
                x += colw[i]
        st["y"] = y0 + h

    if head:
        row_out(head, True)
    for r in rows:
        row_out(r, False)


def page_texts(pages: list[Page]) -> list[str]:
    return ["\n".join(p.lines) for p in pages]


# ---------------------------------------------------------------- 디지털 PDF

def to_pdf(blocks: list, path: str, header: str = "", meta: dict | None = None) -> int:
    pages = layout(blocks, header)
    doc = pymupdf.open()
    for pg in pages:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_font(fontname="mg", fontfile=FONT)
        page.insert_font(fontname="mgb", fontfile=FONT_B)
        for op in pg.ops:
            if op[0] == "t":
                _, x, y, t, size, bold = op
                page.insert_text((x, y), t, fontname="mgb" if bold else "mg", fontsize=size)
            else:
                _, x1, y1, x2, y2 = op
                page.draw_line((x1, y1), (x2, y2), color=(0.35, 0.35, 0.35), width=0.6)
    if meta:
        doc.set_metadata({k: v for k, v in meta.items() if v})
    doc.subset_fonts()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc.save(path, garbage=3, deflate=True)
    return len(pages)


# ---------------------------------------------------------------- 스캔본

def _render_page_image(pg: Page, dpi: int) -> Image.Image:
    sc = dpi / 72.0
    img = Image.new("L", (int(PAGE_W * sc), int(PAGE_H * sc)), 255)
    d = ImageDraw.Draw(img)
    fonts: dict = {}
    for op in pg.ops:
        if op[0] == "t":
            _, x, y, t, size, bold = op
            key = (round(size * sc), bold)
            if key not in fonts:
                fonts[key] = ImageFont.truetype(FONT_B if bold else FONT, key[0])
            d.text((x * sc, y * sc), t, font=fonts[key], fill=20, anchor="ls")
        else:
            _, x1, y1, x2, y2 = op
            d.line((x1 * sc, y1 * sc, x2 * sc, y2 * sc), fill=90, width=max(1, int(sc * 0.6)))
    return img


def _scan_effect(img: Image.Image, rng: random.Random, skew: float, blur: float, dpi: int) -> Image.Image:
    """종이 스캔 흉내: 바탕 톤·잡티·기울임·흐림."""
    w, h = img.size
    tone = rng.randint(232, 248)
    # 글자는 그대로, 흰 바탕만 종이 톤으로
    img = img.point(lambda v: min(v, tone) if v > 200 else v)
    # 잡티(점) — 해상도에 비례
    d = ImageDraw.Draw(img)
    for _ in range(int(w * h / 9000)):
        x, y = rng.randrange(w), rng.randrange(h)
        g = rng.randint(150, 215)
        d.point((x, y), fill=g)
    if skew:
        img = img.rotate(skew, resample=Image.BICUBIC, expand=False, fillcolor=tone)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur * dpi / 200.0))
    return img


def to_scan(blocks: list, path: str, dpi: int, skew: float, blur: float, seed: int,
            header: str = "", fmt: str = "pdf", quality: int = 72) -> list[str]:
    """스캔본을 만든다. fmt='pdf'면 이미지 PDF(텍스트층 없음), 'jpg'/'png'면 첫 쪽만 이미지 파일.
    반환: 쪽별 원문 텍스트."""
    rng = random.Random(seed)
    pages = layout(blocks, header)
    if fmt != "pdf":
        pages = pages[:1]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc = pymupdf.open() if fmt == "pdf" else None
    for i, pg in enumerate(pages):
        img = _render_page_image(pg, dpi)
        # 쪽마다 기울임이 조금씩 다르다
        img = _scan_effect(img, rng, skew + rng.uniform(-0.3, 0.3) if skew else 0.0, blur, dpi)
        if fmt == "pdf":
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality, dpi=(dpi, dpi))
            page = doc.new_page(width=PAGE_W, height=PAGE_H)
            page.insert_image(page.rect, stream=buf.getvalue())
        elif fmt == "jpg":
            img.save(path, "JPEG", quality=quality, dpi=(dpi, dpi))
        else:
            img.save(path, "PNG", dpi=(dpi, dpi), optimize=True)
    if doc is not None:
        doc.save(path, garbage=3, deflate=True)
    return page_texts(pages)


# ---------------------------------------------------------------- docx

def to_docx(blocks: list, path: str, meta: dict | None = None) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()

    def ko_font(style_or_run, size=None, bold=None):
        f = style_or_run.font
        f.name = "맑은 고딕"
        rpr = style_or_run.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), "맑은 고딕")
        if size:
            f.size = Pt(size)
        if bold is not None:
            f.bold = bold

    for name, size in (("Normal", 10.5), ("Heading 1", 15), ("Heading 2", 12.5), ("Title", 22)):
        ko_font(doc.styles[name], size)
    for name in ("Heading 1", "Heading 2", "Title"):
        doc.styles[name].font.color.rgb = None

    def add_table(head, rows):
        ncol = len(head or rows[0])
        t = doc.add_table(rows=0, cols=ncol)
        t.style = "Table Grid"
        for r, bold in ([(head, True)] if head else []) + [(x, False) for x in rows]:
            cells = t.add_row().cells
            for i, v in enumerate(r):
                cells[i].text = ""
                run = cells[i].paragraphs[0].add_run(str(v))
                ko_font(run, 9.5, bold)
        doc.add_paragraph()

    for b in blocks:
        kind = b[0]
        if kind == "cover":
            for _ in range(6):
                doc.add_paragraph()
            for i, ln in enumerate(b[1]):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run(ln)
                ko_font(run, 22 if i == 0 else 13, i == 0)
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif kind == "h1":
            doc.add_heading(b[1], level=1)
        elif kind == "h2":
            doc.add_heading(b[1], level=2)
        elif kind == "p":
            doc.add_paragraph(b[1])
        elif kind == "bullets":
            for it in b[1]:
                doc.add_paragraph(it, style="List Bullet")
        elif kind == "table":
            add_table(b[1], b[2])
        elif kind == "kv":
            add_table(None, [[k, v] for k, v in b[1]])
        elif kind == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    if meta:
        cp = doc.core_properties
        cp.author = meta.get("author", "")
        cp.title = meta.get("title", "")
        if meta.get("created"):
            cp.created = meta["created"]
            cp.modified = meta["created"]
            cp.last_modified_by = meta.get("author", "")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc.save(path)
