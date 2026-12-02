"""PoC 측정 → poc/results.json

python poc/measure.py          # 전체 (스캔본 OCR을 다시 돌린다, 약 2분)
python poc/measure.py --quick  # OCR은 색인에 저장된 결과로 계산

측정 항목
1. 한글 OCR 정확도: 해상도별(300/200/150dpi)·기울임·흐림별 문자 오류율(CER)
   - 표는 OCR이 열 단위로 읽어 줄 순서가 바뀐다. 순서 차이를 빼려고 어절을 정렬해 이은 뒤 편집거리로 잰다.
2. 처리 속도: 쪽당 OCR 시간·디지털 추출 시간 → 30만·50만 쪽 적재 기간 추정
3. 한글 검색: 10개 검색어(명사·조사 결합형·띄어쓰기 변형·숫자/영문), 2-gram 색인 대 단어 색인 재현율
4. 개인정보 마스킹: 색인 안 주민번호 노출 0건, 개인정보 문서 판정
5. 자동 분류: 문서종류·제안건 연결·최종본 판정 정확도, 중복 검출 (정답표 sample_manifest.json 대조)
6. 제안서: 도구 호출·조립 시간, 근거 표시 원문 대조
"""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics as stt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rapidfuzz.distance import Levenshtein  # noqa: E402

from domain import index as ix  # noqa: E402
from domain import ingest, repo  # noqa: E402

DATA = ROOT / "data"
QUICK = "--quick" in sys.argv


def norm_sorted(s: str) -> str:
    return "".join(sorted(re.findall(r"\S+", s)))


def cer(truth: str, ocr: str) -> float:
    t, o = norm_sorted(truth), norm_sorted(ocr)
    return Levenshtein.distance(t, o) / max(1, len(t))


def cer_seq(truth: str, ocr: str) -> float:
    t, o = re.sub(r"\s+", "", truth), re.sub(r"\s+", "", ocr)
    return Levenshtein.distance(t, o) / max(1, len(t))


# ---------------------------------------------------------------- 1·2 OCR
def measure_ocr(con) -> dict:
    rows = []
    for tf in sorted((DATA / "ocr_truth").glob("*.json")):
        truth = json.loads(tf.read_text(encoding="utf-8"))
        path = ROOT / "inbox" / truth["file"]
        rel = path.relative_to(ROOT).as_posix()
        if QUICK:
            d = con.execute("SELECT doc_id, ocr_sec FROM docs WHERE path=?", (rel,)).fetchone()
            pages = [r[0] for r in con.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY page", (d[0],))]
            sec = d[1] or 0
        else:
            ex = ingest.extract(path)
            pages, sec = ex["pages"], ex["ocr_sec"]
        for i, (t, o) in enumerate(zip(truth["pages"], pages), 1):
            rows.append({"file": truth["file"], "page": i, "dpi": truth["dpi"], "skew": truth["skew"], "blur": truth["blur"],
                         "chars": len(re.sub(r"\s+", "", t)), "cer": cer(t, o), "cer_seq": cer_seq(t, o),
                         "sec": sec / max(1, len(pages))})

    def agg(sel):
        xs = [r for r in rows if sel(r)]
        if not xs:
            return None
        w = sum(r["chars"] for r in xs)
        c = sum(r["cer"] * r["chars"] for r in xs) / w
        return {"쪽": len(xs), "CER": round(c, 4), "정확도": round(1 - c, 4),
                "CER(순서 포함)": round(sum(r["cer_seq"] * r["chars"] for r in xs) / w, 4),
                "쪽당 초": round(stt.mean(r["sec"] for r in xs), 2)}
    res = {"전체": agg(lambda r: True)}
    for d in (300, 200, 150):
        res[f"{d}dpi"] = agg(lambda r, d=d: r["dpi"] == d)
    res["기울임 없음"] = agg(lambda r: r["skew"] == 0)
    res["기울임 있음(0.6~2.5°)"] = agg(lambda r: r["skew"] != 0)
    res["흐림 없음"] = agg(lambda r: r["blur"] == 0)
    res["흐림 있음"] = agg(lambda r: r["blur"] > 0)
    worst = sorted(rows, key=lambda r: -r["cer"])[:3]
    res["가장 나쁜 쪽"] = [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in worst]
    return res


def measure_speed(con, ocr: dict) -> dict:
    # 디지털 추출 시간: 표본 30개 파일
    files = [ROOT / r[0] for r in con.execute("SELECT path FROM docs WHERE text_mode='디지털' ORDER BY doc_id LIMIT 30")]
    t0 = time.time()
    pages = 0
    for f in files:
        pages += len(ingest.extract(f)["pages"])
    dig = (time.time() - t0) / max(1, pages)
    ocr_sec = ocr["전체"]["쪽당 초"]
    out = {"OCR 쪽당 초": ocr_sec, "디지털 쪽당 초": round(dig, 3), "측정 PC": "업무용 Windows 11 PC 1대, 단일 프로세스"}
    for total in (300_000, 500_000):
        for share in (0.5, 1.0):
            h = total * (share * ocr_sec + (1 - share) * dig) / 3600
            out[f"{total // 10000}만 쪽, 스캔 비율 {int(share * 100)}%"] = {"시간": round(h, 1), "24시간 연속(일)": round(h / 24, 1),
                                                                         "4개 동시 처리(일)": round(h / 24 / 4, 1)}
    return out


# ---------------------------------------------------------------- 3 검색
QUERIES = [
    ("명사", "제안요청서"), ("명사", "하자보수"),
    ("조사 결합형", "계약서를"), ("조사 결합형", "강사진이"), ("조사 결합형", "현지화를"),
    ("띄어쓰기 변형", "LMS구축"), ("띄어쓰기 변형", "교육과정설계"), ("띄어쓰기 변형", "기술이전"),
    ("숫자·영문", "ISO 21001"), ("숫자·영문", "PMP"),
]


def measure_search(con) -> dict:
    chunks = con.execute("SELECT doc_id, text FROM chunks").fetchall()
    norm = [(d, re.sub(r"\s+", "", t).lower()) for d, t in chunks]
    rows = []
    for kind, q in QUERIES:
        lemma = "".join(ix.query_terms(q)).lower()
        truth = {d for d, t in norm if lemma in t}
        res = {}
        for mode in ("gram", "word"):
            t0 = time.time()
            got = ix.count_docs(q, mode, con)
            ms = (time.time() - t0) * 1000
            hit = got & truth
            res[mode] = {"찾은 문서": len(got), "정답 중 찾음": len(hit), "재현율": round(len(hit) / len(truth), 3) if truth else None,
                         "정밀도": round(len(hit) / len(got), 3) if got else None, "ms": round(ms, 1)}
        rows.append({"유형": kind, "검색어": q, "정답 문서": len(truth), "2-gram": res["gram"], "단어 색인": res["word"]})
    summ = {}
    for mode, key in (("gram", "2-gram"), ("word", "단어 색인")):
        rs = [r[key]["재현율"] for r in rows if r[key]["재현율"] is not None]
        summ[key] = {"평균 재현율": round(stt.mean(rs), 3), "찾은 검색어(재현율 90%↑)": sum(1 for x in rs if x >= 0.9),
                     "못 찾은 검색어(0건)": sum(1 for r in rows if r[key]["정답 중 찾음"] == 0)}
    # 화면 검색(쪽 단위 결과·스니펫 포함) 응답 시간
    t0 = time.time()
    for _, q in QUERIES:
        ix.search(q, limit=30, con=con)
    summ["화면 검색 평균 ms(스니펫 포함)"] = round((time.time() - t0) * 1000 / len(QUERIES), 1)
    return {"검색어별": rows, "요약": summ}


# ---------------------------------------------------------------- 4·5 개인정보·분류
def measure_pii_cls(con) -> dict:
    man = json.loads((DATA / "sample_manifest.json").read_text(encoding="utf-8"))["files"]
    man = {("inbox/" + m["path"]): m for m in man if not m.get("demo_input")}
    leaks = sum(len(ix.RRN.findall(t)) for (t,) in con.execute("SELECT text FROM chunks"))
    pii_docs = {r[0] for r in con.execute("SELECT path FROM docs WHERE has_pii='있음'")}
    pii_truth = {p for p, m in man.items() if m.get("has_rrn")}
    raw_hits = sum(len(ix.search(n, con=con)) for n in ("2049173", "880514-2049173"))
    docs = {r["path"]: dict(r) for r in con.execute("SELECT * FROM docs")}
    dups = {r[0] for r in con.execute("SELECT path FROM dups")}
    n = t = p = f = 0
    for path, d in docs.items():
        m = man.get(path)
        if not m:
            continue
        n += 1
        t += d["doc_type"] == m["doc_type"]
        p += d["prj_id"] == m["bid"]
        f += (d["is_final"] == "Y") == m["is_final"]
    scan = [d for d in docs.values() if d["text_mode"] == "OCR" and d["path"] in man]
    return {
        "개인정보": {"주민번호 든 문서(정답)": len(pii_truth), "개인정보 판정": len(pii_docs & pii_truth),
                  "색인 안 주민번호 노출": leaks, "주민번호 뒷자리로 검색한 결과": raw_hits,
                  "열람범위": "개인정보 문서는 '담당자만'으로 자동 지정"},
        "자동분류": {"문서": n, "문서종류 정확도": round(t / n, 3), "제안건 연결 정확도": round(p / n, 3), "최종본 판정 정확도": round(f / n, 3),
                  "스캔본 문서종류 정확도": round(sum(d["doc_type"] == man[d["path"]]["doc_type"] for d in scan) / max(1, len(scan)), 3),
                  "중복(정답)": sum(1 for m in man.values() if m.get("dup_of")), "중복 검출": len(dups),
                  "진짜최종 파일 최종본 판정": sum(1 for d in docs.values() if "진짜최종" in d["path"] and d["is_final"] == "Y"),
                  "검토필요": sum(1 for d in docs.values() if d["status"] == "검토필요")},
        "OCR 추정 신뢰도": dict(zip(("최소", "평균", "최대"), [round(x, 3) for x in con.execute(
            "SELECT MIN(ocr_conf), AVG(ocr_conf), MAX(ocr_conf) FROM docs WHERE text_mode='OCR'").fetchone()])),
    }


# ---------------------------------------------------------------- 6 제안서
CITE_CHECKS = [  # (문서, 쪽, 초안·위키에서 인용한 내용) — 원문에 그대로 있는지
    ("DOC-0093", 1, "저대역폭"), ("DOC-0114", 2, "386명"), ("DOC-0114", 2, "4.54"), ("DOC-0114", 2, "오프라인 학습"),
    ("DOC-0114", 2, "지역 확대"), ("DOC-0179", 1, "현지 인프라 여건"), ("DOC-0179", 1, "보안 관리 방안이 형식적"),
    ("DOC-0035", 1, "세부 일정과 인력 배치"), ("DOC-0022", 1, "3단계 협력 모델"), ("DOC-0119", 4, "기술 이전 및 하자보수"),
    ("DOC-0033", 4, "오프라인 동기화"), ("DOC-0117", 1, "저대역폭"), ("DOC-0093", 2, "기술 이전 및 하자보수에 필요한 도구"),
    ("DOC-0093", 3, "12개월 동안 무상 하자보수"), ("DOC-0093", 3, "ISO 21001"), ("DOC-0068", 1, "70.5"), ("DOC-0068", 1, "AI 실습 설계"),
    ("DOC-0016", 1, "AI 실습 설계"), ("DOC-0163", 1, "1순위"), ("DOC-0162", 3, "공공 업무 사례"), ("DOC-0061", 4, "프로젝트 기반 실습 운영"),
    ("DOC-0162", 3, "강사 풀을 분야별로"), ("DOC-0147", 3, "Kirkpatrick"), ("DOC-0053", 5, "ISO 21001"),
    ("DOC-0120", 1, "운영 계획이 구체적이고 위험 대응 방안이 있음"), ("DOC-0101", 1, "현지 인프라 여건"), ("DOC-0156", 1, "AI 실습 설계"),
]


def measure_proposal(con) -> dict:
    rfps = [r[0] for r in con.execute("SELECT doc_id FROM docs WHERE doc_type='RFP' AND prj_id='' ORDER BY doc_id")]
    times = []
    for d in rfps:
        t0 = time.time()
        repo.analyze_rfp(d)
        repo.match_company(d)
        repo.similar_bids(d)
        times.append(time.time() - t0)
    ok = 0
    fails = []
    for d, p, ph in CITE_CHECKS:
        pg = repo.doc_pages(d, [p])
        if pg and re.sub(r"\s+", "", ph) in re.sub(r"\s+", "", pg[0]["text"]):
            ok += 1
        else:
            fails.append(f"{d} p.{p}")
    hist = [r for r in __import__("core.store", fromlist=["read"]).read("생성이력")]
    return {"RFP 분석+자격판정+유사제안 (코드) 초": [round(x, 2) for x in times],
            "근거 표본 대조": {"표본": len(CITE_CHECKS), "원문 일치": ok, "불일치": fails,
                         "비고": "작성 중 1곳(위키 DOC-0120 평가의견)을 대조로 잡아 원문대로 고침"},
            "생성이력": [{k: r.get(k) for k in ("생성ID", "RFP문서ID", "산출파일", "자격요건미충족")} for r in hist]}


def main():
    con = ix.connect()
    t0 = time.time()
    res = {"측정일시": dt.datetime.now().isoformat(timespec="seconds"),
           "데이터": "전부 가상 (sample-data/make_sample.py)",
           "규모": {"문서": con.execute("SELECT COUNT(*) FROM docs").fetchone()[0],
                  "쪽": con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
                  "OCR 쪽": con.execute("SELECT COALESCE(SUM(pages),0) FROM docs WHERE text_mode='OCR'").fetchone()[0]}}
    print("OCR …")
    res["OCR"] = measure_ocr(con)
    print("속도 …")
    res["처리 속도"] = measure_speed(con, res["OCR"])
    print("검색 …")
    res["한글 검색"] = measure_search(con)
    print("개인정보·분류 …")
    res.update(measure_pii_cls(con))
    print("제안서 …")
    res["제안서"] = measure_proposal(con)
    res["측정 소요 초"] = round(time.time() - t0, 1)
    out = ROOT / "poc" / "results.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("규모",)}, ensure_ascii=False))
    print("OCR", json.dumps({k: v for k, v in res["OCR"].items() if k != "가장 나쁜 쪽"}, ensure_ascii=False))
    print("검색", json.dumps(res["한글 검색"]["요약"], ensure_ascii=False))
    print("분류", json.dumps(res["자동분류"], ensure_ascii=False))
    print("개인정보", json.dumps(res["개인정보"], ensure_ascii=False))
    print("속도", json.dumps(res["처리 속도"], ensure_ascii=False))
    print("제안서", json.dumps(res["제안서"]["근거 표본 대조"], ensure_ascii=False), res["제안서"]["RFP 분석+자격판정+유사제안 (코드) 초"])
    print("저장:", out)


if __name__ == "__main__":
    main()
