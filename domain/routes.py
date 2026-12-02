"""추가 탭(검색·새 제안서)이 쓰는 API. app/server.py 가 /api/x 아래에 붙인다."""
from __future__ import annotations

import re
import threading
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from core import store

from . import index as ix
from . import repo

router = APIRouter()
ROOT = Path(__file__).resolve().parent.parent
_lock = threading.Lock()


def _bad(e: Exception):
    raise HTTPException(400, str(e))


@router.get("/facets")
def facets():
    con = ix.connect()
    q = lambda sql: [r[0] for r in con.execute(sql) if r[0] not in (None, "")]  # noqa: E731
    return {"doc_types": q("SELECT DISTINCT doc_type FROM docs ORDER BY doc_type"),
            "issuers": q("SELECT DISTINCT issuer FROM docs ORDER BY issuer"),
            "years": q("SELECT DISTINCT year FROM docs ORDER BY year DESC"),
            "docs": con.execute("SELECT COUNT(*) FROM docs").fetchone()[0],
            "pages": con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "ocr_pages": con.execute("SELECT COALESCE(SUM(pages),0) FROM docs WHERE text_mode='OCR'").fetchone()[0]}


@router.get("/search")
def search(q: str, doc_type: str = "", issuer: str = "", year: str = "", final_only: bool = False,
           won_only: bool = False, limit: int = 30):
    try:
        return repo.search(q, doc_type, issuer, int(year) if year else None, won_only, final_only, limit)
    except Exception as e:
        _bad(e)


@router.get("/doc/{doc_id}")
def doc(doc_id: str, page: int | None = None):
    try:
        meta = repo.doc_meta(doc_id)
    except Exception as e:
        _bad(e)
    meta.pop("sha256", None)
    meta["version"] = meta["version"].split("|")[0]
    return {"meta": meta, "pages": repo.doc_pages(doc_id, [page] if page else None)}


@router.get("/file/{doc_id}")
def file(doc_id: str, request: Request):
    meta = repo.doc_meta(doc_id)
    if meta.get("has_pii") == "있음" and (request.client.host if request.client else "") not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "개인정보가 든 원본은 이 PC에서만 열 수 있습니다")
    p = (ROOT / meta["path"]).resolve()
    if ROOT not in p.parents or not p.exists():
        raise HTTPException(404, "원본 파일이 없습니다")
    # PDF·이미지는 브라우저에서 바로 연다 (#page=N 으로 쪽 이동)
    inline = p.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png")
    return FileResponse(p, filename=p.name, content_disposition_type="inline" if inline else "attachment")


@router.get("/rfps")
def rfps():
    """제안건에 연결되지 않은 RFP(새로 들어온 RFP) 목록."""
    con = ix.connect()
    return [dict(r) for r in con.execute(
        "SELECT doc_id, title, path, added FROM docs WHERE doc_type='RFP' AND (prj_id IS NULL OR prj_id='') ORDER BY doc_id DESC")]


@router.post("/rfp")
async def upload_rfp(file: UploadFile = File(...)):
    name = re.sub(r"[\\/:*?\"<>|]", "_", file.filename or "rfp.pdf")
    if Path(name).suffix.lower() not in (".pdf", ".docx", ".hwpx", ".jpg", ".png"):
        raise HTTPException(400, "PDF·docx·hwpx·이미지만 올릴 수 있습니다")
    dest = ROOT / "inbox" / "새RFP" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(await file.read())
    from . import ingest
    with _lock:
        st = ingest.run()
    con = ix.connect()
    r = con.execute("SELECT doc_id FROM docs WHERE path=?", (dest.relative_to(ROOT).as_posix(),)).fetchone()
    if not r:  # 같은 원본이 이미 있었다
        d = con.execute("SELECT doc_id FROM dups WHERE path=?", (dest.relative_to(ROOT).as_posix(),)).fetchone()
        r = d
    if not r:
        raise HTTPException(400, f"RFP를 읽지 못했습니다: {st.get('오류')}")
    return {"doc_id": r[0], "ingest": st}


@router.get("/rfp/{doc_id}")
def rfp(doc_id: str):
    try:
        return {"analysis": repo.analyze_rfp(doc_id), "match": repo.match_company(doc_id), "similar": repo.similar_bids(doc_id)}
    except Exception as e:
        _bad(e)


@router.get("/outputs")
def outputs():
    out = ROOT / "output"
    files = [p for p in out.rglob("*") if p.is_file() and p.suffix in (".docx", ".md", ".html", ".xlsx")] if out.exists() else []
    files.sort(key=lambda p: -p.stat().st_mtime)
    hist = {r.get("산출파일"): r for r in store.read("생성이력")}
    return [{"name": p.relative_to(out).as_posix(), "size": p.stat().st_size,
             "time": __import__("datetime").datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes"),
             "rfp": (hist.get(p.relative_to(ROOT).as_posix()) or {}).get("RFP문서ID", "")} for p in files[:60]]


@router.get("/output/{name:path}")
def output(name: str):
    p = (ROOT / "output" / name).resolve()
    if (ROOT / "output") not in p.parents or not p.exists():
        raise HTTPException(404, "파일이 없습니다")
    inline = p.suffix in (".html",)
    return FileResponse(p, filename=p.name, content_disposition_type="inline" if inline else "attachment")
