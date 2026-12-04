/* Task-oriented Cockpit screens composed from the existing, API-backed views.
   Navigation is reduced to 4 screens — Criar, Biblioteca, Canais, Configurações —
   with everything else (visão geral, resultados, jobs, notificações, logs e Growth OS)
   folded into Sistema (design: MoneyPrinter Cockpit UI canvas, "4 telas no lugar de 14"). */
window.CockpitFlow = (function () {
  const V = window.CKV;
  const D = window.CK;
  const esc = value => String(value == null ? "" : value).replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));

  /* ── Criar: a conversa é a coluna principal; "Em produção" é o painel lateral ── */
  function criar(scope) {
    return {
      actions: `<span class="chat-history-anchor"><button class="tb" type="button" id="assistantChatHistory" data-pop="assistantChatHistoryPop" aria-controls="assistantChatHistoryPop" aria-label="Histórico de conversas" title="Histórico de conversas"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/></svg></button>
        <div class="pop to-right chat-history-pop" id="assistantChatHistoryPop"></div></span>
        <button class="tb" type="button" id="assistantChatNewChat" aria-label="Nova conversa" title="Nova conversa"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></button>`,
      main: V.assistantChat(),
      aside: `<h2 class="insp-title">Em produção</h2>
        <div class="insp-stack" id="criarInspectorBody"><div class="insp-empty">Nada em andamento agora.</div></div>
        <button class="insp-link" type="button" data-view="producoes">Ver todos os vídeos</button>`,
    };
  }

  /* ── Biblioteca: vídeos prontos, em produção e publicados em uma única grade ── */
  // Frosted chips on the thumbnail, as in the canvas (Biblioteca.dc.html).
  const STATUS_STYLE = {
    "Em produção": "background:rgba(255,255,255,.92);color:#0066CC",
    Pausado: "background:rgba(255,255,255,.92);color:#A34A00",
    Pronto: "background:rgba(255,255,255,.92);color:#1A7F37",
    Publicado: "background:rgba(29,29,31,.78);color:#FFFFFF",
  };
  let bibSearchTerm = "";
  function bibliotecaItems() {
    const pending = (D.PENDING_JOBS || []).map(j => ({
      kind: "job", id: j.id, title: j.subject || "Vídeo sem tema",
      status: j.state === "failed" || j.state === "interrupted" ? "Pausado" : "Em produção",
      meta: `${j.format === "long" ? "Vídeo longo" : "Short"}${j.error ? " · " + j.error : ""}`,
      format: j.format, raw: j,
    }));
    const fromVideos = (videoKind, arr) => arr.map((v, i) => ({
      kind: "video", videoKind, idx: i, title: v[2] || "Vídeo gerado",
      status: v[1] === "Local" ? "Pronto" : "Publicado",
      meta: `${v[0]} · ${v[1]}${v[3] ? " · " + v[3] : ""}`, raw: v,
    }));
    return pending.concat(fromVideos("vert", D.VIDEOS.vert), fromVideos("horiz", D.VIDEOS.horiz));
  }
  function bibliotecaCard(item, index, selected) {
    const chip = `<span class="bib-status-chip" style="${STATUS_STYLE[item.status] || ""}">${esc(item.status)}</span>`;
    // Vídeos prontos reusam a mesma miniatura/vídeo inline da Visão geral; jobs em produção mostram um tile de status.
    const body = item.kind === "video"
      ? `<div class="vid-thumb" style="position:relative;aspect-ratio:${item.raw[0] === "9:16" ? "9/13" : "16/9"}">${
          item.raw[4] && item.raw[5]
            ? `<video src="/api/jobs/${encodeURIComponent(item.raw[4])}/artifacts/${encodeURIComponent(item.raw[5])}/stream#t=0.5" preload="metadata" muted playsinline style="width:100%;height:100%;object-fit:cover;display:block;background:#000"></video>`
            : `<image-slot shape="rect" placeholder="" style="width:100%;height:100%;display:block"></image-slot>`
        }${chip}</div>`
      : `<div class="vid-thumb bib-job-thumb" style="position:relative;aspect-ratio:${item.format === "long" ? "16/9" : "9/13"};display:flex;align-items:center;justify-content:center">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" style="color:var(--muted-2)"><path d="M3 12h4l3 8 4-16 3 8h4"/></svg>
          ${chip}
        </div>`;
    return `<button type="button" class="bib-card ${item.raw && item.raw[0] === "9:16" || item.format === "short" ? "is-vert" : "is-horiz"}${selected ? " is-selected" : ""}" data-bib-item="${index}" data-bib-kind="${item.kind}" aria-pressed="${selected ? "true" : "false"}">
      ${body}
      <span class="bib-cap"><span class="bib-cap-title">${esc(item.title)}</span><span class="bib-cap-meta">${esc(item.meta)}</span></span>
    </button>`;
  }
  const glistRow = (label, value, style) => `<div><dt>${esc(label)}</dt><dd${style ? ` style="${style}"` : ""}>${esc(value)}</dd></div>`;
  function bibliotecaInspector(item) {
    if (!item) return `<div class="insp-empty">Selecione um vídeo para ver os detalhes.</div>`;
    if (item.kind === "job") {
      const j = item.raw;
      return `<div class="bib-player is-job" style="aspect-ratio:${item.format === "long" ? "16/9" : "9/16"}" aria-hidden="true">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M3 12h4l3 8 4-16 3 8h4"/></svg></div>
        <div class="insp-head"><h2>${esc(item.title)}</h2><p>${esc(item.status)} · ${esc(item.format === "long" ? "Vídeo longo" : "Short")}</p></div>
        ${j.error ? `<div class="insp-group criar-job-tip"><span>${esc(j.error)}</span></div>` : ""}
        <div class="insp-actions">
          <button class="btn primary" type="button" data-open-job="${esc(j.id)}">Abrir</button>
          ${j.state === "queued" || j.state === "running" ? `<button class="btn" type="button" data-stop-job="${esc(j.id)}">Parar</button>` : ""}
          ${j.state === "failed" || j.state === "interrupted" ? `<button class="btn" type="button" data-retry-job="${esc(j.id)}">Repetir</button><button class="btn is-danger" type="button" data-delete-job="${esc(j.id)}">Excluir</button>` : ""}
        </div>`;
    }
    const v = item.raw;
    const download = v[4] && v[5] ? `/api/jobs/${encodeURIComponent(v[4])}/artifacts/${encodeURIComponent(v[5])}/download` : "";
    const stream = v[4] && v[5] ? `/api/jobs/${encodeURIComponent(v[4])}/artifacts/${encodeURIComponent(v[5])}/stream` : "";
    return `<div class="bib-player" style="aspect-ratio:${v[0] === "9:16" ? "9/16" : "16/9"}">${
        stream ? `<video src="${stream}#t=0.5" preload="metadata" controls playsinline aria-label="Assistir ${esc(item.title)}"></video>` : ""}</div>
      <div class="insp-head"><h2>${esc(item.title)}</h2><p>${esc(item.status)} · ${esc(v[0] === "9:16" ? "Short" : "Vídeo 16:9")}</p></div>
      <dl class="glist glist-dl">
        ${glistRow("Canal", v[1] === "Local" ? "Biblioteca" : v[1])}
        ${glistRow("Formato", v[0] === "9:16" ? "Vertical 9:16" : "Horizontal 16:9")}
        ${v[3] ? glistRow("Projeto", v[3]) : ""}
        ${glistRow("Revisão final", item.status === "Publicado" ? "Publicado" : "Aprovado", "color:var(--success);font-weight:500")}
      </dl>
      <div class="insp-actions">
        <button class="btn primary" type="button" data-open-library="${esc(v[4] || "")}" data-library-kind="${item.videoKind === "horiz" ? "horiz" : "vert"}">Publicar em um canal…</button>
        ${download ? `<a class="btn" href="${download}" download>Baixar MP4</a>` : ""}
        <button class="btn is-danger" type="button" data-bib-del-kind="${item.videoKind}" data-bib-del-idx="${item.idx}">Excluir</button>
      </div>
      <p class="insp-note">Vídeos da Biblioteca não têm canal. Ao publicar, você escolhe o canal e revisa título e descrição antes de enviar.</p>`;
  }
  const bibMatches = (item, filter) => (filter === "Todos" || item.status === filter) && (!bibSearchTerm || item.title.toLowerCase().includes(bibSearchTerm));
  function bibliotecaGrid(items, filter, selectedIndex) {
    const shown = items.map((item, index) => [item, index]).filter(([item]) => bibMatches(item, filter));
    if (!items.length) return `<div class="empty"><div class="empty-t">Nenhum vídeo ainda</div><div class="empty-s">Peça um vídeo em Criar — ele aparece aqui assim que entrar na fila.</div><button class="btn" data-view="criar">Ir para Criar</button></div>`;
    if (!shown.length) return `<div class="empty"><div class="empty-t">Nada encontrado</div><div class="empty-s">Ajuste a busca ou o filtro.</div></div>`;
    return shown.map(([item, index]) => bibliotecaCard(item, index, index === selectedIndex)).join("");
  }
  function producoes(scope) {
    const items = bibliotecaItems();
    const filter = ["Pronto", "Em produção", "Pausado", "Publicado"].includes(scope.bibFilter) ? scope.bibFilter : "Todos";
    const counts = { Todos: items.length };
    items.forEach(item => { counts[item.status] = (counts[item.status] || 0) + 1; });
    // Like the canvas, a video is always selected: the saved one if it is still listed, else the first.
    const visible = items.map((item, index) => index).filter(index => bibMatches(items[index], filter));
    const selectedIndex = visible.includes(scope.bibSelectedIndex) ? scope.bibSelectedIndex : visible.length ? visible[0] : null;
    return {
      actions: `<label for="bibSearch" class="sr-only">Buscar vídeos</label>
        <input id="bibSearch" class="bar-search" type="search" placeholder="Buscar" value="${esc(bibSearchTerm)}" />
        <button class="tb" type="button" data-view="criar" aria-label="Novo vídeo" title="Novo vídeo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button>`,
      main: `<div id="bibliotecaRoot">
        <div class="bib-filter-tray" id="bibFilters" role="group" aria-label="Filtrar por estado">
          ${["Todos", "Pronto", "Em produção", "Pausado", "Publicado"].map(label =>
            `<button type="button" class="bib-filter-chip ${filter === label ? "is-on" : ""}" data-bib-filter="${esc(label)}" aria-pressed="${filter === label}">${label}${counts[label] ? ` <span class="n">${counts[label]}</span>` : ""}</button>`).join("")}
        </div>
        <div class="bib-grid" id="bibGrid">${bibliotecaGrid(items, filter, selectedIndex)}</div>
        <div id="bibPublishSlot" hidden style="margin-top:28px"></div>
      </div>`,
      aside: `<div class="insp-stack" id="bibInspectorBody">${bibliotecaInspector(selectedIndex === null ? null : items[selectedIndex])}</div>`,
    };
  }
  // cockpit-app.js uses these for selection, search and repaint without a full re-render.
  producoes.items = bibliotecaItems;
  producoes.inspector = bibliotecaInspector;
  producoes.search = (term, filter, selectedIndex) => { bibSearchTerm = term.trim().toLowerCase(); return bibliotecaGrid(bibliotecaItems(), filter, selectedIndex); };

  function canais(scope) {
    return `${V.canais(scope)}<div class="dr-sec" style="margin:24px 0 12px">Automação por canal</div>${V.agentes(["agendamento", "operador"])}`;
  }

  function resultados(scope) {
    return `${V.custosIA(scope)}<div class="dr-sec" style="margin:24px 0 12px">Análise dos vídeos publicados</div>${V.agentes(["analytics"])}`;
  }

  /* ── Sistema: tudo que saiu do caminho principal, em abas ──────────────── */
  const SISTEMA_TABS = [
    ["visao", "Visão geral", scope => V.overview(scope)],
    ["resultados", "Resultados", scope => resultados(scope)],
    ["jobs", "Jobs e workers", () => V.jobsWorkers()],
    ["notificacoes", "Notificações", scope => V.notificacoes(scope)],
    ["logs", "Logs", scope => V.logs(scope)],
    ["growth", "Growth OS", () => V.growth()],
    ["estrategia", "Estratégia", () => V.agentes(["estrategia", "revisoes"])],
  ];
  function sistema(scope) {
    const tab = SISTEMA_TABS.some(t => t[0] === scope.sistemaTab) ? scope.sistemaTab : "visao";
    return `<div id="sistemaRoot">
      <div class="view-tabs" id="sistemaTabs" style="margin-bottom:16px;flex-wrap:wrap">
        ${SISTEMA_TABS.map(t => `<button class="view-tab ${t[0] === tab ? "is-active" : ""}" type="button" data-sistema-tab="${t[0]}">${t[1]}</button>`).join("")}
      </div>
      ${SISTEMA_TABS.map(t => `<div data-sistema-pane="${t[0]}" ${t[0] === tab ? "" : "hidden"}>${t[2](scope)}</div>`).join("")}
    </div>`;
  }

  return { criar, producoes, canais, resultados, sistema };
}());
