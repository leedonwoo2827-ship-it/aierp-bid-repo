# 문서 리포 PoC — 오프라인 문서 디지털 리포관리 + 케이스 스터디 1: 제안서 초안

종이·스캔·파일로 흩어진 문서를 **한 리포에 넣고 내용까지 검색**합니다(Windows 내장 한국어 OCR + 한글 2-gram 색인). 쌓인 문서는 **근거가 붙은 지식**(RAG 답변, 주제 위키)이 되고, 새 제안요청서(RFP)를 넣으면 **우리 회사 제안서 초안(.docx)**이 됩니다.

- Docker 없이 Windows PC 한 대에서 돕니다 (Python + SQLite FTS5).
- 숫자·자격 판정·표는 코드가 계산하고, AI는 문장만 씁니다. 문장마다 근거 `[문서ID p.쪽]`를 붙입니다.
- **데이터는 모두 가상입니다.** 회사·기관 이름에 "(가상)"을 붙였고, 사람 이름은 지어낸 이름, 주민번호는 형식만 맞춘 가짜 값입니다.

## 실행
```
git clone (이 저장소)
setup.bat     # Python 가상환경, 라이브러리, 가상 데이터 생성 + 수집·OCR·색인 (처음 한 번, 5분 안팎)
run.bat       # 브라우저가 열림 (http://127.0.0.1:8700)
```
필요: Windows 10/11, Python 3.11 이상, Windows 한국어 OCR(설정 → 언어 → 한국어 → 광학 문자 인식), 채팅을 쓰려면 Claude Code 또는 Codex 로그인.

## 화면
| 탭 | 하는 일 |
|---|---|
| 대시보드 | 문서 수, OCR 쪽수, 검토필요, 사업유형·연도별 제안, 수주 |
| 검색 | 조사·띄어쓰기가 달라도 찾음("계약서를", "LMS구축"). 스캔본 속 글자도 찾음. 원본 쪽 열기 |
| 새 제안서 | RFP 올리기 → 분석표 → 자격요건 충족표 → 비슷한 과거 제안 → AI 초안 → 내려받기 |
| 문서대장·제안대장·회사프로필·문단은행·생성이력·검색로그 | 통합문서(`data/문서리포.xlsx`) 시트 |
| 오른쪽 AI 담당자 | 로컬 Claude Code/Codex. 리포 도구(MCP)와 스킬로 근거를 찾아 답하고 초안을 씁니다 |

## 폴더
| 위치 | 내용 |
|---|---|
| `inbox/` | 수집함. 여기에 넣고 `ingest_inbox`(또는 새 제안서 탭 올리기)를 하면 적재됨 |
| `data/` | 통합문서(.xlsx), 색인(`index.sqlite`), OCR 정답 텍스트(측정용), 가상 데이터 정답표 |
| `output/` | 제안서 초안(.docx·.md), RFP 분석표·Go/No-Go 메모, 과거 제안 비교표, 주제 위키(.html), 질의응답 예시 |
| `domain/` | `ingest.py`(수집·추출·분류) · `ocr.py`(Windows OCR) · `index.py`(2-gram 색인·검색·마스킹) · `repo.py`(RFP 분석·자격 판정·유사 제안·조립·위키) · `tools.py`(MCP 도구) · `routes.py`·`static/`(추가 탭) |
| `.claude/skills/` | `new-proposal`(RFP → 제안서 초안) · `doc-answer`(근거 붙여 답하기) · `wiki-writer`(주제 위키) |
| `poc/` | `measure.py` → `results.json`(측정), `demo_outputs.py`(시연 산출물), `shots.py`(화면 캡처) |
| `sample-data/` | 가상 데이터 생성기 (제안 40건, 문서 216개, 종이 스캔본 36개·113쪽) |

## MCP 도구
`ingest_inbox` · `search_docs` · `get_document` · `analyze_rfp` · `match_company` · `similar_bids` · `build_proposal` · `save_wiki` + 공통(`list_sheets`, `read_sheet`, `summarize`, `update_row` …)

## PoC 측정 (가상 데이터, 업무용 PC 1대 · `poc/results.json`)
| 항목 | 결과 |
|---|---|
| 한글 OCR 정확도 (Windows 내장) | 전체 91.9% · 300dpi 92.6% · 200dpi 93.6% · 150dpi 89.4% (어절 정렬 CER) |
| 처리 속도 | OCR 0.56초/쪽, 디지털 0.005초/쪽 → 50만 쪽 전부 스캔본이어도 PC 1대 약 78시간 |
| 한글 검색 10개 검색어 | 2-gram 색인 재현율 100% · 단어 색인 48% (조사 결합형·띄어쓰기 변형 5개 0건) |
| 자동 분류 (216건) | 문서종류·제안건 연결·최종본 판정 100%, 중복 2/2 검출 |
| 개인정보 | 주민번호 문서 3/3 판정, 색인·검색 노출 0건 |
| 근거 대조 | 초안·위키 근거 27곳 표본 모두 원문 일치 |

## 공통 엔진 (템플릿)
`core/`(엑셀 저장소·공통 도구), `app/`(화면·채팅), `mcp_server/`는 허브 템플릿 공통입니다.
이 솔루션에서 템플릿에 **추가 탭 확장 지점**을 넣었습니다: `solution.json`의 `tabs` + `domain/routes.py`(→ `/api/x`) + `domain/static/*.js`(→ `/ext`).
