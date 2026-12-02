"""글자 읽기(OCR) — Windows 내장 OCR(Windows.Media.Ocr, 한국어).

엔진을 바꿔 끼우려면 ocr_image()만 바꾸면 된다 (Tesseract·상용 OCR 등).
신뢰도: Windows OCR은 신뢰도 값을 주지 않는다. 그래서 '읽은 어절 중 디지털 문서 어휘에 있는 비율'을
추정 신뢰도로 쓴다 (index.vocab_ratio). 여기서는 글자만 돌려준다.
"""
from __future__ import annotations

import asyncio
import io

from PIL import Image

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        lang = Language("ko")
        if not OcrEngine.is_language_supported(lang):
            raise RuntimeError("Windows 한국어 OCR이 설치되어 있지 않습니다. 설정 > 시간 및 언어 > 언어에서 한국어 '광학 문자 인식'을 설치하세요.")
        _engine = OcrEngine.try_create_from_language(lang)
    return _engine


def max_dimension() -> int:
    from winrt.windows.media.ocr import OcrEngine
    return int(OcrEngine.max_image_dimension)


async def _recognize(img: Image.Image) -> list[str]:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    img = img.convert("RGBA")
    w, h = img.size
    writer = DataWriter()
    writer.write_bytes(img.tobytes("raw", "BGRA"))
    buf = writer.detach_buffer()
    bmp = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
    res = await _get_engine().recognize_async(bmp)
    return [ln.text for ln in res.lines]


def ocr_image(img: Image.Image | bytes) -> str:
    """이미지 한 장 → 글자(줄바꿈으로 구분). 엔진 한계보다 크면 줄여서 읽는다."""
    if isinstance(img, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img))
    lim = max_dimension()
    if max(img.size) > lim:
        s = lim / max(img.size)
        img = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
    return "\n".join(asyncio.run(_recognize(img)))
