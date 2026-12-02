"""가상 제안문서 데이터를 만든다. 전부 가상이다 (회사·기관에 "(가상)", 사람 이름은 지어낸 이름).

python sample-data/make_sample.py          # 없을 때만 만든다
python sample-data/make_sample.py --force  # 다시 만든다 (기존 통합문서는 백업, 생성 폴더는 지우고 다시)
python sample-data/make_sample.py --no-ingest  # 수집·OCR·색인은 건너뛴다

만드는 것
  data/문서리포.xlsx            제안대장·회사프로필 (+ 빈 문서대장·문단은행·생성이력·검색로그)
  inbox/                        수집함: 과거 제안 40건의 문서 (공유폴더 사본 + 종이 스캔본 + 메일 첨부)
  data/ocr_truth/*.json         스캔본의 원문 텍스트(쪽별) — OCR 정확도 측정용. 수집함 밖에 둔다
  data/new_rfp/                 시연 입력: 새 제안요청서 2건
  data/sample_manifest.json     만든 파일 목록과 정답(제안건·문서종류·최종본·스캔 조건·개인정보·중복·재사용 문단)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font  # noqa: E402

import sample_corpus as C  # noqa: E402
import sample_render as R  # noqa: E402
from core import store  # noqa: E402
from core.config import DATA_DIR, load_config, workbook_path  # noqa: E402

INBOX = ROOT / "inbox"
TRUTH = DATA_DIR / "ocr_truth"
NEW_RFP = DATA_DIR / "new_rfp"
MANIFEST = DATA_DIR / "sample_manifest.json"
SHARE = INBOX / "사업관리팀_공유폴더"
SCAN_DIR = INBOX / "스캔함_20261125"
MAIL_DIR = INBOX / "메일첨부_다운로드"

manifest: list[dict] = []


def _ts(d: dt.date, hour: int = 18) -> float:
    return time.mktime(dt.datetime(d.year, d.month, d.day, hour, 0).timetuple())


def _touch(path: Path, d: dt.date) -> None:
    t = _ts(d)
    os.utime(path, (t, t))


def _rec(path: Path, **kw) -> None:
    manifest.append({"path": path.relative_to(INBOX).as_posix() if INBOX in path.parents else path.relative_to(DATA_DIR).as_posix(), **kw})


def _meta(title: str, d: dt.date) -> dict:
    return {"title": title, "author": C.AUTHOR, "created": dt.datetime(d.year, d.month, d.day, 17, 0),
            "creationDate": f"D:{d:%Y%m%d}170000", "modDate": f"D:{d:%Y%m%d}170000"}


def _pdf_meta(title: str, d: dt.date) -> dict:
    return {"title": title, "author": C.AUTHOR, "creationDate": f"D:{d:%Y%m%d}170000", "modDate": f"D:{d:%Y%m%d}170000"}


# ------------------------------------------------------------ 평가결과 xlsx

def eval_xlsx(b: dict, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "기술평가결과"
    ws.append(["기술평가 결과 통보"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    for k, v in (("사업명", b["title"]), ("발주기관", b["issuer"]), ("제안사", C.COMPANY),
                 ("평가일", (b["submit"] + dt.timedelta(days=9)).isoformat())):
        ws.append([k, v])
    ws.append([])
    if b["result"] == "유찰":
        ws.append(["결과", "유찰 (참여 업체 1개사, 재공고 예정)"])
    else:
        ws.append(["평가 항목", "배점", "득점", "평가 의견"])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for (it, p, g), cm in zip(b["scores"], C.item_comments(b)):
            ws.append([it, p, g, cm])
        ws.append(["합계", 100, b["score"], ""])
        ws.append([])
        ws.append(["기술평가 순위", f"{b['rank']}위"])
        ws.append(["결과", "협상 적격자 선정" if b["result"] == "수주" else "협상 대상 제외"])
        ws.append(["종합 의견", b["comment"]])
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 60
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.properties.creator = b["issuer"]
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


# ------------------------------------------------------------ 제안 한 건 (디지털 파일)

def make_digital_bid(b: dict, bids: list[dict]) -> None:
    rng = random.Random(f"files:{b['id']}")
    folder = SHARE / f"{b['year']}_{b['title'].replace('(가상)', '')}"
    base = dict(bid=b["id"])
    head = f"{b['year']}년 {b['title']}"

    # 제안요청서
    if rng.random() < 0.75:
        p = folder / "제안요청서.pdf"
        n = R.to_pdf(C.rfp_blocks(b), str(p), header=head + " 제안요청서", meta=_pdf_meta(head + " 제안요청서", b["notice"]))
    else:
        p = folder / "제안요청서.docx"
        R.to_docx(C.rfp_blocks(b), str(p), meta=_meta(head + " 제안요청서", b["notice"]))
        n = None
    _touch(p, b["notice"])
    _rec(p, **base, doc_type="RFP", version="", is_final=True, text_mode="digital", pages=n)

    # 기술제안서 (버전들)
    sub = b["submit"]
    if b["id"] in C.JJINCHOEJONG:
        plan = [("기술제안서_v1.docx", "v1", False, 10), ("기술제안서_최종.docx", "v2", False, 4),
                ("제안서_최종_진짜최종.docx", "final", True, 1), ("기술제안서_제출본.pdf", "final", True, 0)]
    else:
        nver = rng.choices([1, 2, 3], [3, 4, 3])[0]
        plan = {1: [("기술제안서.docx", "final", True, 1), ("기술제안서.pdf", "final", True, 0)],
                2: [("기술제안서_v1.docx", "v1", False, 8), ("기술제안서_최종.docx", "final", True, 1),
                    ("기술제안서_최종.pdf", "final", True, 0)],
                3: [("기술제안서_v1.docx", "v1", False, 11), ("기술제안서_v2.docx", "v2", False, 5),
                    ("기술제안서_v3_최종.docx", "final", True, 1), ("기술제안서_v3_최종.pdf", "final", True, 0)]}[nver]
    for name, stage, final, days_before in plan:
        blocks, sigs = C.proposal_blocks(b, stage, bids)
        p = folder / name
        d = sub - dt.timedelta(days=days_before)
        title = f"{b['title']} 기술제안서"
        if name.endswith(".pdf"):
            n = R.to_pdf(blocks, str(p), header=title, meta=_pdf_meta(title, d))
        else:
            R.to_docx(blocks, str(p), meta=_meta(title, d))
            n = None
        _touch(p, d)
        _rec(p, **base, doc_type="기술제안서", version=stage, is_final=final, text_mode="digital", pages=n, signatures=sigs)

    # 평가결과
    d = sub + dt.timedelta(days=10)
    if rng.random() < 0.7:
        p = folder / "기술평가결과.xlsx"
        eval_xlsx(b, p)
        n = None
    else:
        p = folder / "기술평가결과_통보.pdf"
        n = R.to_pdf(C.eval_blocks(b), str(p), meta=_pdf_meta(f"{b['title']} 기술평가 결과", d))
    _touch(p, d)
    _rec(p, **base, doc_type="평가결과", version="", is_final=True, text_mode="digital", pages=n)

    end = sub + dt.timedelta(days=30 * b["months"] + 20)
    if b["id"] in C.SOW_BIDS:
        p = folder / "과업지시서.docx"
        R.to_docx(C.sow_blocks(b), str(p), meta=_meta(f"{b['title']} 과업지시서", sub + dt.timedelta(days=20)))
        _touch(p, sub + dt.timedelta(days=20))
        _rec(p, **base, doc_type="과업지시서", version="", is_final=True, text_mode="digital", pages=None)
    if b["id"] in C.CERT_BIDS:
        p = folder / "용역수행실적증명서.pdf"
        n = R.to_pdf(C.cert_blocks(b), str(p), meta=_pdf_meta(f"{b['title']} 수행실적 증명서", end))
        _touch(p, min(end + dt.timedelta(days=14), dt.date(2026, 11, 30)))
        _rec(p, **base, doc_type="실적증명", version="", is_final=True, text_mode="digital", pages=n)
    if b["id"] in C.REPORT_BIDS:
        p = folder / "결과보고서_최종.pdf"
        n = R.to_pdf(C.report_blocks(b), str(p), header=f"{b['title']} 결과보고서",
                     meta=_pdf_meta(f"{b['title']} 결과보고서", end))
        _touch(p, min(end, dt.date(2026, 11, 30)))
        _rec(p, **base, doc_type="결과보고서", version="", is_final=True, text_mode="digital", pages=n)
    for bid_id, name, rrn in C.RRN_CASES:
        if bid_id == b["id"]:
            p = folder / "참여인력_이력카드.docx"
            R.to_docx(C.resume_blocks(b, name, rrn), str(p), meta=_meta("참여인력 이력카드", sub - dt.timedelta(days=2)))
            _touch(p, sub - dt.timedelta(days=2))
            _rec(p, **base, doc_type="인력증빙", version="", is_final=True, text_mode="digital", pages=None, has_rrn=True)


# ------------------------------------------------------------ 종이 스캔본

def make_scans(bids: list[dict]) -> None:
    jobs = []
    for b in bids:
        if b["id"] not in C.SCANNED:
            continue
        final_blocks, sigs = C.proposal_blocks(b, "final", bids)
        jobs += [(b, "RFP", C.rfp_blocks(b), f"{b['year']}년 {b['title']} 제안요청서", "pdf", []),
                 (b, "기술제안서", final_blocks, f"{b['title']} 기술제안서", "pdf", sigs),
                 (b, "평가결과", C.eval_blocks(b), "", "jpg" if C.SCAN_DPI[b["id"]] >= 200 else "png", [])]
    random.Random("scan-order").shuffle(jobs)  # 스캔 순서는 뒤섞여 있다
    TRUTH.mkdir(parents=True, exist_ok=True)
    for k, (b, dtype, blocks, header, fmt, sigs) in enumerate(jobs, 1):
        rng = random.Random(f"scan:{k}")
        dpi = C.SCAN_DPI[b["id"]]
        skew = round(rng.choice([0.0, rng.uniform(0.6, 2.5) * rng.choice([-1, 1])]), 2)
        blur = round(rng.choice([0.0, 0.0, rng.uniform(0.5, 1.1)]), 2)
        name = f"SCAN_20261125_{k:04d}.{fmt}"
        p = SCAN_DIR / name
        texts = R.to_scan(blocks, str(p), dpi=dpi, skew=skew, blur=blur, seed=k, header=header, fmt=fmt)
        _touch(p, dt.date(2026, 11, 25))
        truth = {"file": p.relative_to(INBOX).as_posix(), "bid": b["id"], "doc_type": dtype, "dpi": dpi,
                 "skew": skew, "blur": blur, "pages": texts}
        (TRUTH / f"{p.stem}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
        _rec(p, bid=b["id"], doc_type=dtype, version="final" if dtype == "기술제안서" else "", is_final=True,
             text_mode="scan", pages=len(texts), dpi=dpi, skew=skew, blur=blur, signatures=sigs,
             truth=f"ocr_truth/{p.stem}.json")
        print(f"  스캔 {k:2d}/{len(jobs)} {name} {dtype} {dpi}dpi 기울임{skew} 흐림{blur} ({len(texts)}쪽)")


# ------------------------------------------------------------ 중복 원본

def make_duplicates(bids: list[dict]) -> None:
    by = {b["id"]: b for b in bids}
    b = by["PRJ-2024-01"]
    src = next(SHARE.glob(f"2024_{b['title'].replace('(가상)', '')}/기술제안서*.pdf"))
    dst = src.parent / "제출본_백업" / "기술제안서_최종 - 복사본.pdf"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    _rec(dst, bid=b["id"], doc_type="기술제안서", version="final", is_final=True, text_mode="digital",
         dup_of=src.relative_to(INBOX).as_posix())
    b = by["PRJ-2025-02"]
    folder = SHARE / f"2025_{b['title'].replace('(가상)', '')}"
    src = next(folder.glob("제안요청서.*"))
    dst = MAIL_DIR / f"제안요청서(몽골LMS){src.suffix}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    _rec(dst, bid=b["id"], doc_type="RFP", version="", is_final=True, text_mode="digital",
         dup_of=src.relative_to(INBOX).as_posix())


# ------------------------------------------------------------ 시연 입력 RFP

def make_new_rfps() -> None:
    for r in C.NEW_RFPS:
        p = NEW_RFP / r["file"]
        head = f"{r['title_year']}년 {r['title']} 제안요청서"
        n = R.to_pdf(C.rfp_blocks(r), str(p), header=head, meta=_pdf_meta(head, r["notice"]))
        _touch(p, r["notice"])
        _rec(p, bid=r["id"], doc_type="RFP", version="", is_final=True, text_mode="digital", pages=n, demo_input=True)
        dst = INBOX / "새RFP" / r["file"]  # 새 제안서 탭에 바로 보이도록 수집함에도 넣는다
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)


# ------------------------------------------------------------ 통합문서

def write_workbook(bids: list[dict]) -> None:
    cfg = load_config()
    reg = [{"제안건ID": b["id"], "연도": b["year"], "사업명": b["title"], "발주처": b["issuer"], "사업유형": b["type"],
            "국가": b["country"], "사업금액": b["amount"], "공고일": b["notice"].isoformat(),
            "제출일": b["submit"].isoformat(), "결과": b["result"], "기술점수": b["score"], "순위": b["rank"],
            "탈락사유/평가의견": b["comment"]} for b in bids]
    data = {"제안대장": reg, "회사프로필": C.company_rows(bids)}
    for s in cfg["sheets"]:  # solution.json 순서대로. 문서대장 등은 빈 시트(헤더만)
        store.write_sheet(s["name"], data.get(s["name"], []))


def build(bids: list[dict]) -> None:
    print("통합문서 …")
    write_workbook(bids)
    print("공유폴더 문서 …")
    for b in bids:
        if b["id"] not in C.SCANNED:
            make_digital_bid(b, bids)
    print("종이 스캔본 …")
    make_scans(bids)
    make_duplicates(bids)
    make_new_rfps()
    MANIFEST.write_text(json.dumps({"made": dt.datetime.now().isoformat(timespec="seconds"),
                                    "note": "가상 데이터의 정답표. 수집함(inbox) 밖에 두며 색인하지 않는다.",
                                    "files": manifest}, ensure_ascii=False, indent=1), encoding="utf-8")


def summary() -> None:
    from collections import Counter
    files = [m for m in manifest if not m.get("demo_input")]
    print(f"\n수집함 파일 {len(files)}개 (제안 {len(C.BID_SPECS)}건)")
    for k, v in Counter(m["doc_type"] for m in files).most_common():
        print(f"  {k:6s} {v}")
    scans = [m for m in files if m["text_mode"] == "scan"]
    print(f"  스캔본 {len(scans)}개 / {sum(m['pages'] for m in scans)}쪽, 중복 {sum(1 for m in files if m.get('dup_of'))}개, "
          f"주민번호 {sum(1 for m in files if m.get('has_rrn'))}개, 진짜최종 {sum(1 for m in files if '진짜최종' in m['path'])}개, "
          f"재사용 문단(최종본 기준) {len({(m['bid'], s) for m in files if m['version'] == 'final' for s in m.get('signatures', [])})}곳")
    size = sum(p.stat().st_size for p in INBOX.rglob("*") if p.is_file())
    print(f"  용량 {size / 1e6:.1f}MB")


if __name__ == "__main__":
    p = workbook_path()
    if p.exists():
        if "--force" not in sys.argv:
            print(f"이미 있음: {p.name} (다시 만들려면 --force)")
            sys.exit(0)
        store.backup("before_sample")
        p.unlink()
    for d in (INBOX, TRUTH, NEW_RFP):  # 생성기가 만드는 폴더만 지운다
        if d.exists():
            shutil.rmtree(d)
    MANIFEST.unlink(missing_ok=True)
    t0 = time.time()
    bids = C.build_bids()
    build(bids)
    summary()
    print(f"\n만듦: {p}  ({time.time() - t0:.0f}초)")
    if "--no-ingest" not in sys.argv:  # 이어서 수집·OCR·색인 (약 1~2분)
        print("\n수집 → 글자 읽기(OCR) → 분류 → 색인 …")
        from domain import index as ix
        from domain import ingest
        ix.reset()
        st = ingest.run()
        print({k: v for k, v in st.items() if k != "오류"}, "오류", len(st["오류"]))
