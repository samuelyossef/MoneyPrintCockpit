/* Task-oriented Cockpit screens composed from the existing, API-backed views.
   Navigation is reduced to 4 screens — Criar, Biblioteca, Canais, Configurações —
   with everything else (visão geral, resultados, jobs, notificações, logs e Growth OS)
   folded into Sistema (design: MoneyPrinter Cockpit UI canvas, "4 telas no lugar de 14"). */
window.CockpitFlow = (function () {
  const V = window.CKV;
  const D = window.CK;
  const esc = value => String(value == null ? "" : value).replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));

  /* ── Criar: o assistente conversacional é a tela inteira ──────────────── */
  function criar(scope) {
    return `<div class="criar-shell grid-2-1" style="margin-bottom:0">
      ${V.assistantChat()}
      <aside class="card criar-inspector" id="criarInspectorPanel" data-panel-collapsible style="margin:0">
        <div class="card-hd"><span class="card-title">Em produção</span><span class="spacer"></span>
          <button class="icon-btn" type="button" data-panel-toggle="criarInspectorPanel" aria-label="Recolher painel" title="Recolher painel">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="m15 6-6 6 6 6"/></svg>
          </button>
        </div>
        <div class="card-bd" id="criarInspectorBody"><div class="card-note">Nada em andamento agora.</div></div>
      </aside>
    </div>`;
  }

  /* ── Biblioteca: vídeos prontos, em produção e publicados em uma única grade ── */
  const STATUS_STYLE = {
    "Em produção": "color:var(--accent-ink);background:var(--accent-soft)",
    Pausado: "color:var(--warn);background:var(--warn-soft)",
    Pronto: "color:var(--ok);background:var(--ok-soft)",
    Publicado: "color:#fff;background:color-mix(in oklab, var(--ink) 78%, transparent)",
  };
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
    return `<button type="button" class="vid-card bib-card ${item.raw && item.raw[0] === "9:16" || item.format === "short" ? "is-vert" : "is-horiz"}${selected ? " is-selected" : ""}" data-bib-item="${index}" data-bib-kind="${item.kind}">
      ${body}
      <div style="min-width:0"><div class="vid-cap">${esc(item.title)}</div><div style="font-size:11px;color:var(--muted-2)">${esc(item.meta)}</div></div>
    </button>`;
  }
  function bibliotecaInspector(item) {
    if (!item) return `<div class="card-note">Selecione um vídeo para ver os detalhes.</div>`;
    if (item.kind === "job") {
      const j = item.raw;
      return `<div style="display:flex;flex-direction:column;gap:12px">
        <div><strong style="font-size:15px">${esc(item.title)}</strong><div class="card-note" style="margin-top:2px">${esc(item.meta)}</div></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn sm" type="button" data-open-job="${esc(j.id)}">Abrir</button>
          ${j.state === "queued" || j.state === "running" ? `<button class="btn sm" type="button" data-stop-job="${esc(j.id)}">Parar</button>` : ""}
          ${j.state === "failed" || j.state === "interrupted" ? `<button class="btn sm" type="button" data-retry-job="${esc(j.id)}">Repetir</button><button class="btn sm danger" type="button" data-delete-job="${esc(j.id)}">Excluir</button>` : ""}
        </div>
      </div>`;
    }
    const v = item.raw;
    const download = v[4] && v[5] ? `/api/jobs/${encodeURIComponent(v[4])}/artifacts/${encodeURIComponent(v[5])}/download` : "";
    const stream = v[4] && v[5] ? `/api/jobs/${encodeURIComponent(v[4])}/artifacts/${encodeURIComponent(v[5])}/stream` : "";
    const preview = `<div class="bib-insp-preview" style="aspect-ratio:${v[0] === "9:16" ? "9/16" : "16/9"}">${
      stream ? `<video src="${stream}#t=0.5" preload="metadata" controls playsinline></video>` : ""
    }</div>`;
    return `<div style="display:flex;flex-direction:column;gap:14px">
      ${preview}
      <div><strong style="font-size:15px">${esc(item.title)}</strong></div>
      <dl class="kv" style="margin:0">
        <dt>Formato</dt><dd>${esc(v[0] || "")}</dd>
        <dt>Canal</dt><dd>${esc(v[1] || "")}</dd>
        ${v[3] ? `<dt>Projeto</dt><dd>${esc(v[3])}</dd>` : ""}
      </dl>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${download ? `<a class="btn sm" href="${download}" download>Baixar MP4</a>` : ""}
        <button class="btn sm primary" type="button" data-open-library="${esc(v[4] || "")}" data-library-kind="${item.videoKind === "horiz" ? "horiz" : "vert"}">Publicar em um canal…</button>
        <button class="btn sm danger" type="button" data-bib-del-kind="${item.videoKind}" data-bib-del-idx="${item.idx}">Excluir</button>
      </div>
      <p class="card-note" style="margin:0">Vídeos locais não têm canal. Ao publicar, você escolhe o canal e revisa título e descrição antes de enviar.</p>
    </div>`;
  }
  function producoes(scope) {
    const items = bibliotecaItems();
    const filter = ["Pronto", "Em produção", "Pausado", "Publicado"].includes(scope.bibFilter) ? scope.bibFilter : "Todos";
    const counts = { Todos: items.length };
    items.forEach(item => { counts[item.status] = (counts[item.status] || 0) + 1; });
    const shown = items.map((item, index) => [item, index]).filter(([item]) => filter === "Todos" || item.status === filter);
    const empty = !items.length;
    const selectedIndex = Number.isInteger(scope.bibSelectedIndex) && shown.some(([, index]) => index === scope.bibSelectedIndex) ? scope.bibSelectedIndex : null;
    const selectedItem = selectedIndex === null ? null : items[selectedIndex];
    return `<div id="bibliotecaRoot">
      <div style="display:flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 16px">
        <div class="bib-filter-tray" id="bibFilters">
          ${["Todos", "Pronto", "Em produção", "Pausado", "Publicado"].map(label =>
            `<button type="button" class="bib-filter-chip ${filter === label ? "is-on" : ""}" data-bib-filter="${esc(label)}">${label}${counts[label] ? ` <span class="n">${counts[label]}</span>` : ""}</button>`).join("")}
        </div>
        <label class="view-search" style="flex:1 1 200px;max-width:260px">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
          <input id="bibSearch" type="search" placeholder="Buscar" />
        </label>
      </div>
      ${empty
        ? `<div class="empty"><div class="empty-t">Nenhum vídeo ainda</div><div class="empty-s">Peça um vídeo em Criar — ele aparece aqui assim que entrar na fila.</div><button class="btn" data-view="criar">Ir para Criar</button></div>`
        : !shown.length
          ? `<div class="empty"><div class="empty-t">Nada com esse status</div><div class="empty-s">Ajuste o filtro para ver outros vídeos.</div></div>`
          : `<div class="grid-2-1" style="align-items:start">
              <div class="vid-grid" id="bibGrid">${shown.map(([item, index]) => bibliotecaCard(item, index, index === selectedIndex)).join("")}</div>
              <aside class="card" id="bibInspectorCard" data-panel-collapsible style="margin:0">
                <div class="card-hd"><span class="card-title">Detalhes</span><span class="spacer"></span>
                  <button class="icon-btn" type="button" data-panel-toggle="bibInspectorCard" aria-label="Recolher painel" title="Recolher painel">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="m15 6-6 6 6 6"/></svg>
                  </button>
                </div>
                <div class="card-bd" id="bibInspectorBody">${bibliotecaInspector(selectedItem)}</div>
              </aside>
            </div>`}
      <div id="bibPublishSlot" hidden style="margin-top:20px"></div>
    </div>`;
  }
  // The window keeps the full unfiltered item list and selection around for click handling in cockpit-app.js.
  producoes.items = bibliotecaItems;
  producoes.inspector = bibliotecaInspector;
  producoes.card = bibliotecaCard;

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
