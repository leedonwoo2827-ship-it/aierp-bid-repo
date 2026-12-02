"""정적 시연판 만들기 (Vercel 등 정적 호스팅용, 서버·API 키 없음).

python poc/build_demo.py D:\\00work\\261202-문서리포-데모

- 화면 파일(app/static, domain/static)은 그대로 쓰고, poc/demo_static/mock.js 가 /api/* 를 data/*.json 으로 대신한다.
- 검색은 브라우저 안에서 2-gram으로 실제로 돈다. AI 채팅은 poc/demo/chats.json(실제 대화 녹화)을 다시 보여 준다.
- 데이터는 가상 데이터 스냅숏이다. 사내 보고서는 넣지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import store  # noqa: E402
from core.config import load_config, workbook_path  # noqa: E402
from domain import index as ix  # noqa: E402
from domain import repo  # noqa: E402


def dump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")


def main(dest: Path) -> None:
    if dest.exists():
        for c in dest.iterdir():  # .git 은 남긴다
            if c.name != ".git":
                shutil.rmtree(c) if c.is_dir() else c.unlink()
    dest.mkdir(parents=True, exist_ok=True)
    # 화면 파일
    shutil.copytree(ROOT / "app" / "static", dest / "static")
    shutil.copytree(ROOT / "domain" / "static", dest / "ext")
    shutil.copy2(ROOT / "poc" / "demo_static" / "mock.js", dest / "static" / "mock.js")
    html = (dest / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="/static/app.js"></script>', '<script src="/static/mock.js"></script>\n<script src="/static/app.js"></script>')
    html = html.replace("<title>AI ERP</title>", "<title>문서 리포 시연판</title>")
    (dest / "index.html").write_text(html, encoding="utf-8")
    (dest / "static" / "index.html").unlink()
    D = dest / "data"
    # 설정 · 대시보드
    cfg = load_config()
    cfg.pop("lan_password", None)
    chats = json.loads((ROOT / "poc" / "demo" / "chats.json").read_text(encoding="utf-8"))
    cfg.update(providers={"claude": True, "codex": False}, is_local=True, assistant_examples=[c["question"] for c in chats],
               assistant_hello="문서 리포 시연판입니다. 아래 예시 질문을 누르면 실제로 나눈 대화를 다시 보여 드립니다. 왼쪽 '검색' 탭은 실제로 동작합니다.")
    dump(D / "config.json", cfg)
    month = dt.date.today().strftime("%Y-%m")
    d = cfg["dashboard"]
    cards = [{**c, "value": store.aggregate(c["sheet"], c.get("agg", "count"), c.get("column"), c.get("where"))} for c in d["cards"]]
    bds = [{**b, "items": store.group_count(b["sheet"], b["by"], b.get("value"), b.get("agg", "count"))} for b in d["breakdowns"]]
    dump(D / "dashboard.json", {"cards": cards, "breakdowns": bds, "month": month})
    # 시트
    smap = {}
    for i, s in enumerate(cfg["sheets"]):
        smap[s["name"]] = f"sheet{i}.json"
        dump(D / f"sheet{i}.json", store.read(s["name"]))
    dump(D / "sheets.json", smap)
    shutil.copy2(workbook_path(), D / "workbook.xlsx")
    # 문서 · 쪽 · 원본
    con = ix.connect()
    docs, files = {}, dest / "files"
    files.mkdir()
    for r in con.execute("SELECT * FROM docs"):
        src = ROOT / r["path"]
        fn = r["doc_id"] + src.suffix.lower()
        if src.exists():
            shutil.copy2(src, files / fn)
        docs[r["doc_id"]] = {k: r[k] for k in ("doc_id", "title", "doc_type", "prj_id", "year", "issuer", "ptype", "is_final",
                                                "text_mode", "path", "pages", "ocr_conf", "has_pii")}
        docs[r["doc_id"]].update(version=r["version"].split("|")[0], file=fn if src.exists() and r["has_pii"] != "있음" else None)
        if r["has_pii"] == "있음":  # 개인정보 문서 원본은 시연판에 넣지 않는다
            (files / fn).unlink(missing_ok=True)
    dump(D / "docs.json", docs)
    dump(D / "chunks.json", [{"d": r["doc_id"], "p": r["page"], "t": r["text"]} for r in con.execute("SELECT doc_id, page, text FROM chunks ORDER BY id")])
    won = [r["제안건ID"] for r in store.read("제안대장") if r.get("결과") == "수주"]
    q = lambda sql: [x[0] for x in con.execute(sql) if x[0] not in (None, "")]  # noqa: E731
    dump(D / "facets.json", {"doc_types": q("SELECT DISTINCT doc_type FROM docs ORDER BY doc_type"),
                             "issuers": q("SELECT DISTINCT issuer FROM docs ORDER BY issuer"),
                             "years": q("SELECT DISTINCT year FROM docs ORDER BY year DESC"),
                             "docs": len(docs), "pages": con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
                             "ocr_pages": con.execute("SELECT COALESCE(SUM(pages),0) FROM docs WHERE text_mode='OCR'").fetchone()[0],
                             "won_prj": won})
    # 새 제안서 탭
    rfps = [dict(r) for r in con.execute("SELECT doc_id, title, path, added FROM docs WHERE doc_type='RFP' AND (prj_id IS NULL OR prj_id='') ORDER BY doc_id DESC")]
    dump(D / "rfps.json", rfps)
    for r in rfps:
        dump(D / f"rfp_{r['doc_id']}.json", {"analysis": repo.analyze_rfp(r["doc_id"]), "match": repo.match_company(r["doc_id"]),
                                            "similar": repo.similar_bids(r["doc_id"])})
    # 산출물
    hist = {h.get("산출파일"): h for h in store.read("생성이력")}
    outs, od = [], dest / "outputs"
    od.mkdir()
    src_files = sorted([p for p in (ROOT / "output").rglob("*") if p.is_file() and p.suffix in (".docx", ".md", ".html", ".xlsx")],
                       key=lambda p: -p.stat().st_mtime)
    for i, p in enumerate(src_files):
        fn = f"o{i:02d}{p.suffix}"
        shutil.copy2(p, od / fn)
        outs.append({"name": p.relative_to(ROOT / "output").as_posix(), "size": p.stat().st_size, "file": fn,
                     "time": dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes"),
                     "rfp": (hist.get(p.relative_to(ROOT).as_posix()) or {}).get("RFP문서ID", "")})
    dump(D / "outputs.json", outs)
    dump(D / "chats.json", chats)
    (dest / "README.md").write_text("# 문서 리포 시연판 (가상 데이터, 정적)\n\n`poc/build_demo.py`로 만든 정적 사이트입니다. 서버·API 키 없이 동작합니다. "
                                    "출장 기간 둘러보기용이며 끝나면 지웁니다.\n", encoding="utf-8")
    (dest / "vercel.json").write_text(json.dumps({"cleanUrls": False, "headers": [{"source": "/(.*)", "headers": [
        {"key": "X-Robots-Tag", "value": "noindex, nofollow"}]}]}, indent=1), encoding="utf-8")
    (dest / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file() and ".git" not in f.parts)
    print(f"시연판: {dest}  {size / 1e6:.1f}MB, 문서 {len(docs)}, 산출물 {len(outs)}, 대화 {len(chats)}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else r"D:\00work\261202-문서리포-데모"))
