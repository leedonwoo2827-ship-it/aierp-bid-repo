// 정적 데모(서버 없음) — /api/* 호출을 미리 뽑아 둔 JSON으로 대신한다.
// 검색은 브라우저 안에서 같은 한글 2-gram 방식으로 실제로 돈다. AI 채팅은 실제로 나눈 대화 기록을 다시 보여 준다.
(() => {
  const _fetch = window.fetch.bind(window);
  const cache = {};
  const data = (f) => (cache[f] = cache[f] || _fetch("/data/" + f).then((r) => r.json()));
  const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
  const off = (what) => json({ detail: `데모(가상 데이터)에서는 ${what}이(가) 꺼져 있습니다` }, 400);

  // ---------------- 화면 손질: 안내 띠, 저장·업로드·고치기 숨김
  const css = document.createElement("style");
  css.textContent = `#demoBar{background:#1b3a5c;color:#fff;font-size:12px;padding:3px 10px;border-radius:999px;margin-left:10px;white-space:nowrap}
    #demoBar b{color:#c6f432} #mode [data-mode=fix]{display:none} .brand b#title{white-space:nowrap} @media (max-width:760px){#demoBar .dtxt{display:none} #subtitle{display:none}} .top-actions label{display:none} #provider option[value=codex]{display:none}`;
  document.head.appendChild(css);
  document.addEventListener("DOMContentLoaded", () => {
    const b = document.createElement("span");
    b.id = "demoBar";
    b.title = "데이터는 모두 가상입니다. 검색은 실제로 동작합니다. 저장·올리기는 꺼져 있고, AI 채팅은 실제로 나눈 대화 기록을 다시 보여 줍니다.";
    b.innerHTML = "<b>시연판</b><span class='dtxt'> 가상 데이터 · 검색 실제 동작 · 채팅은 실제 대화 다시 보기</span>";
    (document.querySelector(".brand") || document.body).appendChild(b);
  });

  // ---------------- 링크(원본 열기·산출물 받기·엑셀 받기)를 정적 파일로
  document.addEventListener("click", async (e) => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    const h = a.getAttribute("href");
    let m;
    if ((m = h.match(/^\/api\/x\/file\/([^#?]+)(#.*)?$/))) {
      e.preventDefault();
      const docs = await data("docs.json");
      const d = docs[decodeURIComponent(m[1])];
      if (d && d.file) window.open("/files/" + d.file + (m[2] || ""), "_blank");
      else alert("이 원본은 시연판에 없습니다");
    } else if ((m = h.match(/^\/api\/x\/output\/(.+)$/))) {
      e.preventDefault();
      const outs = await data("outputs.json");
      const o = outs.find((x) => x.name === decodeURI(m[1]));
      if (o) { if (o.name.endsWith(".html")) window.open("/outputs/" + o.file, "_blank"); else { const l = document.createElement("a"); l.href = "/outputs/" + o.file; l.download = o.name.split("/").pop(); l.click(); } }
    } else if (h === "/api/download") {
      e.preventDefault();
      const l = document.createElement("a"); l.href = "/data/workbook.xlsx"; l.download = "문서리포_가상데이터.xlsx"; l.click();
    }
  }, true);

  // ---------------- 한글 2-gram 검색 (domain/index.py 와 같은 규칙)
  const TOKEN = /[가-힣]+|[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*/g;
  const JOSA = ["에서는", "에서", "으로는", "으로", "에게", "까지", "부터", "이나", "처럼", "보다", "에는", "와의", "과의",
    "을", "를", "이", "가", "은", "는", "의", "에", "로", "와", "과", "도", "만"].sort((a, b) => b.length - a.length);
  const isKo = (c) => c >= "가" && c <= "힣";
  function grams(text, cross = true) {
    const out = [];
    let prev = null, m;
    TOKEN.lastIndex = 0;
    while ((m = TOKEN.exec(text))) {
      const t = m[0];
      if (isKo(t[0])) {
        if (t.length === 1) out.push(t); else for (let i = 0; i < t.length - 1; i++) out.push(t.slice(i, i + 2));
        if (cross && prev) { const gap = text.slice(prev[0], m.index); if (/^[ \t ]+$/.test(gap)) out.push(prev[1] + t[0]); }
        prev = [m.index + t.length, t[t.length - 1]];
      } else { out.push(t.toLowerCase()); prev = null; }
    }
    return out;
  }
  const stripJosa = (t) => { if (t.length >= 3) for (const j of JOSA) if (t.endsWith(j) && t.length - j.length >= 2) return t.slice(0, -j.length); return t; };
  const queryTerms = (q) => (q.match(TOKEN) || []).map((t) => (isKo(t[0]) ? stripJosa(t) : t));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const flex = (term) => new RegExp([...term].filter((c) => !/\s/.test(c)).map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s*"), "gi");

  function snippet(text, q, width = 70) {
    const terms = queryTerms(q).filter(Boolean);
    const spans = [];
    const phrase = terms.length > 1 ? terms.join("") : "";
    let first = null;
    if (phrase) { const pm = flex(phrase).exec(text); if (pm) { first = [pm.index, pm.index + pm[0].length]; spans.push(first); } }
    for (const t of terms) { const re = flex(t); let m; while ((m = re.exec(text))) { spans.push([m.index, m.index + m[0].length]); if (!m[0]) break; } }
    if (!spans.length) return esc(text.replace(/\s+/g, " ").slice(0, width * 2));
    first = first || spans.reduce((a, b) => (b[0] < a[0] ? b : a));
    spans.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const s0 = Math.max(0, first[0] - width), e0 = Math.min(text.length, first[1] + width);
    let out = "", pos = s0;
    for (const [a, b] of spans) { if (a < pos || b > e0) continue; out += esc(text.slice(pos, a)) + "<mark>" + esc(text.slice(a, b)) + "</mark>"; pos = b; }
    out += esc(text.slice(pos, e0));
    return (s0 > 0 ? "…" : "") + out.replace(/\s+/g, " ").trim() + (e0 < text.length ? "…" : "");
  }

  let IDX = null;
  async function index() {
    if (IDX) return IDX;
    const [chunks, docs, facets] = await Promise.all([data("chunks.json"), data("docs.json"), data("facets.json")]);
    IDX = { docs, facets, chunks: chunks.map((c) => ({ ...c, g: null })) };
    return IDX;
  }
  async function search(q, f) {
    const X = await index();
    const need = [...new Set(queryTerms(q).flatMap((t) => grams(t, false)))];
    if (!need.length) return [];
    const won = new Set(X.facets.won_prj);
    const terms = queryTerms(q);
    const phrase = terms.length > 1 ? terms.join("") : "";
    const out = [];
    for (const c of X.chunks) {
      const d = X.docs[c.d];
      if (f.doc_type && d.doc_type !== f.doc_type) continue;
      if (f.issuer && !(d.issuer || "").includes(f.issuer)) continue;
      if (f.year && String(d.year) !== String(f.year)) continue;
      if (f.final_only && d.is_final !== "Y") continue;
      if (f.won_only && !won.has(d.prj_id)) continue;
      if (!c.g) { c.g = new Map(); for (const g of grams(c.t)) c.g.set(g, (c.g.get(g) || 0) + 1); }
      if (!need.every((g) => c.g.has(g))) continue;
      const tf = need.reduce((s, g) => s + Math.log(1 + c.g.get(g)), 0);
      const exact = terms.every((t) => flex(t).test(c.t));
      const whole = phrase && flex(phrase).test(c.t);
      out.push({ doc_id: c.d, page: c.p, title: d.title, doc_type: d.doc_type, year: d.year, prj_id: d.prj_id, is_final: d.is_final,
        text_mode: d.text_mode, path: d.path, score: tf + (exact ? 10 : 0) + (whole ? 20 : 0), snippet: snippet(c.t, q) });
    }
    return out.sort((a, b) => b.score - a.score);
  }

  // ---------------- 시트 필터 (core/store.filter_rows 와 같음)
  function filterRows(rows, where, q) {
    if (where) rows = rows.filter((r) => Object.entries(where).every(([k, v]) => v === "" || v == null || String(r[k] ?? "") === String(v)));
    if (q) { const ql = q.toLowerCase(); rows = rows.filter((r) => Object.values(r).some((v) => v != null && String(v).toLowerCase().includes(ql))); }
    return rows;
  }

  // ---------------- 채팅 다시 보기
  function sse(events, delay = 450) {
    const enc = new TextEncoder();
    return new Response(new ReadableStream({
      async start(ctl) {
        for (const ev of events) { await new Promise((r) => setTimeout(r, ev.kind === "tool" ? delay : delay * 1.6)); ctl.enqueue(enc.encode("data: " + JSON.stringify(ev) + "\n\n")); }
        ctl.close();
      },
    }), { headers: { "Content-Type": "text/event-stream" } });
  }

  window.fetch = async (input, opts = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const p = decodeURIComponent(url.pathname), qs = url.searchParams, method = (opts.method || "GET").toUpperCase();
    if (!p.startsWith("/api/")) return _fetch(input, opts);
    try {
      if (p === "/api/config") return json({ ...(await data("config.json")), session: "demo" });
      if (p === "/api/dashboard") return json(await data("dashboard.json"));
      let m;
      if ((m = p.match(/^\/api\/sheet\/(.+?)\/row$/))) return off("저장");
      if ((m = p.match(/^\/api\/sheet\/(.+)$/))) {
        const map = await data("sheets.json");
        const rows = filterRows(await data(map[m[1]]), qs.get("where") ? JSON.parse(qs.get("where")) : null, qs.get("q"));
        return json({ rows, total: rows.length });
      }
      if (p === "/api/upload" || p === "/api/x/rfp") return off("올리기");
      if (p === "/api/x/facets") { const f = await data("facets.json"); return json(f); }
      if (p === "/api/x/search") {
        const f = { doc_type: qs.get("doc_type"), issuer: qs.get("issuer"), year: qs.get("year"), final_only: qs.get("final_only") === "true", won_only: qs.get("won_only") === "true" };
        const r = await search(qs.get("q") || "", f);
        return json({ query: qs.get("q"), count: Math.min(r.length, Number(qs.get("limit") || 30)), results: r.slice(0, Number(qs.get("limit") || 30)) });
      }
      if ((m = p.match(/^\/api\/x\/doc\/(.+)$/))) {
        const X = await index();
        const page = qs.get("page") ? Number(qs.get("page")) : null;
        return json({ meta: X.docs[m[1]], pages: X.chunks.filter((c) => c.d === m[1] && (!page || c.p === page)).map((c) => ({ page: c.p, text: c.t })) });
      }
      if (p === "/api/x/rfps") return json(await data("rfps.json"));
      if ((m = p.match(/^\/api\/x\/rfp\/(.+)$/))) return json(await data("rfp_" + m[1] + ".json"));
      if (p === "/api/x/outputs") return json(await data("outputs.json"));
      if (p === "/api/chat" && method === "POST") {
        const body = JSON.parse(opts.body || "{}");
        const chats = await data("chats.json");
        const norm = (s) => s.replace(/\s+/g, "");
        const c = chats.find((x) => norm(x.question) === norm(body.message)) || chats.find((x) => norm(body.message).includes(norm(x.question).slice(0, 8)));
        if (!c) return sse([{ kind: "text", text: "시연판에서는 AI를 새로 부르지 않습니다. 아래 예시 질문을 누르면 **실제로 나눈 대화 기록**을 다시 보여 드립니다. 검색 탭은 실제로 동작합니다." }], 200);
        return sse([{ kind: "info", text: `녹화된 실제 대화 · ${c.recorded} · 실제 소요 ${c.seconds}초` }, ...c.events]);
      }
      return json({ detail: "시연판에 없는 기능입니다: " + p }, 404);
    } catch (err) {
      return json({ detail: String(err.message || err) }, 400);
    }
  };
})();
