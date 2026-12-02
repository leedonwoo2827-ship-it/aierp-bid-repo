"""시연 산출물 만들기 → output/

python poc/demo_outputs.py

- 제안서 초안 2건(.docx·.md): AI가 쓴 장별 본문(poc/demo/초안본문_*.md) + 코드 표 → build_proposal
- RFP 분석표·Go/No-Go 메모(.xlsx·.md), 비슷한 과거 제안 비교표(.xlsx)
- 주제 위키 2개(.html), 근거 붙인 질의응답 예시(.md)

장별 본문·위키 본문·메모 문장은 AI 담당자가 리포 검색 결과를 보고 쓴 것이다(이 PoC에서는 Claude가 작성해 poc/demo/에 저장).
숫자·판정·표는 모두 도구(코드) 결과다. 근거 [문서ID p.쪽]는 아래 VERIFY로 원문 대조한다.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402

from domain import index as ix  # noqa: E402
from domain import repo, tools  # noqa: E402

OUT = ROOT / "output"
DEMO = ROOT / "poc" / "demo"


def rfp_id(title_word: str) -> str:
    con = ix.connect()
    r = con.execute("SELECT doc_id FROM docs WHERE doc_type='RFP' AND (prj_id='' OR prj_id IS NULL) AND title LIKE ?",
                    (f"%{title_word}%",)).fetchone()
    return r[0]


def sheet(wb, title, head, rows, widths=None):
    ws = wb.create_sheet(title)
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="EEF1EA")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"


def rfp_outputs(doc_id: str, slug: str, memo: str) -> list[str]:
    a = repo.analyze_rfp(doc_id)
    m = repo.match_company(doc_id)
    sim = repo.similar_bids(doc_id)
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "RFP 분석", ["항목", "값"],
          [[k, v if not isinstance(v, (list, dict)) else json.dumps(v, ensure_ascii=False)] for k, v in a.items()
           if k not in ("평가항목", "과업 범위", "자격요건")], [20, 80])
    sheet(wb, "평가항목", ["평가항목", "배점", "수주 제안서 근거 후보"],
          [[e["평가항목"], e["배점"], e["수주 제안서 근거 후보"]] for e in m["평가항목별 근거 후보"]], [28, 8, 50])
    sheet(wb, "과업 범위", ["번호", "과업"], [[i, t] for i, t in enumerate(a["과업 범위"], 1)], [8, 70])
    sheet(wb, "자격요건 충족표", ["요건", "판정", "근거", "비고"],
          [[t["요건"], t["판정"], t["근거"], t["비고"]] for t in m["자격요건 충족표"]], [44, 10, 60, 40])
    sheet(wb, "투입 인력(안)", ["성명", "역할", "경력", "자격", "근거"], [list(s.values()) for s in m["투입 인력(안)"]], [10, 18, 8, 28, 10])
    p1 = OUT / f"RFP분석표_{slug}.xlsx"
    wb.save(p1)
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "비슷한 과거 제안", ["제안건ID", "사업명", "연도", "결과", "기술점수", "순위", "평가의견", "유사도", "최종 제안서", "평가결과"],
          [[s[k] for k in ("제안건ID", "사업명", "연도", "결과", "기술점수", "순위", "평가의견", "유사도", "최종 제안서", "평가결과")] for s in sim],
          [12, 48, 7, 7, 9, 6, 60, 8, 12, 12])
    p2 = OUT / f"과거제안비교_{slug}.xlsx"
    wb.save(p2)
    # Go/No-Go 메모: 표는 도구 결과, 의견 문단은 AI
    lines = [f"# Go/No-Go 메모 — {a['사업명']}", "", f"RFP: {doc_id} · 예산 {a['사업예산(원)']:,}원 · {a['사업기간(개월)']}개월 · "
             f"기술:가격 {a['기술:가격 비율']} · 마감 {a['제출 마감']}", "", f"## 자격요건 ({m['요약']})", "",
             "| 요건 | 판정 | 비고 |", "|---|---|---|"] + [f"| {t['요건']} | {t['판정']} | {t['비고']} |" for t in m["자격요건 충족표"]] + \
            ["", "## 비슷한 과거 제안", "", "| 제안건 | 결과 | 기술점수 | 평가의견 |", "|---|---|---|---|"] + \
            [f"| {s['사업명']} | {s['결과']} | {s['기술점수'] if s['기술점수'] is not None else '-'} | {s['평가의견']} |" for s in sim] + \
            ["", "## 의견 (AI 초안 — 결정은 사람이)", "", memo, ""]
    p3 = OUT / f"GoNoGo메모_{slug}.md"
    p3.write_text("\n".join(lines), encoding="utf-8")
    return [p1.name, p2.name, p3.name]


MEMO_MN = ("**Go 검토 가능.** 자격요건 6개 중 5개를 충족하고, 남은 1개(현지 코디네이터의 몽골어·영어 통역)는 확인만 하면 됩니다. "
           "비슷한 과거 제안 5건 중 수주 2건(2024 캄보디아, 2025 몽골 시범구축)이 이번과 같은 유형이고, 2025 시범구축의 후속 성격이라 "
           "현지 요청(대상 지역 확대)을 근거로 쓸 수 있습니다. 탈락 3건의 공통 지적은 '현지 인프라 여건 고려 부족', '세부 일정·인력 불명확'이므로 "
           "초안에 이 두 가지를 정면으로 다뤘습니다. 기술평가 85점 미만은 협상에서 제외되므로 시스템 구축(25점)·기술 이전(20점) 장의 분량을 늘려야 합니다.")
MEMO_AI = ("**조건부 Go (보완 2건 필요).** 자격요건 5개 중 2개가 미충족입니다. ① 최근 3년 공공기관 대상 AI 교육 실적이 1건으로 2건에 모자랍니다 — "
           "공동수급(컨소시엄) 또는 실적 인정 범위를 발주기관에 질의해야 합니다. ② AI 실무 5년 이상 강사가 2명으로 3명에 모자랍니다 — "
           "외부 강사 1명 협약을 제출 전에 확정해야 합니다. 2024년 같은 발주기관 제안은 'AI 실습 설계 구체성·강사 AI 실무 경력' 부족으로 "
           "70.5점에 그쳤고, 2026년 생성형 AI 업무활용 교육은 같은 기관에서 1순위로 수주했습니다. 두 보완이 안 되면 No-Go를 권합니다.")

WIKI_ODA = """## 요점
- 저대역폭이 기본 전제다. 개발도상국 LMS 사업은 인터넷이 불안정한 지역을 전제로 설계해야 한다 [DOC-0093 p.1].
- 오프라인 동기화를 앞세운다. 콘텐츠를 내려받아 학습하고 연결되면 진도가 자동 반영되는 구조가 핵심 차별점이다 [DOC-0033 p.4].
- 기술 이전과 하자보수를 구체적인 숫자로 쓴다. 12개월 무상 하자보수, 4시간 1차 대응, 24시간 복구 [DOC-0093 p.3].
- 현지 파트너 3단계(공동 분석 → 공동 강사 → 단독 운영 이관)가 지속가능성 근거가 된다 [DOC-0022 p.1].

## 잘 된 사례
- (가상)몽골 시범구축사업: 이수 386명, 만족도 4.54점, 성취도 30% 향상 [DOC-0114 p.2]. 현지 교육부가 대상 지역 확대를 요청했다 [DOC-0114 p.2].
- 같은 사업의 기술평가에서 '기술 이전 및 운영 지원' 항목은 15점 중 13.6점, 평가의견은 "운영 계획이 구체적이고 위험 대응 방안이 있음"이었다 [DOC-0120 p.1].

## 피할 점
- "시스템 구축 방안이 현지 인프라 여건을 충분히 고려하지 않음" — 같은 지적이 여러 탈락건에 반복된다 [DOC-0179 p.1] [DOC-0101 p.1].
- "운영 계획의 세부 일정과 인력 배치가 불명확함" [DOC-0035 p.1].
- 시범사업의 교훈: 농촌 지역 인터넷 차이로 이수율 편차 → 오프라인 학습 지원 강화 필요 [DOC-0114 p.2].

## 다시 쓸 만한 문단
- 오프라인 동기화 소개 문단 [DOC-0033 p.4]
- 하자보수·운영 이관 문단 [DOC-0093 p.3]
- ISO 21001 품질 점검표 문단 [DOC-0093 p.3]

## 체크리스트
1. 대상 지역 회선 여건을 실측 계획에 넣었는가
2. 기술 이전 일정·대상·산출물이 표로 있는가
3. 하자보수 대응 시간을 숫자로 썼는가
4. 현지 코디네이터의 언어(현지어·영어)를 확인했는가
"""

WIKI_AI = """## 요점
- AI 교육 제안의 탈락 사유는 거의 한 가지다: "AI 실습 설계의 구체성이 부족하고 강사진의 AI 실무 경력이 충분하지 않음" [DOC-0068 p.1] [DOC-0016 p.1] [DOC-0156 p.1].
- 수주한 제안은 공공 업무 사례를 교육 내용에 직접 넣었다 [DOC-0162 p.3].
- 실습은 프로젝트 기반으로 설계했다 [DOC-0061 p.4].
- 성과는 Kirkpatrick 4단계로 측정한다고 쓰면 '효과성 평가' 항목에서 안정적이다 [DOC-0147 p.3].

## 잘 된 사례
- (가상)공공기관 생성형 AI 업무활용 교육 위탁: 기술평가 1순위 [DOC-0163 p.1]. 공공 업무 사례 반영과 강사 풀 관리가 추진 전략의 중심이었다 [DOC-0162 p.3].

## 피할 점
- 강사 소개를 경력 연수로만 쓰면 안 된다. AI 실무 경력을 따로 밝힌다 [DOC-0068 p.1].
- 실습 회차마다 과제·채점 기준이 없으면 "구체성 부족" 평가를 받는다 [DOC-0016 p.1].

## 체크리스트
1. 실습 과제가 대상 기관의 실제 업무에서 나왔는가
2. AI 실무 경력 강사가 요건 인원 이상인가 (회사프로필 기준 현재 2명)
3. 4단계 성과지표와 측정 시점이 있는가
"""

QA = [
    ("베트남 2024 결과보고 어디 있어?", dict(query="베트남 결과보고서", doc_type="결과보고서", year=2024),
     "2024년 (가상)베트남 직업교육 디지털 전환 역량강화사업 결과보고서입니다 [{d} p.{p}]. 원본: `{path}`"),
    ("AI 교육 제안에서 수주한 문단 보여 줘", dict(query="공공 업무 사례", doc_type="기술제안서", won_only=True, final_only=True),
     "수주한 AI 교육 제안서의 추진 전략 문단입니다: \"공공 업무 사례를 교육 내용에 직접 반영하여 교육생이 배운 내용을 바로 업무에 쓸 수 있게 합니다\" [{d} p.{p}]."),
    ("2019년 이전 몽골 결과보고서 있어?", dict(query="몽골 결과보고서", doc_type="결과보고서", year=2019),
     "리포에 자료 없음. (2019년 몽골 결과보고서는 검색되지 않았습니다. 대신 2025년 몽골 시범구축 결과보고서가 있습니다.)"),
]

VERIFY = [("DOC-0120", 1, "운영 계획이 구체적이고 위험 대응 방안이 있음"), ("DOC-0101", 1, "현지 인프라 여건"), ("DOC-0156", 1, "AI 실습 설계"),
          ("DOC-0072", 1, "결과보고서")]


def verify(md: str, extra=VERIFY):
    bad = []
    for d, p, ph in extra:
        pg = repo.doc_pages(d, [p])
        if not pg or re.sub(r"\s+", "", ph) not in re.sub(r"\s+", "", pg[0]["text"]):
            bad.append(f"{d} p.{p} '{ph}'")
    ok, missing = repo.check_citations(md)
    return bad + missing


def main():
    OUT.mkdir(exist_ok=True)
    res = {}
    mn, ai = rfp_id("몽골"), rfp_id("AI 리터러시")
    for doc, slug, draft, memo in ((mn, "몽골LMS", "초안본문_몽골LMS.md", MEMO_MN), (ai, "AI리터러시", "초안본문_AI리터러시.md", MEMO_AI)):
        t0 = time.time()
        md = (DEMO / draft).read_text(encoding="utf-8")
        r = tools.build_proposal(doc, md, reviewer="")
        r["조립 초"] = round(time.time() - t0, 2)
        r["표·메모"] = rfp_outputs(doc, slug, memo)
        res[slug] = r
    for topic, md in (("ODA LMS 구축 제안 노하우", WIKI_ODA), ("AI 교육 제안 평가 포인트", WIKI_AI)):
        ids = [d for d, _ in dict.fromkeys(re.findall(r"\[(DOC-\d{4}) p\.(\d+)\]", md))]
        res[topic] = tools.save_wiki(topic, md, ids)
        res[topic]["대조 실패"] = verify(md)
    # 질의응답 예시: 도구 결과로 답을 채운다
    qa = ["# 근거 붙인 질의응답 예시 (doc-answer 스킬)", "", "AI 담당자는 항상 search_docs로 먼저 찾고, 근거가 없으면 '리포에 자료 없음'이라고 답한다.", ""]
    for q, args, tmpl in QA:
        r = tools.search_docs(**args)
        qa += [f"## Q. {q}", "", f"도구: `search_docs({', '.join(f'{k}={v!r}' for k, v in args.items())})` → {r['count']}건", ""]
        if r["count"] and "자료 없음" not in tmpl:
            h = r["results"][0]
            qa += [tmpl.format(d=h["doc_id"], p=h["page"], path=h["path"]), "", f"> 스니펫: {h['snippet']}", ""]
        else:
            qa += [tmpl, ""]
    (OUT / "질의응답_예시.md").write_text("\n".join(qa), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
