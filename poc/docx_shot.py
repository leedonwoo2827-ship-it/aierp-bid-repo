"""제안서 초안 docx → (Word로) PDF → 쪽 이미지. 보고서 캡처 2용.

python poc/docx_shot.py output/제안서초안_….docx
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "poc" / "shots"


def main(src: str, pages=(0, 1, 2)):
    import win32com.client
    src_p = (ROOT / src).resolve()
    pdf = OUT / "_draft.pdf"
    OUT.mkdir(parents=True, exist_ok=True)
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    try:
        doc = word.Documents.Open(str(src_p), ReadOnly=True)
        doc.ExportAsFixedFormat(str(pdf), 17)  # wdExportFormatPDF
        doc.Close(False)
    finally:
        word.Quit()
    d = pymupdf.open(pdf)
    imgs = []
    for i in pages:
        if i < d.page_count:
            pix = d[i].get_pixmap(dpi=110)
            imgs.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    gap = 24
    w = sum(im.width for im in imgs) + gap * (len(imgs) + 1)
    h = max(im.height for im in imgs) + gap * 2
    canvas = Image.new("RGB", (w, h), (226, 229, 222))
    x = gap
    for im in imgs:
        canvas.paste(im, (x, gap))
        x += im.width + gap
    canvas.save(OUT / "2_draft_docx.png")
    print("2_draft_docx.png", d.page_count, "쪽")


if __name__ == "__main__":
    main(sys.argv[1])
