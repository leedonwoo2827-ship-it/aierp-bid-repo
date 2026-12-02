"""업무 도구 — 솔루션마다 이 파일을 바꾼다.

규칙:
- 함수 하나 = MCP 도구 하나. 이름·docstring·타입 힌트가 그대로 AI에게 보인다.
- **인자 이름은 영문**(Claude API 규칙: 영문·숫자·_ . - 만). 한글 설명은 Field(description=...)로 단다.
- 숫자·판정은 여기서 코드로 계산한다. AI는 결과를 정리할 뿐이다.
- 데이터는 core.store 로만 읽고 쓴다.

아래는 템플릿 예시(요청 대장)다.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated

from pydantic import Field

from core import store

SHEET = "요청대장"


def stale_requests(days: int = 7) -> list[dict]:
    """접수 후 days일이 지났는데 '완료'가 아닌 요청 목록 (오래된 순)."""
    today = dt.date.today()
    out = []
    for r in store.read(SHEET):
        if r.get("상태") == "완료" or not r.get("접수일"):
            continue
        age = (today - dt.date.fromisoformat(str(r["접수일"])[:10])).days
        if age >= days:
            out.append({**r, "경과일": age})
    return sorted(out, key=lambda x: -x["경과일"])


def new_request(
    requester: Annotated[str, Field(description="요청자 이름")],
    content: Annotated[str, Field(description="요청 내용")],
    owner: Annotated[str, Field(description="담당자 (모르면 빈칸)")] = "",
) -> dict:
    """요청대장에 새 요청을 넣는다. 번호는 자동(R-YYMM-001)."""
    store.backup("new_request")
    rid = store.next_id(SHEET, f"R-{dt.date.today():%y%m}-")
    row = {"번호": rid, "접수일": dt.date.today().isoformat(), "요청자": requester,
           "내용": content, "담당자": owner, "상태": "접수"}
    return store.append_row(SHEET, row)


TOOLS = [stale_requests, new_request]
