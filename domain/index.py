"""색인 — SQLite FTS5, 한글 글자 2-gram.

- 청크 = 쪽 (docx·xlsx는 1,500자 단위 '가상 쪽'). 출처(문서ID, 쪽)를 함께 저장한다.
- 색인어: 한글은 글자 2-gram, 영문·숫자는 단어 그대로(소문자).
  → "계약서를"(조사 결합형), "LMS구축"(띄어쓰기 변형)도 찾힌다.
- 비교용 '단어 색인'(fts_word)도 함께 만든다: 공백·문장부호로 자른 어절 그대로 (paperless 기본 검색에 가까움).
- 주민번호 패턴은 색인 전에 뒤 6자리를 *로 바꾼다. 원문 텍스트도 마스킹된 것만 저장한다.
"""
from __future__ import annotations

import html
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "index.sqlite"

RRN = re.compile(r"(?<!\d)(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))\s?-\s?([1-4])(\d{6})(?!\d)")
TOKEN = re.compile(r"[가-힣]+|[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*")
JOSA = sorted(["에서는", "에서", "으로는", "으로", "에게", "까지", "부터", "이나", "처럼", "보다", "에는", "와의", "과의",
               "을", "를", "이", "가", "은", "는", "의", "에", "로", "와", "과", "도", "만"], key=len, reverse=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(
  doc_id TEXT PRIMARY KEY, path TEXT, sha256 TEXT UNIQUE, ext TEXT, pages INTEGER, text_mode TEXT,
  ocr_conf REAL, ocr_sec REAL, title TEXT, doc_type TEXT, prj_id TEXT, year INTEGER, issuer TEXT, ptype TEXT,
  country TEXT, version TEXT, is_final TEXT, has_pii TEXT, scope TEXT, status TEXT, mtime TEXT, added TEXT);
CREATE TABLE IF NOT EXISTS dups(path TEXT PRIMARY KEY, sha256 TEXT, doc_id TEXT);
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, doc_id TEXT, page INTEGER, text TEXT);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id, page);
CREATE TABLE IF NOT EXISTS paras(id INTEGER PRIMARY KEY, doc_id TEXT, page INTEGER, chapter TEXT, text TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_gram USING fts5(g, content='', tokenize='unicode61 remove_diacritics 0');
CREATE VIRTUAL TABLE IF NOT EXISTS fts_word USING fts5(w, content='', tokenize='unicode61 remove_diacritics 0');
CREATE TABLE IF NOT EXISTS vocab(word TEXT PRIMARY KEY);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def reset() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()


# ---------------------------------------------------------------- 텍스트 처리

def mask_pii(text: str) -> tuple[str, int]:
    """주민번호 뒤 6자리를 *로. (마스킹한 텍스트, 찾은 개수)"""
    n = len(RRN.findall(text))
    return RRN.sub(lambda m: f"{m.group(1)}-{m.group(2)}******", text), n


def grams(text: str, cross: bool = True) -> list[str]:
    """한글 2-gram + 영문·숫자 단어. cross=True면 띄어쓰기를 사이에 둔 한글 두 글자도 넣는다
    ('교육과정 설계' → '정설'도 색인 → '교육과정설계'로 찾힘, '제 안 요 청 서' → '제안'…도 색인)."""
    out = []
    prev = None  # (끝 위치, 마지막 글자) — 직전 한글 토큰
    for m in TOKEN.finditer(text):
        tok = m.group(0)
        if "가" <= tok[0] <= "힣":
            out += [tok] if len(tok) == 1 else [tok[i:i + 2] for i in range(len(tok) - 1)]
            gap = text[prev[0]:m.start()] if prev else ""
            if cross and prev and gap.isspace() and "\n" not in gap:
                out.append(prev[1] + tok[0])
            prev = (m.end(), tok[-1])
        else:
            out.append(tok.lower())
            prev = None
    return out


def rebuild_fts(con: sqlite3.Connection) -> int:
    """청크는 그대로 두고 색인(fts)만 다시 만든다 (색인 규칙을 바꿨을 때)."""
    con.execute("INSERT INTO fts_gram(fts_gram) VALUES('delete-all')")
    con.execute("INSERT INTO fts_word(fts_word) VALUES('delete-all')")
    n = 0
    for rid, text in con.execute("SELECT id, text FROM chunks").fetchall():
        con.execute("INSERT INTO fts_gram(rowid, g) VALUES (?,?)", (rid, " ".join(grams(text))))
        con.execute("INSERT INTO fts_word(rowid, w) VALUES (?,?)", (rid, text))
        n += 1
    con.commit()
    return n


def strip_josa(tok: str) -> str:
    if len(tok) >= 3:
        for j in JOSA:
            if tok.endswith(j) and len(tok) - len(j) >= 2:
                return tok[: -len(j)]
    return tok


def query_terms(q: str) -> list[str]:
    """검색어 → 핵심어 목록 (한글은 끝 조사 제거)."""
    out = []
    for tok in TOKEN.findall(q):
        out.append(strip_josa(tok) if "가" <= tok[0] <= "힣" else tok)
    return out


def _fts_quote(t: str) -> str:
    return '"' + t.replace('"', '""') + '"'


def gram_match(q: str) -> str:
    gs = []
    for t in query_terms(q):
        for g in grams(t, cross=False):
            if g not in gs:
                gs.append(g)
    return " AND ".join(_fts_quote(g) for g in gs)


def word_match(q: str) -> str:
    words = [w for w in re.findall(r"\w+", q)]
    return " AND ".join(_fts_quote(w) for w in words)


# ---------------------------------------------------------------- 넣기

def add_chunks(con: sqlite3.Connection, doc_id: str, pages: list[str]) -> None:
    for i, text in enumerate(pages, 1):
        cur = con.execute("INSERT INTO chunks(doc_id, page, text) VALUES (?,?,?)", (doc_id, i, text))
        rid = cur.lastrowid
        con.execute("INSERT INTO fts_gram(rowid, g) VALUES (?,?)", (rid, " ".join(grams(text))))
        con.execute("INSERT INTO fts_word(rowid, w) VALUES (?,?)", (rid, text))


def add_vocab(con: sqlite3.Connection, pages: list[str]) -> None:
    words = {w for p in pages for w in TOKEN.findall(p) if len(w) >= 2}
    con.executemany("INSERT OR IGNORE INTO vocab(word) VALUES (?)", [(w,) for w in words])


def vocab_ratio(con: sqlite3.Connection, pages: list[str]) -> float:
    """OCR 추정 신뢰도: 읽은 어절(2자 이상) 중 디지털 문서 어휘에 있는 비율."""
    words = [w for p in pages for w in TOKEN.findall(p) if len(w) >= 2]
    if not words:
        return 0.0
    hit = 0
    for w in words:
        if con.execute("SELECT 1 FROM vocab WHERE word=?", (w,)).fetchone() or \
           con.execute("SELECT 1 FROM vocab WHERE word=?", (strip_josa(w),)).fetchone():
            hit += 1
    return round(hit / len(words), 3)


# ---------------------------------------------------------------- 찾기

def _flex_pattern(term: str) -> str:
    """'LMS구축' → 'L\\s*M\\s*S\\s*구\\s*축' (띄어쓰기 무시하고 원문에서 위치 찾기)."""
    return r"\s*".join(re.escape(c) for c in term if not c.isspace())


def phrase_of(q: str) -> str:
    """검색어 전체(끝 조사 제거, 공백 제거) — 원문에 한 덩어리로 있는지 볼 때 쓴다."""
    toks = query_terms(q)
    return "".join(toks) if len(toks) > 1 else ""


def snippet(text: str, q: str, width: int = 70) -> str:
    terms = [t for t in query_terms(q) if t]
    spans = []
    phrase = phrase_of(q)
    pm = re.search(_flex_pattern(phrase), text, flags=re.I) if phrase else None
    if pm:  # 검색어 덩어리가 그대로 있으면 그 자리를 보여 준다
        spans.append((pm.start(), pm.end()))
    for t in terms:
        for m in re.finditer(_flex_pattern(t), text, flags=re.I):
            spans.append((m.start(), m.end()))
    flat = re.sub(r"\s+", " ", text)
    if not spans:
        return html.escape(flat[: width * 2]) + ("…" if len(flat) > width * 2 else "")
    # 원문(공백 그대로)에서 찾았으므로 원문 기준으로 자른다
    first = spans[0] if pm else min(spans)
    spans.sort()
    s0 = max(0, first[0] - width)
    e0 = min(len(text), first[1] + width)
    out, pos = [], s0
    for a, b in spans:
        if a < pos or b > e0:
            continue
        out.append(html.escape(text[pos:a]))
        out.append("<mark>" + html.escape(text[a:b]) + "</mark>")
        pos = b
    out.append(html.escape(text[pos:e0]))
    s = re.sub(r"\s+", " ", "".join(out)).strip()
    return ("…" if s0 > 0 else "") + s + ("…" if e0 < len(text) else "")


def search(q: str, filters: dict | None = None, limit: int = 20, mode: str = "gram",
           con: sqlite3.Connection | None = None) -> list[dict]:
    """mode='gram'(2-gram 색인) 또는 'word'(단어 색인, 비교용). 쪽 단위 결과."""
    con = con or connect()
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, "", False)}
    expr = gram_match(q) if mode == "gram" else word_match(q)
    if not expr:
        return []
    table, col = ("fts_gram", "g") if mode == "gram" else ("fts_word", "w")
    sql = f"""SELECT c.id, c.doc_id, c.page, c.text, d.title, d.doc_type, d.year, d.prj_id, d.issuer, d.ptype,
                     d.is_final, d.text_mode, d.path, bm25({table}) AS score
              FROM {table} JOIN chunks c ON c.id = {table}.rowid JOIN docs d ON d.doc_id = c.doc_id
              WHERE {table} MATCH ?"""
    args: list = [expr]
    if filters.get("doc_type"):
        sql += " AND d.doc_type = ?"
        args.append(filters["doc_type"])
    if filters.get("issuer"):
        sql += " AND d.issuer LIKE ?"
        args.append(f"%{filters['issuer']}%")
    if filters.get("year"):
        sql += " AND d.year = ?"
        args.append(int(filters["year"]))
    if filters.get("ptype"):
        sql += " AND d.ptype = ?"
        args.append(filters["ptype"])
    if filters.get("final_only"):
        sql += " AND d.is_final = 'Y'"
    if filters.get("prj_ids") is not None:
        ids = list(filters["prj_ids"]) or ["-"]
        sql += f" AND d.prj_id IN ({','.join('?' * len(ids))})"
        args += ids
    sql += " ORDER BY score LIMIT 400"
    rows = con.execute(sql, args).fetchall()
    terms = query_terms(q)
    out = []
    for r in rows:
        # 띄어쓰기 무시한 원문 일치에 가산점 → 2-gram이 흩어져 맞은 쪽은 뒤로
        exact = all(re.search(_flex_pattern(t), r["text"], flags=re.I) for t in terms)
        ph = phrase_of(q)
        whole = bool(ph) and re.search(_flex_pattern(ph), r["text"], flags=re.I) is not None
        out.append({"doc_id": r["doc_id"], "page": r["page"], "title": r["title"], "doc_type": r["doc_type"],
                    "year": r["year"], "prj_id": r["prj_id"], "issuer": r["issuer"], "ptype": r["ptype"],
                    "is_final": r["is_final"], "text_mode": r["text_mode"], "path": r["path"],
                    "exact": exact, "score": round(-r["score"] + (10 if exact else 0) + (20 if whole else 0), 3),
                    "snippet": snippet(r["text"], q)})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def count_docs(q: str, mode: str, con: sqlite3.Connection) -> set[str]:
    """검색어에 걸리는 문서ID 집합 (측정용)."""
    expr = gram_match(q) if mode == "gram" else word_match(q)
    if not expr:
        return set()
    table = "fts_gram" if mode == "gram" else "fts_word"
    rows = con.execute(f"SELECT DISTINCT c.doc_id FROM {table} JOIN chunks c ON c.id={table}.rowid WHERE {table} MATCH ?",
                       (expr,)).fetchall()
    return {r[0] for r in rows}
