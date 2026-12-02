// 검색 탭 — 한글 2-gram 색인 검색. 스니펫 강조, 필터, 원본 쪽 열기.
(() => {
  const { api, esc } = window.ERP;
  if (!document.querySelector('link[href="/ext/ext.css"]')) {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = "/ext/ext.css"; document.head.appendChild(l);
  }
  const EXAMPLES = ["계약서를", "LMS구축", "베트남 결과보고서", "현지 파트너 3단계", "Kirkpatrick", "주민등록번호"];
  let F = null;
  const state = { q: "", doc_type: "", issuer: "", year: "", final_only: false, won_only: false };

  async function render(main, arg) {
    if (!F) F = await api("/api/x/facets");
    if (arg && arg.q) state.q = arg.q;
    const opt = (list, v, all) => `<option value="">${all}</option>` + list.map((x) => `<option ${String(x) === String(v) ? "selected" : ""}>${esc(x)}</option>`).join("");
    main.innerHTML = `<h2>검색</h2>
      <p class="desc">문서 ${F.docs.toLocaleString()}건 · ${F.pages.toLocaleString()}쪽 (스캔본 OCR ${F.ocr_pages}쪽) · 조사·띄어쓰기가 달라도 찾습니다 (한글 2-gram 색인)</p>
      <div class="x-filters">
        <input type="search" id="xq" placeholder="검색어 (예: 계약서를, LMS구축)" value="${esc(state.q)}">
        <select id="xt">${opt(F.doc_types, state.doc_type, "문서종류 전체")}</select>
        <select id="xi">${opt(F.issuers, state.issuer, "발주처 전체")}</select>
        <select id="xy">${opt(F.years, state.year, "연도 전체")}</select>
        <label class="ck"><input type="checkbox" id="xf" ${state.final_only ? "checked" : ""}>최종본만</label>
        <label class="ck"><input type="checkbox" id="xw" ${state.won_only ? "checked" : ""}>수주건만</label>
        <button class="btn primary" id="xgo">찾기</button>
      </div>
      <div class="x-cta" style="margin-bottom:12px">${EXAMPLES.map((x) => `<button class="chip" data-ex="${esc(x)}">${esc(x)}</button>`).join("")}</div>
      <div id="xres"></div>`;
    const go = () => {
      state.q = main.querySelector("#xq").value.trim();
      state.doc_type = main.querySelector("#xt").value;
      state.issuer = main.querySelector("#xi").value;
      state.year = main.querySelector("#xy").value;
      state.final_only = main.querySelector("#xf").checked;
      state.won_only = main.querySelector("#xw").checked;
      run(main);
    };
    main.querySelector("#xgo").onclick = go;
    main.querySelector("#xq").onkeydown = (e) => e.key === "Enter" && go();
    for (const b of main.querySelectorAll("[data-ex]")) b.onclick = () => { main.querySelector("#xq").value = b.dataset.ex; go(); };
    if (state.q) await run(main);
  }

  async function run(main) {
    const box = main.querySelector("#xres");
    if (!state.q) { box.innerHTML = ""; return; }
    box.innerHTML = `<p class="muted">찾는 중…</p>`;
    const p = new URLSearchParams({ q: state.q, doc_type: state.doc_type, issuer: state.issuer, year: state.year,
      final_only: state.final_only, won_only: state.won_only, limit: 30 });
    const t0 = performance.now();
    const d = await api("/api/x/search?" + p);
    const ms = Math.round(performance.now() - t0);
    if (!d.results.length) { box.innerHTML = `<p class="muted">결과 없음 — 리포에 자료가 없거나 검색어를 바꿔 보세요.</p>`; return; }
    const isPdf = (h) => h.path.toLowerCase().endsWith(".pdf");
    box.innerHTML = `<p class="muted small">${d.count}건 (쪽 단위) · ${ms}ms</p><div class="x-hits">` + d.results.map((h) => `
      <div class="x-hit" data-doc="${esc(h.doc_id)}" data-page="${h.page}">
        <div class="t">${esc(h.title || h.doc_id)}</div>
        <div><span class="x-badge">${esc(h.doc_id)} p.${h.page}</span><span class="x-badge">${esc(h.doc_type)}</span>
          ${h.year ? `<span class="x-badge">${h.year}</span>` : ""}
          ${h.text_mode === "OCR" ? `<span class="x-badge ocr">스캔본 · OCR</span>` : ""}
          ${h.is_final === "Y" ? `<span class="x-badge ok">최종본</span>` : `<span class="x-badge">이전 버전</span>`}
          ${h.prj_id ? `<span class="x-badge">${esc(h.prj_id)}</span>` : ""}</div>
        <div class="s">${h.snippet}</div>
        <div class="a"><a class="btn ghost" target="_blank" href="/api/x/file/${encodeURIComponent(h.doc_id)}${isPdf(h) ? "#page=" + h.page : ""}">원본 열기${isPdf(h) ? " (p." + h.page + ")" : ""}</a>
          <button class="btn ghost" data-txt>쪽 글자 보기</button>
          <span class="muted small" style="align-self:center">${esc(h.path)}</span></div>
      </div>`).join("") + `</div>`;
    for (const b of box.querySelectorAll("[data-txt]")) b.onclick = async () => {
      const card = b.closest(".x-hit");
      const old = card.querySelector(".x-page");
      if (old) { old.remove(); return; }
      const r = await api(`/api/x/doc/${card.dataset.doc}?page=${card.dataset.page}`);
      const div = document.createElement("div");
      div.className = "x-page";
      div.textContent = (r.pages[0] || {}).text || "";
      card.appendChild(div);
    };
  }
  window.ERP_TABS.search = render;
})();
