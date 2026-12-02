"""리포 업무 로직 — 검색·원문·RFP 분석·자격 판정·비슷한 과거 제안·제안서 조립·위키.

숫자·판정·표는 여기서 코드로 만든다. AI는 장별 본문(마크다운)만 쓴다.
"""
from __future__ import annotations

import datetime as dt
import html
import re
from pathlib import Path

from core import store
from core.config import load_config

from . import index as ix
from . import mdlite

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"

TYPE_WORDS = [("LMS", "LMS구축"), ("플랫폼", "LMS구축"), ("이러닝 시스템", "LMS구축"), ("K-디지털", "국비훈련"),
              ("양성과정", "국비훈련"), ("콘텐츠", "콘텐츠개발"), ("위탁", "공공위탁"), ("(주)", "기업교육"),
              ("연수", "ODA교육"), ("역량강화", "ODA교육")]


def company_name() -> str:
    return load_config().get("company_name", "(가상)새솔에듀")


# ---------------------------------------------------------------- 검색·원문

def search(query: str, doc_type: str = "", issuer: str = "", year: int | None = None, won_only: bool = False,
           final_only: bool = False, limit: int = 10, log: bool = True) -> dict:
    filters = {"doc_type": doc_type, "issuer": issuer, "year": year, "final_only": final_only}
    if won_only:
        filters["prj_ids"] = [r["제안건ID"] for r in store.read("제안대장") if r.get("결과") == "수주"]
    hits = ix.search(query, filters, limit=limit)
    if log:
        try:
            n = len(store.read("검색로그")) + 1
            store.append_row("검색로그", {"로그ID": f"S-{n:05d}", "일시": dt.datetime.now().isoformat(timespec="seconds"),
                                       "검색어": query, "필터": ", ".join(f"{k}={v}" for k, v in filters.items() if v and k != "prj_ids")
                                       + (" won_only" if won_only else ""), "결과수": len(hits),
                                       "연문서ID": ", ".join(dict.fromkeys(h["doc_id"] for h in hits[:5]))})
        except Exception:
            pass  # 엑셀이 열려 있어도 검색은 된다
    return {"query": query, "count": len(hits), "results": hits}


def doc_meta(doc_id: str) -> dict:
    con = ix.connect()
    d = con.execute("SELECT * FROM docs WHERE doc_id=?", (doc_id,)).fetchone()
    if not d:
        raise ValueError(f"없는 문서: {doc_id}")
    return dict(d)


def doc_pages(doc_id: str, pages: list[int] | None = None) -> list[dict]:
    con = ix.connect()
    rows = con.execute("SELECT page, text FROM chunks WHERE doc_id=? ORDER BY page", (doc_id,)).fetchall()
    return [{"page": r["page"], "text": r["text"]} for r in rows if not pages or r["page"] in pages]


def full_text(doc_id: str) -> str:
    return "\n".join(p["text"] for p in doc_pages(doc_id))


# ---------------------------------------------------------------- RFP 분석

def _section(lines: list[str], start: str, end: str) -> list[str]:
    out, on = [], False
    for ln in lines:
        n = ln.replace(" ", "")
        if start.replace(" ", "") in n and re.match(r"^\d+\.", ln.strip()):
            on = True
            continue
        if on and end.replace(" ", "") in n and re.match(r"^\d+\.", ln.strip()):
            break
        if on:
            out.append(ln)
    return out


def _items(sec: list[str]) -> list[str]:
    bullet = any(x.strip().startswith("·") for x in sec)
    items: list[str] = []
    for ln in sec:
        s = ln.strip()
        if not s:
            continue
        if bullet:
            if s.startswith("·"):
                items.append(s.lstrip("· ").strip())
            elif items and not s.endswith("다."):
                items[-1] += (" " if re.match(r"[A-Za-z0-9(]", s) else "") + s if not items[-1].endswith(" ") else s
        elif not s.endswith("다.") and not s.endswith("한다."):
            items.append(s)
    return [i for i in items if not i.endswith("다.")]


def analyze_rfp(doc_id: str) -> dict:
    meta = doc_meta(doc_id)
    pages = doc_pages(doc_id)
    # 머리글(2쪽부터 반복되는 첫 줄)과 쪽번호 줄을 뺀다
    heads = {p["text"].splitlines()[0] for p in pages[1:] if p["text"].strip()}
    lines = [ln for p in pages for ln in p["text"].splitlines()
             if ln.strip() and ln not in heads and not re.match(r"^\s*-\s*\d+\s*-\s*$", ln)]
    text = "\n".join(lines)

    def grab(pat, cast=str):
        m = re.search(pat, text)
        return cast(m.group(1).strip()) if m else None

    title = grab(r"사업명\s+(.+)") or meta["title"]
    notice = re.search(r"(20\d\d)\.\s*(\d{1,2})\.", pages[0]["text"]) if pages else None
    evals = []
    for m in re.finditer(r"기술평가\s+(.+?)\s+(\d{1,3})(?=\s|$)", "\n".join(_section(lines, "평가 항목", "제출 안내"))):
        if m.group(1).strip() != "합계":
            evals.append({"평가항목": m.group(1).strip(), "배점": int(m.group(2))})
    out = {
        "doc_id": doc_id,
        "사업명": title,
        "발주기관": grab(r"발주기관\s+(.+)"),
        "사업기간(개월)": grab(r"계약일로부터\s*(\d+)\s*개월", int),
        "사업예산(원)": grab(r"금\s*([\d,]+)\s*원", lambda s: int(s.replace(",", ""))),
        "대상": grab(r"교육·사업 대상\s+(.+)"),
        "대상 국가": grab(r"대상 국가\s+(.+)") or "대한민국",
        "공고 연월": f"{notice.group(1)}-{int(notice.group(2)):02d}" if notice else None,
        "제출 마감": grab(r"제출 마감\s+(.+)"),
        "기술:가격 비율": (lambda t: f"{t}:{100 - t}" if t else None)(grab(r"기술평가 100점 만점을\s*(\d+)%", int)),
        "기술평가 하한": grab(r"(\d+)점\s*미만인\s*제안사는", int),
        "과업 범위": _items(_section(lines, "과업 범위", "제안사 자격요건")),
        "자격요건": _items(_section(lines, "자격요건", "평가 항목")),
        "평가항목": sorted(evals, key=lambda e: -e["배점"]),
    }
    out["사업유형(추정)"] = rfp_type(out)
    out["확인 메모"] = [f"{k} 추출 실패 — 원문 확인" for k in ("사업예산(원)", "제출 마감") if not out[k]] + \
                    (["평가항목 배점 합계가 100이 아님 — 원문 확인"] if evals and sum(e["배점"] for e in evals) != 100 else [])
    return out


def rfp_type(r: dict) -> str:
    t = r.get("사업명") or ""
    for w, ty in TYPE_WORDS:
        if w in t:
            if ty == "ODA교육" and r.get("대상 국가") in (None, "대한민국"):
                continue
            return ty
    return ""


# ---------------------------------------------------------------- 자격 판정

def _perf_rows():
    return [r for r in store.read("회사프로필") if r.get("구분") == "실적"]


def _people():
    return [r for r in store.read("회사프로필") if r.get("구분") == "인력"]


def _perf_pred(field: str):
    types = []
    for w, t in (("LMS", "LMS구축"), ("ODA", "ODA교육"), ("개발협력", "ODA교육"), ("공공기관", "공공위탁"),
                 ("직업훈련", "국비훈련"), ("국비", "국비훈련"), ("기업교육", "기업교육"), ("콘텐츠", "콘텐츠개발")):
        if w in field and t not in types:
            types.append(t)
    overseas = "해외" in field
    ai = "AI" in field or "인공지능" in field

    def pred(r):
        if types and r.get("사업유형") not in types:
            return False
        if overseas and r.get("국가") in (None, "", "대한민국"):
            return False
        if ai and not re.search(r"AI|인공지능", str(r.get("항목", ""))):
            return False
        return True
    return pred


def judge(req: str, rfp: dict, base_year: int) -> dict:
    perf, people = _perf_rows(), _people()
    rtype = rfp.get("사업유형(추정)")
    m = re.search(r"최근\s*(\d+)년 이내 (.+?) (?:수행|운영) 실적 (\d+)건 이상", req)
    if m:
        yrs, field, need = int(m.group(1)), m.group(2), int(m.group(3))
        pred = _perf_pred(field)
        hit = [r for r in perf if pred(r) and int(r.get("연도") or 0) > base_year - yrs]
        return {"판정": "충족" if len(hit) >= need else "미충족", "근거": [f"{r['항목ID']} {r['항목']}({r['연도']})" for r in hit],
                "비고": f"{base_year - yrs + 1}~{base_year}년 해당 실적 {len(hit)}건 / 필요 {need}건"}
    m = re.search(r"단일 계약금액 ([\d.]+)억 원 이상 (유사 )?실적 (\d+)건 이상", req)
    if m:
        amt, similar, need = float(m.group(1)) * 1e8, bool(m.group(2)), int(m.group(3))
        hit = [r for r in perf if float(r.get("금액") or 0) >= amt and (not similar or not rtype or r.get("사업유형") == rtype)]
        return {"판정": "충족" if len(hit) >= need else "미충족",
                "근거": [f"{r['항목ID']} {r['항목']}({float(r['금액']) / 1e8:.1f}억)" for r in hit[:5]],
                "비고": f"{'유사(' + rtype + ') ' if similar and rtype else ''}{m.group(1)}억 원 이상 {len(hit)}건 / 필요 {need}건"}
    m = re.search(r"PM\)?는 해당 분야 경력 (\d+)년 이상(?:,\s*(.+?) 보유)?", req)
    if m:
        yrs, cert = int(m.group(1)), (m.group(2) or "").strip()
        hit = [p for p in people if "PM" in str(p["항목"]) and int(p.get("경력년수") or 0) >= yrs
               and (not cert or cert in str(p.get("자격·인증", "")))]
        return {"판정": "충족" if hit else "미충족", "근거": [f"{p['항목ID']} {p['항목']} 경력 {p['경력년수']}년, {p['자격·인증']}" for p in hit],
                "비고": f"PM 후보 {len(hit)}명"}
    m = re.search(r"(\S+) 분야 실무경력 (\d+)년 이상 강사 (\d+)명 이상", req)
    if m:
        field, yrs, need = m.group(1), int(m.group(2)), int(m.group(3))
        hit = []
        for p in people:
            mm = re.search(re.escape(field) + r" 실무 (\d+)년", str(p.get("내용", "")))
            if mm and int(mm.group(1)) >= yrs:
                hit.append(f"{p['항목ID']} {p['항목']} ({field} 실무 {mm.group(1)}년)")
        return {"판정": "충족" if len(hit) >= need else "미충족", "근거": hit,
                "비고": f"{field} 실무 {yrs}년 이상 {len(hit)}명 / 필요 {need}명 → 부족하면 외부 강사 협약 필요"}
    if "코디네이터" in req:
        hit = [p for p in people if "코디네이터" in str(p["항목"])]
        country = rfp.get("대상 국가") or ""
        lang = f"{country}어"
        ok = [p for p in hit if lang in str(p.get("내용", ""))]
        return {"판정": "충족" if ok else ("확인필요" if hit else "미충족"),
                "근거": [f"{p['항목ID']} {p['항목']} ({p['내용'].split('/')[-1].strip()})" for p in hit],
                "비고": "" if ok else f"현지 코디네이터 {len(hit)}명 있음. {lang}·영어 통역 가능 여부는 확인 필요"}
    m = re.search(r"(.+?)\s*(?:인증\s*)?보유$", req)
    if m:
        certs = [r for r in store.read("회사프로필") if r.get("구분") == "인증"]
        hit = [c for c in certs if str(c["항목"]) in req]
        return {"판정": "충족" if hit else "미충족", "근거": [f"{c['항목ID']} {c['내용']}" for c in hit], "비고": ""}
    return {"판정": "확인필요", "근거": [], "비고": "코드 규칙에 없는 요건 — 사람이 판단"}


def pick_staff(rfp: dict) -> list[dict]:
    people = _people()
    rtype = rfp.get("사업유형(추정)") or ""
    ai = bool(re.search(r"AI|인공지능", rfp.get("사업명") or ""))
    roles = {"LMS구축": ["LMS 아키텍트", "개발 PL", "교수설계 책임", "품질관리", "코디네이터"],
             "ODA교육": ["교수설계 책임", "성과평가", "코디네이터", "운영 매니저"],
             "공공위탁": ["교수설계", "운영 매니저", "성과평가"], "국비훈련": ["데이터·AI 강사", "훈련 운영", "운영 매니저"],
             "기업교육": ["교수설계", "성과평가"], "콘텐츠개발": ["콘텐츠 PD", "교수설계 책임", "개발 PL", "품질관리"]}.get(rtype, [])
    if ai:
        roles = ["AI 교육 전임강사", "데이터·AI 강사"] + roles
    pms = sorted([p for p in people if "PM" in str(p["항목"])], key=lambda p: -int(p["경력년수"] or 0))
    domestic = rfp.get("대상 국가") in (None, "대한민국")
    pm = next((p for p in pms if domestic and "공공" in str(p["내용"])), pms[0] if pms else None)
    chosen = [pm] if pm else []
    for role in roles:
        for p in people:
            if role in str(p["항목"]) and p not in chosen:
                chosen.append(p)
                break
    return [{"성명": str(p["항목"]).split(" (")[0], "역할": str(p["항목"]).split("(")[-1].rstrip(")"),
             "경력": f"{p['경력년수']}년", "자격": p.get("자격·인증") or "", "근거": p["항목ID"]} for p in chosen]


def match_company(doc_id: str) -> dict:
    rfp = analyze_rfp(doc_id)
    base = int((rfp.get("공고 연월") or str(dt.date.today().year))[:4])
    table = []
    for req in rfp["자격요건"]:
        j = judge(req, rfp, base)
        table.append({"요건": req, "판정": j["판정"], "근거": "; ".join(j["근거"]) or "-", "비고": j["비고"]})
    cnt = {k: sum(1 for t in table if t["판정"] == k) for k in ("충족", "미충족", "확인필요")}
    won_ids = [r["제안건ID"] for r in store.read("제안대장") if r.get("결과") == "수주"]
    cands = []
    rtype = rfp.get("사업유형(추정)") or ""
    for e in rfp["평가항목"]:
        q = re.sub(r"\s*및\s*", " ", e["평가항목"]).replace("방안", "").strip()
        hits = ix.search(q, {"doc_type": "기술제안서", "final_only": True, "prj_ids": won_ids, "ptype": rtype}, limit=3) \
            or ix.search(q, {"doc_type": "기술제안서", "final_only": True, "prj_ids": won_ids}, limit=3)
        cands.append({"평가항목": e["평가항목"], "배점": e["배점"],
                      "수주 제안서 근거 후보": ", ".join(f"{h['doc_id']} p.{h['page']}" for h in hits) or "-"})
    perf = [r for r in _perf_rows() if r.get("사업유형") == rtype]
    perf.sort(key=lambda r: -int(r.get("연도") or 0))
    return {"사업명": rfp["사업명"], "사업유형(추정)": rtype,
            "요약": f"충족 {cnt['충족']} · 미충족 {cnt['미충족']} · 확인필요 {cnt['확인필요']}",
            "자격요건 충족표": table, "평가항목별 근거 후보": cands,
            "유사 실적": [{"항목ID": r["항목ID"], "사업명": r["항목"], "발주처": r["발주처"], "연도": r["연도"],
                       "금액(억)": round(float(r["금액"]) / 1e8, 1), "근거문서ID": r.get("근거문서ID") or ""} for r in perf[:8]],
            "투입 인력(안)": pick_staff(rfp)}


# ---------------------------------------------------------------- 비슷한 과거 제안

def similar_bids(doc_id: str, top: int = 5) -> list[dict]:
    rfp = analyze_rfp(doc_id)
    rtype = rfp.get("사업유형(추정)")
    country = rfp.get("대상 국가")
    g0 = set(ix.grams(full_text(doc_id)))
    con = ix.connect()
    docs_by_prj: dict = {}
    for d in con.execute("SELECT doc_id, prj_id, doc_type, is_final, ext FROM docs WHERE prj_id != '' ORDER BY doc_id"):
        docs_by_prj.setdefault(d["prj_id"], []).append(dict(d))
    out = []
    for p in store.read("제안대장"):
        ds = docs_by_prj.get(p["제안건ID"], [])
        rfp_doc = next((d["doc_id"] for d in ds if d["doc_type"] == "RFP"), None)
        jac = 0.0
        if rfp_doc:
            g1 = set(ix.grams(full_text(rfp_doc)))
            jac = len(g0 & g1) / max(1, len(g0 | g1))
        score = 3 * (p["사업유형"] == rtype) + 2 * ((country != "대한민국" and p["국가"] == country) or
                                                  p["발주처"] == rfp.get("발주기관")) + 10 * jac
        prop = [d for d in ds if d["doc_type"] == "기술제안서" and d["is_final"] == "Y"]
        prop.sort(key=lambda d: d["ext"] != ".pdf")
        ev = next((d["doc_id"] for d in ds if d["doc_type"] == "평가결과"), "")
        out.append({"제안건ID": p["제안건ID"], "사업명": p["사업명"], "연도": p["연도"], "결과": p["결과"],
                    "기술점수": p.get("기술점수"), "순위": p.get("순위"), "평가의견": p.get("탈락사유/평가의견"),
                    "유사도": round(score, 2), "최종 제안서": prop[0]["doc_id"] if prop else "", "평가결과": ev})
    out.sort(key=lambda r: (-r["유사도"], r["결과"] != "수주"))
    return out[:top]


# ---------------------------------------------------------------- 제안서 조립

def _slug(s: str) -> str:
    s = re.sub(r"\(가상\)", "", s)
    return re.sub(r"[^\w가-힣]+", "_", s).strip("_")[:40]


def check_citations(md: str) -> tuple[list[str], list[str]]:
    con = ix.connect()
    ok, bad = [], []
    for d, p in dict.fromkeys(mdlite.citations(md)):
        r = con.execute("SELECT pages FROM docs WHERE doc_id=?", (d,)).fetchone()
        (ok if r and 1 <= p <= r[0] else bad).append(f"{d} p.{p}")
    return ok, bad


def build_proposal(doc_id: str, sections_md: str, reviewer: str = "") -> dict:
    rfp = analyze_rfp(doc_id)
    mc = match_company(doc_id)
    months = rfp.get("사업기간(개월)") or 12
    unmet = [t for t in mc["자격요건 충족표"] if t["판정"] != "충족"]
    slots = {
        "자격요건표": [("table", ["요건", "판정", "근거", "비고"],
                     [[t["요건"], t["판정"], t["근거"], t["비고"]] for t in mc["자격요건 충족표"]])],
        "실적표": [("table", ["사업명", "발주처", "연도", "계약금액", "근거"],
                  [[r["사업명"], r["발주처"], str(r["연도"]), f"{r['금액(억)']}억 원", r["근거문서ID"] and f"[{r['근거문서ID']} p.1]" or r["항목ID"]]
                   for r in mc["유사 실적"]])] if mc["유사 실적"] else [("p", "해당 유형 실적 없음 — 유관 실적으로 대체 검토")],
        "인력표": [("table", ["성명", "역할", "경력", "주요 자격"], [[s["성명"], s["역할"], s["경력"], s["자격"]] for s in mc["투입 인력(안)"]])],
        "일정표": [("table", ["단계", "기간", "주요 산출물"],
                  [["착수 및 분석", f"1~{max(1, months // 6)}개월", "착수보고서, 요구분석서"],
                   ["설계 및 개발", f"{max(1, months // 6) + 1}~{months // 2}개월", "설계서, 교재·산출물"],
                   ["실행·운영", f"{months // 2 + 1}~{months - 1}개월", "운영 결과, 중간보고서"],
                   ["평가 및 종료", f"{months}개월", "성과평가 보고서, 완료보고서"]])],
    }
    head = []
    if unmet:
        head += [("h1", "검토 필요 사항 (제출 전 확인)"),
                 ("ul", [f"**{t['판정']}** · {t['요건']} — {t['비고'] or t['근거']}" for t in unmet])]
    head += [("h1", "자격요건 충족표"), ("slot", "자격요건표")]
    blocks = mdlite.parse(sections_md)
    used = {b[1] for b in blocks if b[0] == "slot"}
    tail = []
    for name, label in (("실적표", "유사 수행 실적"), ("인력표", "투입 인력"), ("일정표", "추진 일정")):
        if name not in used:
            tail += [("h1", label), ("slot", name)]
    ok, bad = check_citations(sections_md)
    OUTPUT.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%y%m%d-%H%M")
    base = OUTPUT / f"제안서초안_{_slug(rfp['사업명'])}_{stamp}"
    cover = [f"{rfp['사업명']}", "기술제안서 (초안)", dt.date.today().strftime("%Y. %m."), company_name(),
             "※ AI 초안 — 근거 [문서ID p.쪽] 확인 후 사용"]
    mdlite.to_docx(head + blocks + tail, base.with_suffix(".docx"), cover=cover, slots=slots, author=company_name())
    # md 사본 (자리표시는 표로 풀어 쓴다)
    def slot_md(name):
        sub = slots[name][0]
        if sub[0] == "p":
            return sub[1]
        return "\n".join(["| " + " | ".join(sub[1]) + " |", "|" + "---|" * len(sub[1])] + ["| " + " | ".join(map(str, r)) + " |" for r in sub[2]])
    md_all = f"# {rfp['사업명']} 기술제안서 (초안)\n\n"
    if unmet:
        md_all += "## 검토 필요 사항\n" + "\n".join(f"- {t['판정']} · {t['요건']} — {t['비고'] or t['근거']}" for t in unmet) + "\n\n"
    md_all += "## 자격요건 충족표\n" + slot_md("자격요건표") + "\n\n"
    md_all += re.sub(r"^\{\{\s*(.+?)\s*\}\}$", lambda m: slot_md(m.group(1)) if m.group(1) in slots else m.group(0), sections_md, flags=re.M)
    for name, label in (("실적표", "유사 수행 실적"), ("인력표", "투입 인력"), ("일정표", "추진 일정")):
        if name not in used:
            md_all += f"\n\n## {label}\n" + slot_md(name)
    base.with_suffix(".md").write_text(md_all, encoding="utf-8")
    rows = store.read("생성이력")
    gid = f"G-{len(rows) + 1:03d}"
    store.append_row("생성이력", {"생성ID": gid, "일시": dt.datetime.now().isoformat(timespec="seconds"), "RFP문서ID": doc_id,
                                "산출파일": base.with_suffix(".docx").relative_to(ROOT).as_posix(),
                                "사용근거": ", ".join(ok), "자격요건미충족": "; ".join(f"{t['판정']}:{t['요건']}" for t in unmet),
                                "검토자": reviewer})
    return {"생성ID": gid, "docx": base.with_suffix(".docx").relative_to(ROOT).as_posix(),
            "md": base.with_suffix(".md").relative_to(ROOT).as_posix(), "근거 표시": len(mdlite.citations(sections_md)),
            "확인된 근거": len(ok), "없는 근거(고칠 것)": bad, "검토 필요 요건": [f"{t['판정']}: {t['요건']}" for t in unmet]}


# ---------------------------------------------------------------- 위키

WIKI_CSS = """body{font-family:Pretendard,'Malgun Gothic',sans-serif;max-width:860px;margin:32px auto;padding:0 20px;color:#1b1f1a;line-height:1.7;background:#fbfbf9}
h1{font-size:26px;border-bottom:3px solid #1b3a5c;padding-bottom:8px}h2{font-size:19px;margin-top:28px;color:#1b3a5c}h3{font-size:16px}
.meta{color:#667;font-size:13px}.cite{display:inline-block;font-size:11px;background:#e8f0f8;color:#1b3a5c;border-radius:6px;padding:0 6px;margin:0 2px;text-decoration:none;white-space:nowrap}
table{border-collapse:collapse;width:100%;font-size:14px;margin:10px 0}th,td{border:1px solid #d6dbd2;padding:6px 8px;text-align:left;vertical-align:top}th{background:#eef1ea}
.src{font-size:13px;background:#fff;border:1px solid #e3e6df;border-radius:10px;padding:12px 16px}.src li{margin:2px 0}"""


def save_wiki(topic: str, markdown: str, source_ids: list[str]) -> dict:
    con = ix.connect()
    srcs = []
    cited = [d for d, _ in mdlite.citations(markdown)]
    for d in dict.fromkeys(list(source_ids) + cited):
        r = con.execute("SELECT doc_id, title, doc_type, year, path FROM docs WHERE doc_id=?", (d,)).fetchone()
        if r:
            srcs.append(dict(r))
    ok, bad = check_citations(markdown)
    body = mdlite.to_html(mdlite.parse(markdown))
    src_html = "".join(f"<li><b>{html.escape(s['doc_id'])}</b> {html.escape(s['title'] or '')} · {html.escape(s['doc_type'] or '')} · "
                       f"{s['year'] or ''} <span class='meta'>({html.escape(s['path'])})</span></li>" for s in srcs)
    page = (f"<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>{html.escape(topic)}</title><style>{WIKI_CSS}</style><body><h1>{html.escape(topic)}</h1>"
            f"<p class=meta>주제 위키 · {dt.date.today().isoformat()} · 리포 근거 {len(srcs)}건으로 AI가 정리 · 근거 표시를 원문과 대조해 확인하세요</p>"
            f"{body}<h2>출처</h2><ol class=src>{src_html}</ol></body></html>")
    d = OUTPUT / "wiki"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{_slug(topic)}.html"
    p.write_text(page, encoding="utf-8")
    return {"file": p.relative_to(ROOT).as_posix(), "출처": len(srcs), "근거 표시": len(cited), "없는 근거(고칠 것)": bad}
