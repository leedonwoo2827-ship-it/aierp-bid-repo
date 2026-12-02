"""업무 도구 — 문서 리포 (케이스 스터디 1: 제안서 초안).

규칙:
- 함수 하나 = MCP 도구 하나. 이름·docstring·타입 힌트가 그대로 AI에게 보인다.
- 인자 이름은 영문, 한글 설명은 Field(description=...).
- 검색·계산·판정·표는 코드가 한다. AI는 결과를 정리하고 장별 본문만 쓴다.
"""
from __future__ import annotations

import re
from typing import Annotated

from pydantic import Field

from . import repo


def ingest_inbox() -> dict:
    """수집함(inbox/)의 새 파일을 읽어 글자 추출(디지털/OCR) → 분류 → 개인정보 마스킹 → 색인 → 문서대장 반영.
    이미 넣은 원본(같은 해시)은 '중복'으로 세고 건너뛴다. 처리 건수·OCR 쪽수·검토필요 건수를 돌려준다."""
    from . import ingest
    st = ingest.run()
    st["오류"] = st["오류"][:10]
    return st


def search_docs(
    query: Annotated[str, Field(description="검색어. 조사가 붙거나 띄어쓰기가 달라도 찾는다 (예: '계약서를', 'LMS구축')")],
    doc_type: Annotated[str, Field(description="문서종류: RFP / 기술제안서 / 평가결과 / 실적증명 / 과업지시서 / 결과보고서 / 인력증빙. 빈칸이면 전체")] = "",
    issuer: Annotated[str, Field(description="발주처 일부 (예: 국제개발협력단)")] = "",
    year: Annotated[int | None, Field(description="연도 (예: 2024)")] = None,
    won_only: Annotated[bool, Field(description="수주한 제안건의 문서만")] = False,
    final_only: Annotated[bool, Field(description="최종본만")] = False,
    limit: Annotated[int, Field(description="최대 결과 수")] = 8,
) -> dict:
    """리포 전문검색. 쪽 단위 근거(문서ID·쪽·제목·스니펫)를 돌려준다. 답에는 근거를 [문서ID p.쪽]으로 붙인다.
    스니펫의 【】는 검색어가 걸린 곳이다. 검색로그 시트에 기록된다."""
    r = repo.search(query, doc_type, issuer, year, won_only, final_only, limit)
    for h in r["results"]:
        h["근거"] = f"[{h['doc_id']} p.{h['page']}]"
        h["snippet"] = re.sub(r"</?mark>", lambda m: "【" if m.group(0) == "<mark>" else "】", h["snippet"])
        h["snippet"] = h["snippet"].replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").replace("&quot;", '"')
        for k in ("score", "exact", "issuer", "ptype"):
            h.pop(k, None)
    return r


def get_document(
    doc_id: Annotated[str, Field(description="문서ID (예: DOC-0012)")],
    pages: Annotated[list[int] | None, Field(description="가져올 쪽 번호 목록. 빈칸이면 전체")] = None,
) -> dict:
    """문서 한 건의 정보와 원문 텍스트(쪽별, 주민번호는 마스킹됨)."""
    meta = repo.doc_meta(doc_id)
    meta.pop("sha256", None)
    meta["version"] = meta["version"].split("|")[0]
    return {"문서": meta, "쪽": repo.doc_pages(doc_id, pages)}


def analyze_rfp(doc_id: Annotated[str, Field(description="제안요청서(RFP) 문서ID. 새 RFP는 inbox/에 넣고 ingest_inbox 후 받은 ID")]) -> dict:
    """RFP에서 사업명·예산·기간·과업범위·자격요건·평가항목(배점순)을 규칙으로 뽑는다. '확인 메모'가 있으면 원문을 확인한다."""
    return repo.analyze_rfp(doc_id)


def match_company(doc_id: Annotated[str, Field(description="RFP 문서ID")]) -> dict:
    """RFP 자격요건을 회사프로필(실적·인력·인증)과 코드로 대조한 충족표(충족/미충족/확인필요),
    평가항목별 수주 제안서 근거 후보, 같은 유형 실적, 투입 인력(안)."""
    return repo.match_company(doc_id)


def similar_bids(doc_id: Annotated[str, Field(description="RFP 문서ID")]) -> list[dict]:
    """비슷한 과거 제안 상위 5건: 결과(수주/탈락)·기술점수·순위·평가의견과 최종 제안서·평가결과 문서ID.
    유사도 = 사업유형 같음 3 + 국가/발주처 같음 2 + RFP 본문 2-gram 겹침×10."""
    return repo.similar_bids(doc_id)


def build_proposal(
    doc_id: Annotated[str, Field(description="RFP 문서ID")],
    sections_md: Annotated[str, Field(description="AI가 쓴 장별 본문 마크다운. '# 장 제목', 문장마다 근거 [DOC-0012 p.3]. "
                                                  "표 자리에 한 줄로 {{실적표}} {{인력표}} {{일정표}} 를 넣으면 코드가 표를 채운다")],
    reviewer: Annotated[str, Field(description="검토자 이름 (모르면 빈칸)")] = "",
) -> dict:
    """제안서 초안 조립: 맨 앞 검토 필요 사항(미충족 요건) + 자격요건 충족표 + AI 본문 + 코드 표(실적·인력·일정)
    → output/ 에 docx·md 저장, 생성이력 기록. 없는 근거 표시가 있으면 목록으로 돌려준다(고쳐서 다시 부른다)."""
    return repo.build_proposal(doc_id, sections_md, reviewer)


def save_wiki(
    topic: Annotated[str, Field(description="위키 주제 (예: ODA LMS 구축 제안 노하우)")],
    markdown: Annotated[str, Field(description="위키 본문 마크다운. 요점·사례·주의점, 문장마다 근거 [DOC-0012 p.3]")],
    source_ids: Annotated[list[str], Field(description="출처 문서ID 목록")],
) -> dict:
    """주제 위키 페이지를 output/wiki/ 에 HTML로 저장한다. 출처 목록을 붙인다."""
    return repo.save_wiki(topic, markdown, source_ids)


TOOLS = [ingest_inbox, search_docs, get_document, analyze_rfp, match_company, similar_bids, build_proposal, save_wiki]
