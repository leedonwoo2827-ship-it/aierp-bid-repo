// 새 제안서 탭 — RFP 올리기 → 분석표 → 자격요건 충족표 → 비슷한 과거 제안 → AI 초안 → 내려받기
(() => {
  const { api, esc, fmt, toast } = window.ERP;
  if (!document.querySelector('link[href="/ext/ext.css"]')) {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = "/ext/ext.css"; document.head.appendChild(l);
  }
  let CUR = null;
  const badge = (v) => `<span class="x-badge ${v === "충족" || v === "수주" ? "ok" : v === "미충족" || v === "탈락" ? "bad" : "warn"}">${esc(v)}</span>`;

  async function render(main, arg) {
    if (arg && arg.doc) CUR = arg.doc;
    const list = await api("/api/x/rfps");
    if (!CUR && list.length) CUR = list[list.length - 1].doc_id;
    main.innerHTML = `<h2>새 제안서</h2>
      <p class="desc">RFP를 올리면 분석표·자격요건 충족표·비슷한 과거 제안이 바로 나옵니다 (코드 계산). 장별 본문은 AI 담당자가 근거를 붙여 쓰고, 표는 코드가 채워 .docx로 조립합니다.</p>
      <div class="x-steps"><span class="on">1 RFP 올리기</span><span class="on">2 분석</span><span class="on">3 자격요건</span><span class="on">4 비슷한 과거 제안</span><span>5 AI 초안 (채팅)</span><span>6 내려받기</span></div>
      <div class="formcard x-cta">
        <label class="btn">RFP 파일 올리기<input type="file" id="xf" accept=".pdf,.docx,.hwpx,.jpg,.png" hidden></label>
        <select id="xsel" style="border:1px solid var(--line);border-radius:10px;padding:7px 10px;min-width:320px">
          ${list.map((r) => `<option value="${esc(r.doc_id)}" ${r.doc_id === CUR ? "selected" : ""}>${esc(r.doc_id)} · ${esc(r.title)}</option>`).join("") || "<option>(올린 RFP 없음)</option>"}
        </select>
        <span class="muted small" id="xmsg"></span>
      </div>
      <div id="xbody"></div>`;
    main.querySelector("#xsel").onchange = (e) => { CUR = e.target.value; body(main); };
    main.querySelector("#xf").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      main.querySelector("#xmsg").textContent = "읽는 중 (글자 추출·분류·색인)…";
      const fd = new FormData();
      fd.append("file", f);
      const r = await fetch("/api/x/rfp", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) { toast("올리기 실패: " + d.detail); main.querySelector("#xmsg").textContent = ""; return; }
      CUR = d.doc_id;
      toast(`${d.doc_id}로 등록`);
      render(main);
    };
    if (CUR) await body(main);
  }

  async function body(main) {
    const box = main.querySelector("#xbody");
    box.innerHTML = `<p class="muted">분석 중…</p>`;
    let d;
    try { d = await api(`/api/x/rfp/${encodeURIComponent(CUR)}`); } catch (e) { box.innerHTML = `<div class="msg error">${esc(e.message)}</div>`; return; }
    const a = d.analysis, m = d.match;
    const outs = await api("/api/x/outputs");
    box.innerHTML = `
      <div class="x-grid">
        <div class="card x-sec"><h3>2. RFP 분석표</h3><table>
          <tr><th>사업명</th><td>${esc(a["사업명"])}</td></tr><tr><th>발주기관</th><td>${esc(a["발주기관"])}</td></tr>
          <tr><th>사업예산</th><td>${a["사업예산(원)"] ? fmt(a["사업예산(원)"], "won") : "확인 필요"}</td></tr>
          <tr><th>사업기간</th><td>${a["사업기간(개월)"] || "-"}개월</td></tr>
          <tr><th>기술:가격</th><td>${esc(a["기술:가격 비율"] || "-")}${a["기술평가 하한"] ? ` · 기술 ${a["기술평가 하한"]}점 미만 제외` : ""}</td></tr>
          <tr><th>제출 마감</th><td>${esc(a["제출 마감"] || "-")}</td></tr><tr><th>사업유형(추정)</th><td>${esc(a["사업유형(추정)"])}</td></tr></table>
          <h3 style="margin-top:12px">평가항목 (배점순)</h3><table><tr><th>평가항목</th><th>배점</th><th>수주 제안서 근거 후보</th></tr>
          ${m["평가항목별 근거 후보"].map((e) => `<tr><td>${esc(e["평가항목"])}</td><td class="num">${e["배점"]}</td><td class="muted small">${esc(e["수주 제안서 근거 후보"])}</td></tr>`).join("")}</table></div>
        <div class="card x-sec"><h3>3. 자격요건 충족표 <span class="muted small">(코드 판정 · Go/No-Go는 사람이)</span></h3>
          <div class="x-sum">${esc(m["요약"])}</div><table><tr><th>요건</th><th>판정</th><th>근거·비고</th></tr>
          ${m["자격요건 충족표"].map((t) => `<tr><td>${esc(t["요건"])}</td><td>${badge(t["판정"])}</td><td class="small">${esc(t["비고"])}<br><span class="muted">${esc(t["근거"])}</span></td></tr>`).join("")}</table></div>
      </div>
      <div class="card x-sec" style="margin-top:12px"><h3>4. 비슷한 과거 제안</h3><table><tr><th>제안건</th><th>사업명</th><th>결과</th><th>기술점수</th><th>평가의견</th><th>최종 제안서</th></tr>
        ${d.similar.map((s) => `<tr><td>${esc(s["제안건ID"])}</td><td>${esc(s["사업명"])}</td><td>${badge(s["결과"])}</td><td class="num">${s["기술점수"] ?? "-"}</td><td class="small">${esc(s["평가의견"] || "")}</td><td><a target="_blank" href="/api/x/file/${esc(s["최종 제안서"])}">${esc(s["최종 제안서"])}</a></td></tr>`).join("")}</table></div>
      <div class="card x-sec" style="margin-top:12px"><h3>5. AI 초안 · 6. 내려받기</h3>
        <div class="x-cta"><button class="btn primary" id="xai">AI 담당자에게 초안 맡기기</button>
        <span class="muted small">오른쪽 채팅에서 new-proposal 절차로 장별 본문을 쓰고 build_proposal로 .docx를 만듭니다.</span></div>
        <table style="margin-top:10px"><tr><th>산출 파일</th><th>시각</th><th></th></tr>
        ${outs.slice(0, 12).map((o) => `<tr><td>${esc(o.name)} ${o.rfp === CUR ? '<span class="x-badge ok">이 RFP</span>' : ""}</td><td class="small muted">${esc(o.time)}</td><td><a href="/api/x/output/${encodeURI(o.name)}" ${o.name.endsWith(".html") ? 'target="_blank"' : ""}>받기</a></td></tr>`).join("") || `<tr><td colspan=3 class="muted">아직 없음</td></tr>`}</table></div>`;
    box.querySelector("#xai").onclick = () => {
      document.querySelector(".layout").classList.remove("nochat", "mainoff");
      window.ERP.send(`${CUR} RFP로 우리 회사 제안서 초안 만들어 줘. new-proposal 절차대로 하고, 문장마다 근거를 붙여서 build_proposal로 docx까지 만들어 줘.`);
    };
  }
  window.ERP_TABS.proposal = render;
})();
