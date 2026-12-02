"""수집 — inbox/ → 글자 추출(디지털/OCR) → 분류 → 마스킹 → 색인 → 문서대장.

- 원본은 inbox/에 그대로 둔다 (PoC). 같은 원본(해시)이 이미 있으면 등록하지 않고 '중복'으로 센다.
- PDF 텍스트층은 PyMuPDF, docx·xlsx·pptx·hwpx는 zip 안 XML에서 글자만 뽑는다.
- 텍스트층이 없는 PDF 쪽과 이미지는 ocr.py(Windows 내장 OCR)로 읽는다.
- 분류는 코드 규칙(키워드 사전 + 정규식 + 제안대장 사업명 대조). 애매하면 '검토필요'.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import re
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from core import store

from . import index as ix

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
IMG_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}
DOC_EXT = {".pdf", ".docx", ".xlsx", ".pptx", ".hwpx"} | IMG_EXT
VPAGE = 1500  # docx 등 쪽이 없는 문서의 '가상 쪽' 글자 수
OCR_LOW = 0.8

DOC_RULES = [  # (첫 쪽 앞부분, 공백 없앤 글자에 이 말이 있으면) → 문서종류
    ("기술평가결과", "평가결과"), ("평가결과통보", "평가결과"),
    ("수행실적증명서", "실적증명"), ("과업지시서", "과업지시서"), ("이력카드", "인력증빙"),
    ("결과보고서", "결과보고서"), ("제안요청서", "RFP"), ("기술제안서", "기술제안서"),
]
PTYPE_WORDS = [("LMS", "LMS구축"), ("플랫폼", "LMS구축"), ("시스템구축", "LMS구축"), ("K-디지털", "국비훈련"),
               ("훈련", "국비훈련"), ("콘텐츠", "콘텐츠개발"), ("위탁", "공공위탁"), ("연수사업", "ODA교육"),
               ("역량강화", "ODA교육"), ("직무교육", "기업교육"), ("과정", "기업교육")]


# ---------------------------------------------------------------- 추출

def _zip_text(path: Path) -> list[tuple[str, str]]:
    """docx/pptx/hwpx → [(문단, 스타일)]. 표의 행은 셀을 띄어 이어 한 문단으로."""
    z = zipfile.ZipFile(path)
    names = z.namelist()
    if path.suffix == ".docx":
        parts = ["word/document.xml"]
    elif path.suffix == ".pptx":
        parts = sorted([n for n in names if re.match(r"ppt/slides/slide\d+\.xml", n)],
                       key=lambda n: int(re.findall(r"\d+", n)[-1]))
    else:  # hwpx
        parts = sorted(n for n in names if re.match(r"Contents/section\d+\.xml", n))
    out = []
    for part in parts:
        root = ET.fromstring(z.read(part))
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            if tag == "tr":
                cells = []
                for tc in el:
                    if tc.tag.split("}")[-1] == "tc":
                        cells.append("".join(t.text or "" for t in tc.iter() if t.tag.split("}")[-1] in ("t",)).strip())
                out.append((" ".join(c for c in cells if c), "table"))
                for t in el.iter():  # 표 안 글자는 다시 세지 않도록 표시
                    t.set("_done", "1")
            elif tag == "p" and el.get("_done") != "1":
                style = ""
                for s in el.iter():
                    if s.tag.split("}")[-1] == "pStyle":
                        style = next(iter(s.attrib.values()), "")
                txt = "".join(t.text or "" for t in el.iter() if t.tag.split("}")[-1] == "t" and t.get("_done") != "1")
                if txt.strip():
                    out.append((txt.strip(), style))
        if path.suffix == ".pptx":
            out.append(("\f", "page"))
    return out


def _vpages(paras: list[str]) -> list[str]:
    pages, cur = [], ""
    for p in paras:
        if p == "\f":
            pages.append(cur.strip())
            cur = ""
            continue
        if len(cur) + len(p) > VPAGE and cur:
            pages.append(cur.strip())
            cur = ""
        cur += p + "\n"
    if cur.strip():
        pages.append(cur.strip())
    return pages or [""]


def _xlsx_pages(path: Path) -> list[str]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    pages = []
    for ws in wb.worksheets:
        lines = [" ".join(str(v) for v in r if v not in (None, "")) for r in ws.iter_rows(values_only=True)]
        pages.append("\n".join(x for x in lines if x))
    return pages


def _ocr(img_bytes: bytes) -> tuple[str, float]:
    from . import ocr
    t = time.time()
    txt = ocr.ocr_image(img_bytes)
    return txt, time.time() - t


CHAPTER = re.compile(r"^\s*([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ])\.\s*(.+)")


def extract(path: Path) -> dict:
    """→ {pages:[text], paras:[(page, chapter, text)], mode: 디지털/OCR, ocr_sec, ocr_pages}"""
    ext = path.suffix.lower()
    pages, paras, ocr_sec, ocr_pages = [], [], 0.0, 0
    if ext == ".pdf":
        import pymupdf
        doc = pymupdf.open(path)
        chapter = ""
        for pno, page in enumerate(doc, 1):
            txt = page.get_text()
            if len(txt.strip()) < 20:  # 텍스트층 없음 → OCR
                imgs = page.get_images(full=True)
                if imgs:
                    data = doc.extract_image(imgs[0][0])["image"]
                else:
                    data = page.get_pixmap(dpi=200).tobytes("png")
                txt, sec = _ocr(data)
                ocr_sec += sec
                ocr_pages += 1
            else:
                for b in page.get_text("blocks"):
                    bt = re.sub(r"\s*\n\s*", " ", b[4]).strip()
                    m = CHAPTER.match(bt)
                    if m:
                        chapter = m.group(2).strip()
                    elif len(bt) >= 60:
                        paras.append((pno, chapter, bt))
            pages.append(txt)
    elif ext in IMG_EXT:
        txt, sec = _ocr(path.read_bytes())
        pages, ocr_sec, ocr_pages = [txt], sec, 1
    elif ext == ".xlsx":
        pages = _xlsx_pages(path)
    elif ext in (".docx", ".pptx", ".hwpx"):
        items = _zip_text(path)
        texts = [t for t, _ in items]
        pages = _vpages(texts)
        # 문단 → 가상 쪽 번호 (같은 규칙으로 다시 센다)
        chapter, pno, size = "", 1, 0
        for t, style in items:
            if t == "\f":
                pno, size = pno + 1, 0
                continue
            if size + len(t) > VPAGE and size:
                pno, size = pno + 1, 0
            size += len(t) + 1
            m = CHAPTER.match(t)
            if m or style.lower().startswith("heading1"):
                chapter = (m.group(2) if m else t).strip()
            elif len(t) >= 60 and style != "table":
                paras.append((pno, chapter, t))
    else:
        raise ValueError(f"모르는 형식: {ext}")
    return {"pages": pages, "paras": paras, "mode": "OCR" if ocr_pages else "디지털",
            "ocr_sec": ocr_sec, "ocr_pages": ocr_pages}


# ---------------------------------------------------------------- 분류

def _norm(s: str) -> str:
    return re.sub(r"[\s·,()]", "", s)


def _containment(name: str, text_grams: set[str]) -> float:
    g = set(ix.grams(name.replace("(가상)", "")))
    return len(g & text_grams) / len(g) if g else 0.0


def _doc_type(s: str, fuzzy: bool = False) -> str:
    """가장 앞에 나온 문서종류 키워드. fuzzy면 한 글자 틀린 것도 인정 (OCR '제안요정서' 등)."""
    best = (10 ** 9, "")
    for word, t in DOC_RULES:
        if fuzzy:
            n = len(word)
            for i in range(len(s) - n + 1):
                if sum(a != b for a, b in zip(s[i:i + n], word)) <= 1:
                    best = min(best, (i, t))
                    break
        else:
            i = s.find(word)
            if i >= 0:
                best = min(best, (i, t))
    return best[1]


def classify(path: Path, pages: list[str], projects: list[dict]) -> dict:
    first = pages[0] if pages else ""
    head = _norm(first[:600])
    fname = _norm(path.stem)
    doc_type = _doc_type(head) or _doc_type(fname) or _doc_type(head, fuzzy=True)
    # 제안대장 사업명과 대조 (첫 두 쪽 + 폴더 이름)
    probe = first + "\n" + (pages[1][:400] if len(pages) > 1 else "") + "\n" + path.parent.name
    tg = set(ix.grams(probe))
    best, score = None, 0.0
    for p in projects:
        sc = _containment(str(p["사업명"]), tg)
        if str(p.get("연도", "")) in probe:
            sc += 0.05
        if sc > score:
            best, score = p, sc
    # RFP 표지의 연도가 사업 연도와 다르면 다른 사업이다 (예: 2027년 새 RFP ↔ 2025년 비슷한 사업)
    fy = re.search(r"(20[1-3]\d)\s*년", first[:200])
    if best and doc_type == "RFP" and fy and int(fy.group(1)) != int(best.get("연도") or 0):
        best, score = None, 0.0
    out = {"doc_type": doc_type or "기타", "prj_id": "", "year": None, "issuer": "", "ptype": "", "country": "",
           "match": round(score, 2)}
    if best and score >= 0.7:
        out.update(prj_id=best["제안건ID"], year=best["연도"], issuer=best["발주처"], ptype=best["사업유형"],
                   country=best["국가"], title=f"{best['사업명']} {LABEL.get(out['doc_type'], out['doc_type'])}")
    else:
        lines = [x.strip() for x in first.splitlines() if x.strip()]
        out["title"] = lines[0][:80] if lines else path.stem
        ym = re.search(r"(20[1-3]\d)\s*년", first)
        out["year"] = int(ym.group(1)) if ym else None
        for w, t in PTYPE_WORDS:
            if w in first[:300]:
                out["ptype"] = t
                break
        im = re.search(r"발주기관\s*\n?\s*(\(가상\)\S+)", first)
        if im:
            out["issuer"] = im.group(1)
    return out


LABEL = {"RFP": "제안요청서", "기술제안서": "기술제안서", "평가결과": "평가결과", "실적증명": "수행실적 증명서",
         "과업지시서": "과업지시서", "결과보고서": "결과보고서", "인력증빙": "참여인력 이력카드"}


def version_of(path: Path) -> tuple[str, int]:
    """파일명으로 버전 표시와 '최종본 점수'. 점수가 같은 묶음에서 가장 높은 것이 최종본."""
    n = path.stem
    if "진짜최종" in n or "제출본" in n:
        return "최종(제출본)", 3
    if "최종" in n:
        m = re.search(r"v(\d+)", n, re.I)
        return (f"v{m.group(1)} 최종" if m else "최종"), 2
    m = re.search(r"v(\d+)", n, re.I)
    if m:
        return f"v{m.group(1)}", 1
    return "", 2


# ---------------------------------------------------------------- 실행

def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _order(p: Path):
    # 깊은 폴더(정리된 공유폴더)부터, 이미지는 마지막 → 디지털 문서 어휘가 먼저 쌓인다
    return (p.suffix.lower() in IMG_EXT, -len(p.relative_to(INBOX).parts), str(p))


def run(progress=None) -> dict:
    con = ix.connect()
    projects = store.read("제안대장")
    known = {r["sha256"]: r["doc_id"] for r in con.execute("SELECT sha256, doc_id FROM docs")}
    seen_dup = {r["path"] for r in con.execute("SELECT path FROM dups")}
    nums = [int(r[0][4:]) for r in con.execute("SELECT doc_id FROM docs")]
    nxt = max(nums) + 1 if nums else 1
    files = sorted([p for p in INBOX.rglob("*") if p.is_file() and p.suffix.lower() in DOC_EXT
                    and not p.name.startswith("~$")], key=_order)
    stat = {"처리": 0, "OCR 쪽수": 0, "디지털 쪽수": 0, "중복": 0, "검토필요": 0, "개인정보": 0, "오류": [], "OCR 초": 0.0}
    scans = []
    t0 = time.time()
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        sha = _sha(p)
        if sha in known:
            if rel not in seen_dup and con.execute("SELECT 1 FROM docs WHERE path=?", (rel,)).fetchone() is None:
                con.execute("INSERT OR IGNORE INTO dups VALUES (?,?,?)", (rel, sha, known[sha]))
                stat["중복"] += 1
            continue
        try:
            ex = extract(p)
        except Exception as e:  # 깨진 파일 등
            stat["오류"].append(f"{rel}: {e}")
            continue
        masked, n_pii = [], 0
        for t in ex["pages"]:
            mt, n = ix.mask_pii(t)
            masked.append(mt)
            n_pii += n
        cls = classify(p, masked, projects)
        ver, vscore = version_of(p)
        doc_id = f"DOC-{nxt:04d}"
        nxt += 1
        conf = None
        status = "등록"
        if ex["mode"] == "OCR":
            scans.append(doc_id)
            stat["OCR 쪽수"] += ex["ocr_pages"]
            stat["OCR 초"] += ex["ocr_sec"]
        else:
            stat["디지털 쪽수"] += len(masked)
            ix.add_vocab(con, masked)
        if not cls["prj_id"] and cls["doc_type"] != "RFP":
            status = "검토필요"
        if cls["doc_type"] == "기타":
            status = "검토필요"
        scope = "담당자만" if n_pii else ("사업관리팀" if cls["doc_type"] in ("평가결과", "인력증빙") else "전체")
        mtime = dt.datetime.fromtimestamp(p.stat().st_mtime).date().isoformat()
        con.execute("""INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (doc_id, rel, sha, p.suffix.lower(), len(masked), ex["mode"], conf, ex["ocr_sec"] or None,
                     cls["title"], cls["doc_type"], cls["prj_id"], cls["year"], cls["issuer"], cls["ptype"],
                     cls["country"], f"{ver}|{vscore}", "", "있음" if n_pii else "없음", scope, status, mtime,
                     dt.datetime.now().isoformat(timespec="seconds")))
        ix.add_chunks(con, doc_id, masked)
        for pno, chap, t in ex["paras"]:
            con.execute("INSERT INTO paras(doc_id, page, chapter, text) VALUES (?,?,?,?)", (doc_id, pno, chap, ix.mask_pii(t)[0]))
        known[sha] = doc_id
        stat["처리"] += 1
        stat["개인정보"] += 1 if n_pii else 0
        if progress:
            progress(doc_id, rel, ex["mode"], len(masked))
    # OCR 추정 신뢰도 (디지털 어휘가 다 쌓인 뒤)
    for doc_id in scans:
        pages = [r[0] for r in con.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY page", (doc_id,))]
        conf = ix.vocab_ratio(con, pages)
        con.execute("UPDATE docs SET ocr_conf=? WHERE doc_id=?", (conf, doc_id))
        if conf < OCR_LOW:
            con.execute("UPDATE docs SET status='검토필요' WHERE doc_id=? AND status='등록'", (doc_id,))
    _decide_final(con)
    con.commit()
    stat["검토필요"] = con.execute("SELECT COUNT(*) FROM docs WHERE status='검토필요'").fetchone()[0]
    stat["문서 수"] = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
    stat["걸린 시간(초)"] = round(time.time() - t0, 1)
    stat["OCR 초"] = round(stat["OCR 초"], 1)
    sync_sheets(con)
    return stat


def _decide_final(con) -> None:
    """같은 제안건·같은 문서종류 묶음에서 최종본 점수가 가장 높은 파일 = 최종본."""
    rows = con.execute("SELECT doc_id, prj_id, doc_type, version FROM docs").fetchall()
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["prj_id"] or r["doc_id"], r["doc_type"]), []).append(r)
    for g in groups.values():
        top = max(int(r["version"].split("|")[1]) for r in g)
        for r in g:
            final = "Y" if int(r["version"].split("|")[1]) == top else "N"
            con.execute("UPDATE docs SET is_final=? WHERE doc_id=?", (final, r["doc_id"]))


# ---------------------------------------------------------------- 대장 반영

def sync_sheets(con=None) -> None:
    """색인 DB → 문서대장(사람이 바꾼 상태·열람범위는 유지), 문단은행, 회사프로필 근거문서ID."""
    con = con or ix.connect()
    store.backup("ingest")
    old = {r["문서ID"]: r for r in store.read("문서대장")}
    rows = []
    for d in con.execute("SELECT * FROM docs ORDER BY doc_id"):
        prev = old.get(d["doc_id"], {})
        rows.append({"문서ID": d["doc_id"], "제안건ID": d["prj_id"], "문서종류": d["doc_type"], "제목": d["title"],
                     "발주처": d["issuer"], "사업유형": d["ptype"], "국가": d["country"], "연도": d["year"],
                     "버전": d["version"].split("|")[0], "최종본": d["is_final"], "쪽수": d["pages"],
                     "텍스트방식": d["text_mode"], "OCR신뢰도": d["ocr_conf"], "개인정보": d["has_pii"],
                     "열람범위": prev.get("열람범위") or d["scope"],
                     # 사람이 '확정'한 것만 지킨다 (예전 자동 판정 '검토필요'가 남지 않게)
                     "상태": "확정" if prev.get("상태") == "확정" else d["status"],
                     "원본파일": d["path"]})
    store.write_sheet("문서대장", rows)
    store.write_sheet("문단은행", paragraph_bank(con))
    # 회사프로필: 실적 행의 근거문서ID (실적증명 > 평가결과 > 최종 제안서)
    prof = store.read("회사프로필")
    pref = {"실적증명": 0, "평가결과": 1, "기술제안서": 2}
    best: dict = {}
    for d in con.execute("SELECT doc_id, prj_id, doc_type, is_final FROM docs WHERE prj_id != ''"):
        if d["doc_type"] in pref and (d["doc_type"] != "기술제안서" or d["is_final"] == "Y"):
            k = d["prj_id"]
            if k not in best or pref[d["doc_type"]] < pref[best[k][1]]:
                best[k] = (d["doc_id"], d["doc_type"])
    for r in prof:
        if r.get("제안건ID") and r["제안건ID"] in best:
            r["근거문서ID"] = best[r["제안건ID"]][0]
    store.write_sheet("회사프로필", prof)


def paragraph_bank(con) -> list[dict]:
    """최종 제안서 문단 중 2개 이상 제안건에 똑같이(스캔본은 2-gram 90% 이상) 나온 문단."""
    prj_result = {r["제안건ID"]: r["결과"] for r in store.read("제안대장")}
    paras = con.execute("""SELECT p.doc_id, p.page, p.chapter, p.text, d.prj_id FROM paras p JOIN docs d ON d.doc_id=p.doc_id
                           WHERE d.doc_type='기술제안서' AND d.is_final='Y' AND d.prj_id != ''""").fetchall()
    groups: dict = {}
    for p in paras:
        key = _norm(p["text"])
        groups.setdefault(key, []).append(p)
    # 스캔본(OCR) 최종 제안서는 쪽 텍스트에서 비슷한 문단을 찾는다
    scan_pages = con.execute("""SELECT c.doc_id, c.page, c.text, d.prj_id FROM chunks c JOIN docs d ON d.doc_id=c.doc_id
                                WHERE d.text_mode='OCR' AND d.doc_type='기술제안서' AND d.prj_id != ''""").fetchall()
    from difflib import SequenceMatcher
    scan_norm = [(s, _norm(s["text"]), set(ix.grams(s["text"]))) for s in scan_pages]
    out = []
    for key, ps in groups.items():
        g = set(ix.grams(ps[0]["text"]))
        uses = {}
        for p in ps:
            uses.setdefault(p["prj_id"], (p["doc_id"], p["page"]))
        for s, sn, sg in scan_norm:
            if s["prj_id"] in uses or not g or len(g & sg) / len(g) < 0.9:
                continue
            # 글자 순서까지 맞는지: 순서대로 맞은 글자 비율 90% 이상 (OCR 오자 허용)
            sm = SequenceMatcher(None, key, sn, autojunk=False)
            if sum(b.size for b in sm.get_matching_blocks()) / len(key) >= 0.9:
                uses[s["prj_id"]] = (s["doc_id"], s["page"])
        if len(uses) < 2:
            continue
        text = ps[0]["text"]
        won = [k for k in uses if prj_result.get(k) == "수주"]
        out.append({"장": ps[0]["chapter"] or "", "요약": text[:40] + "…", "본문": text,
                    "출처문서ID": ", ".join(f"{d} p.{pg}" for d, pg in uses.values()),
                    "쪽": "", "수주기여": f"Y ({len(won)}/{len(uses)} 수주)" if won else "N", "사용횟수": len(uses)})
    out.sort(key=lambda r: (-r["사용횟수"], r["장"]))
    for i, r in enumerate(out, 1):
        r["문단ID"] = f"PB-{i:03d}"
    return out
