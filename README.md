# AI ERP 템플릿 — 업무 대장 + 옆에 AI 담당자

엑셀 한 권으로 도는 업무 대장(ERP) 화면 옆에, 로컬 Claude Code / Codex 채팅(구독 로그인)을 붙인 틀입니다.
솔루션 한 건 = **ERP 앱 + MCP 서버 + 스킬**.

이 폴더는 허브의 `scripts/new_solution.py`가 새 솔루션 폴더로 복사합니다. 그대로도 돌아갑니다 (예시: 요청 대장).

## 솔루션마다 바꾸는 곳
| 파일 | 내용 |
|---|---|
| `solution.json` | 제목, 통합문서 이름, 시트·열·key·상태값, 대시보드 카드(`recent_days`, `this_month`, `where`), 도구 폼, 채팅 예시 문장, 포트 |
| `domain/tools.py` | 업무 도구. 함수 하나 = MCP 도구 하나. **인자 이름은 영문**, 한글 설명은 `Field(description=)` |
| `.claude/skills/<이름>/SKILL.md` | 업무 절차 |
| `sample-data/make_sample.py` | 가정 데이터 |
| `_context/가정서.md` | 업무 가정 |

## 공통 엔진 (되도록 안 고침)
| 폴더 | 내용 |
|---|---|
| `core/store.py` | 엑셀 읽기·쓰기·백업·집계 (모든 데이터 접근은 여기로) |
| `core/tools_common.py` | 공통 MCP 도구: list_sheets, read_sheet, summarize, update_row, append_row, add_column |
| `app/server.py`, `app/static/` | 본체 화면 (FastAPI + 빌드 없는 HTML/JS) |
| `app/chat.py` | 채팅 패널: Claude Code `-p --output-format stream-json` / `codex exec --json`, 프롬프트는 stdin, 세션 이어 가기, 고치기 모드 전 git 스냅샷 |
| `mcp_server/server.py` | MCP 서버 (Python `mcp` 2.x `MCPServer`) |

## 채팅 모드
- **묻기:** 허용 도구 = erp MCP + Skill. 파일을 못 고친다.
- **고치기:** + Read/Edit/Write, `--permission-mode acceptEdits`. 시작 전에 데이터 백업과 git 커밋.
