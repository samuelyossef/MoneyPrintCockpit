/**
 * ============================================================================
 * Lattice Cockpit — Controlador Principal da Aplicação SPA
 * ============================================================================
 * Responsável por:
 * 1. Gerenciar o estado global da sessão e preferências (tema claro/escuro)
 * 2. Roteamento de telas (Visão Geral, Canais, Gerador de Vídeo, YouTube Shorts, etc.)
 * 3. Renderização dinâmica da Sidebar e Topbar
 * 4. Controle do painel deslizante (Drawer) para inspeção de logs e detalhes
 * 5. Sistema de notificações Toast e busca global
 * ============================================================================
 */
(function () {
  // Referências aos módulos de dados (CK) e templates visuais (CKV)
  const D = window.CK, V = window.CKV, F = window.CockpitFlow;
  const LS = "lattice-cockpit-v1"; // Chave de persistência no localStorage
  const safe = value => String(value == null ? "" : value).replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));

  /**
   * Mapeamento de todas as telas (Views) do painel
   * Cada rota possui:
   * - title: Título principal exibido no cabeçalho
   * - sub: Descrição ou subtítulo contextual
   * - render: Função de template em `cockpit-views.js` responsável pelo HTML
   */
  // bar: "center" centers the screen title (Criar); flush: the screen manages its own padding;
  // mainId: id given to the <main> column; asideLabel: names the inspector column when render() returns one.
  const VIEWS = {
    overview:  { title: "Início", sub: "Estado do MoneyPrinter em tempo real", render: V.overview },
    criar:     { title: "Novo vídeo", sub: "Converse com o assistente para montar e colocar o vídeo na fila", render: F.criar, bar: "center", flush: true, mainId: "assistantChatRoot", asideLabel: "painel de produção" },
    producoes: { title: "Biblioteca", sub: "Vídeos prontos, em produção e publicados", render: F.producoes, asideLabel: "detalhes do vídeo" },
    clientes:  { title: "Canais", sub: "Contas, perfis e automação", render: F.canais },
    resultados: { title: "Resultados", sub: "Métricas dos canais e vídeos publicados", render: F.resultados },
    logs:      { title: "Sistema", sub: "Visão geral, resultados, jobs, notificações, logs e automação", render: F.sistema },
    notificacoes: { title: "Notificações", sub: "Alertas de geração, provedores e sistema", render: V.notificacoes },
    custos:    { title: "Analytics", sub: "Desempenho da plataforma e dos canais conectados", render: V.custosIA },
    config:    { title: "Configurações", sub: "Preferências da conta, notificações e integrações", render: V.configuracoes },
    gerador:   { title: "Gerador de Vídeo", sub: "Vídeos longos 16:9 para YouTube", render: V.gerador },
    youtube:   { title: "Shorts", sub: "Vídeos verticais para YouTube Shorts e TikTok", render: V.youtubeShorts },
    agentes:   { title: "Agentes", sub: "Estratégia, analytics, agendamento e operador automático", render: V.agentes },
    growth:    { title: "Growth OS", sub: "Metas YPP, oportunidade e planejamento durável", render: V.growth },
    jobsWorkers: { title: "Jobs e workers", sub: "Trabalhos na fila, em andamento ou com falha", render: V.jobsWorkers },
  };

  // Navegação reduzida a Criar, Biblioteca, Canais e Configurações — o resto (visão geral,
  // resultados, jobs, notificações, logs e Growth OS) mora em Sistema, fora do caminho de
  // quem só quer fazer o vídeo (design: MoneyPrinter Cockpit UI canvas).
  const NAV = {
    super: [
      { section: "Vídeos", items: [
        { v: "criar", label: "Criar", icon: "spark" },
        { v: "producoes", label: "Biblioteca", icon: "yt", get count() { return D.PENDING_JOBS && D.PENDING_JOBS.length ? String(D.PENDING_JOBS.length) : ""; } },
        { v: "clientes", label: "Canais", icon: "users", get count() { return D.CHANNELS.length ? String(D.CHANNELS.length) : ""; } },
      ]},
      { section: "App", items: [
        { v: "config", label: "Configurações", icon: "settings" },
        { v: "logs", label: "Sistema", icon: "logs" },
      ]},
    ],
  };

  const ICONS = {
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    building: '<path d="M4 21V6a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v15"/><path d="M14 10h4a2 2 0 0 1 2 2v9"/><path d="M8 8h2M8 12h2M8 16h2"/>',
    users: '<circle cx="12" cy="8" r="4"/><path d="M4.5 21a7.5 7.5 0 0 1 15 0"/>',
    card: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>',
    bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
    logs: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M12 4v16"/>',
    activity: '<path d="M3 12h4l3 8 4-16 3 8h4"/>',
    shield: '<path d="M12 2 3 6v6c0 5 3.8 8.5 9 10 5.2-1.5 9-5 9-10V6Z"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6.3 6.3l2.8 2.8M14.9 14.9l2.8 2.8M17.7 6.3l-2.8 2.8M9.1 14.9l-2.8 2.8"/>',
    yt: '<rect x="2" y="5" width="20" height="14" rx="4"/><path d="M10 9.5v5l4.5-2.5Z" fill="currentColor" stroke="none"/>',
    chev: '<path d="m6 9 6 6 6-6"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/>',
    moon: '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/>',
    auto: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17Z" fill="currentColor" stroke="none"/>',
    pencil: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    archive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>',
    unarchive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M12 17v-5M9.5 14.5 12 12l2.5 2.5"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
  };
  const ic = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[n] || ""}</svg>`;

  /* ── estado ─────────────────────────────────── */
  const saved = (() => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch (e) { return {}; } })();
  const S = Object.assign({
    view: "criar", persona: "super", org: "all", ws: "AI Platform",
    period: "30d", env: "Produção", theme: "auto", soon: null, navCollapsed: false, inspectorClosed: {},
  }, saved);
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(S)); } catch (e) {} };
  const scope = () => ({ org: S.org, period: S.period, env: S.env, sistemaTab: S.sistemaTab, bibFilter: S.bibFilter, bibSelectedIndex: S.bibSelectedIndex });
  // Overview, Resultados, Jobs, Notificações, Analytics, Growth OS and Agentes no longer have
  // their own nav entry: they live as tabs inside Sistema (see F.sistema in cockpit-flow.js).
  // The old side chat panel is gone: Criar is the chat.
  const legacyViews = { overview: "logs", resultados: "logs", jobsWorkers: "logs", agentes: "logs", growth: "logs", custos: "logs", notificacoes: "logs", assistant: "criar", crescimento: "logs" };
  if (legacyViews[S.view]) { S.view = legacyViews[S.view]; save(); }

  // S.theme is "auto" (follow the system), "light" or "dark"; the page only ever sees light or dark.
  const darkScheme = window.matchMedia("(prefers-color-scheme: dark)");
  const THEME_NAMES = { auto: "automático", light: "claro", dark: "escuro" };
  const applyTheme = () => document.documentElement.setAttribute("data-theme",
    S.theme === "dark" || (S.theme === "auto" && darkScheme.matches) ? "dark" : "light");
  darkScheme.addEventListener("change", () => { if (S.theme === "auto") applyTheme(); });
  applyTheme();

  /* ── sidebar ────────────────────────────────── */
  function renderSidebar() {
    const groups = NAV[S.persona];
    document.getElementById("sidebar-root").innerHTML = `<div class="sb-inner">
      <div class="sb-brand"><span class="brand-mark" aria-hidden="true">MP</span><span class="brand-label">MoneyPrinter</span></div>
      <div class="sb-scroll">
        ${groups.map(g => `
          <div class="sb-section">${g.section}</div>
          <div class="sb-nav">${g.items.map(it => `
            <button class="sb-item ${it.v === S.view || (it.v === "criar" && ["gerador", "youtube"].includes(S.view)) ? "is-active" : ""}" data-view="${it.v}" ${it.v === S.view ? 'aria-current="page"' : ""}>
              ${ic(it.icon)}<span class="sb-label">${it.label}</span>${it.count ? `<span class="count">${it.count}</span>` : ""}
            </button>${it.v === "criar" ? chatHistoryList() : ""}`).join("")}</div>`).join("")}
      </div>
      <div class="sb-foot" id="sbFoot"></div></div>`;
    renderSbStatus();
  }
  D.__renderSidebar = renderSidebar; // moneyprinter-runtime.js repaints the chat list after it changes

  /* ── histórico de conversas do Criar, logo abaixo do item Criar ── */
  function chatHistoryList() {
    const runtime = window.MoneyPrinterRuntime;
    if (!runtime) return "";
    const history = runtime.chatHistory;
    const open = S.view === "criar" ? runtime.currentChatId() : null;
    const archiveLabel = history.archived ? "Desarquivar" : "Arquivar";
    const rows = history.items.map(chat => {
      const name = safe(chat.title);
      const current = chat.id === open;
      return `<div class="sb-chat${current ? " is-active" : ""}">
        <button class="sb-chat-open" type="button" data-chat-open="${safe(chat.id)}" title="${name}"${current ? ' aria-current="true"' : ""}>${name}</button>
        <span class="sb-chat-actions">
          <button class="sb-chat-act" type="button" data-chat-rename="${safe(chat.id)}" aria-label="Renomear ${name}" title="Renomear">${ic("pencil")}</button>
          <button class="sb-chat-act" type="button" data-chat-archive="${safe(chat.id)}" aria-label="${archiveLabel} ${name}" title="${archiveLabel}">${ic(history.archived ? "unarchive" : "archive")}</button>
          <button class="sb-chat-act" type="button" data-chat-delete="${safe(chat.id)}" aria-label="Excluir ${name}" title="Excluir">${ic("trash")}</button>
        </span>
      </div>`;
    }).join("");
    const empty = history.archived ? "Nenhuma conversa arquivada." : "Nenhuma conversa salva ainda.";
    return `<div class="sb-chats" role="group" aria-label="${history.archived ? "Conversas arquivadas" : "Histórico de conversas"}">
      ${history.error || !rows ? `<div class="sb-chat-note">${safe(history.error || empty)}</div>` : rows}
      <button class="sb-chat-toggle" type="button" data-chat-toggle-archived>${history.archived ? "Voltar às conversas" : "Ver arquivadas"}</button>
    </div>`;
  }

  /* ── status, tema e notificações (rodapé da barra lateral) ──── */
  function renderSbStatus() {
    const foot = document.getElementById("sbFoot");
    if (!foot) return;
    const status = D.__status || {};
    const active = status.active_job;
    const llm = [status.llm_provider, status.llm_model].filter(Boolean).join(" · ") || "não configurado";
    const task = active ? `${active.subject} · ${active.progress || 0}%${active.state === "running" ? " · gerando" : " · na fila"}` : "Sem tarefa ativa";
    const unread = D.NOTIFICATIONS.filter(n => !n.read).length;
    const themeName = THEME_NAMES[S.theme] || THEME_NAMES.auto;
    foot.innerHTML = `
      <span class="sb-status" title="${safe(`LLM: ${llm} · Gateway: ${status.gateway || "verificando"} · ${(status.environment || "local").toLowerCase()} · MoneyPrinter ${D.__appVersion || ""}`)}"><span class="dot" style="background:${!status.turbo ? "var(--muted-2)" : status.turbo === "online" ? (active ? "#FF9F0A" : "#34C759") : "#FF3B30"}" aria-hidden="true"></span>${safe(!status.turbo ? "Verificando…" : active ? task : status.turbo === "online" ? "Tudo funcionando" : "Turbo offline")}</span>
      <button class="tb" type="button" id="themeBtn" aria-label="Tema: ${themeName}. Clique para trocar." title="Tema: ${themeName}">${ic(S.theme === "dark" ? "moon" : S.theme === "light" ? "sun" : "auto")}</button>
      <button class="tb" type="button" data-pop="notifPop" aria-label="Notificações${unread ? ` (${unread} não lidas)` : ""}" title="Notificações">${ic("bell")}${unread ? '<span class="unread" aria-hidden="true"></span>' : ""}</button>`;
    const pop = document.getElementById("notifPop");
    if (pop) pop.innerHTML = `<div class="pop-label">Notificações</div>${D.ALERTS.length ? D.ALERTS.slice(0, 5).map(a => `<button class="pop-item" data-goto="${safe(a.view)}" ${a.job_id ? `data-job-id="${safe(a.job_id)}"` : ""}>
        <span class="sev-dot ${safe(a.sev)}" style="margin-top:5px"></span>
        <span><span style="color:var(--ink)">${safe(a.title)}</span><div class="sub">${safe(a.sub || "")} · ${safe(a.time || "")}</div></span></button>`).join("")
      : '<div class="pop-item" style="cursor:default">Nenhum alerta por enquanto.</div>'}
      <button class="pop-item" data-goto="notificacoes" style="color:var(--accent-text)">Ver todas em Sistema</button>`;
  }

  /* ── main: cada tela tem a própria barra; o painel lateral é uma coluna irmã ── */
  const BAR_ICON = {
    nav: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="M9 4.5v15M5.5 8.5h1.5M5.5 11h1.5"/></svg>',
    panel: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="M15 4.5v15M17 8.5h1.5M17 11h1.5"/></svg>',
  };
  const isNarrow = () => window.matchMedia("(max-width: 900px)").matches;
  function navLabel() { return (isNarrow() ? document.body.classList.contains("sidebar-open") : !S.navCollapsed) ? "Ocultar barra lateral" : "Mostrar barra lateral"; }
  function screenView() {
    if (S.view === "perfil") {
      const u = D.USERS.find(x => x.email === S.profileUser) || D.USERS[0];
      const p = V.perfilUsuario(u, S.profileTab, !!S.editing);
      return { title: "Perfil", out: { head: p.header, main: p.body } };
    }
    if (S.view === "org" || S.view === "orgnew") {
      const isNew = S.view === "orgnew";
      if (isNew && !draft) draft = V.newOrgRec();
      const rec = isNew ? draft : V.orgRec(S.orgName || D.CUSTOMERS[0][0]);
      const p = V.organizacao(rec, S.orgTab, isNew || !!S.orgEditing, isNew);
      return { title: "Organização", out: { head: p.header, main: p.body } };
    }
    if (S.view === "canal" || S.view === "canalnovo") {
      const isNew = S.view === "canalnovo";
      if (isNew && !draftCh) draftCh = V.newCanalRec();
      const rec = isNew ? draftCh : V.canalRec(S.channelId);
      if (!rec) return null; // disconnected, or list not loaded yet after a reload
      const p = V.canal(rec, S.chTab, isNew || !!S.chEditing, isNew);
      return { title: "Canais", out: { head: p.header, main: p.body } };
    }
    if (S.view === "soon") {
      return { title: S.soon, out: `<div class="card"><div class="empty">
          <div class="empty-t">${safe(S.soon)} entra aqui</div>
          <div class="empty-s">Área mapeada na arquitetura, ainda não construída.</div>
          <button class="btn" data-view="criar">Voltar para Criar</button>
        </div></div>` };
    }
    const v = VIEWS[S.view] || VIEWS.criar;
    const out = v.render(scope());
    return { v, title: v.title, out: S.view === "clientes" ? { head: V.canaisHead(), main: out } : out };
  }
  function renderView() {
    const screen = screenView();
    if (!screen) { S.view = "clientes"; save(); renderView(); return; }
    const v = screen.v || {};
    const out = typeof screen.out === "string" ? { main: screen.out } : screen.out;
    const body = document.getElementById("viewBody");
    // Keep the scroll position and typed values when the same screen repaints (background syncs).
    const prevMain = body.querySelector(".screen-main");
    const sameView = body.dataset.screen === S.view;
    const top = sameView && prevMain ? prevMain.scrollTop : 0;
    const typed = sameView && S.view === "config" ? [...body.querySelectorAll("#cfgBody input[id], #cfgBody select[id]")].map(el => [el.id, el.value]) : [];
    const closed = !!(S.inspectorClosed || {})[S.view];
    const asideLabel = v.asideLabel || "painel";
    body.dataset.screen = S.view;
    body.innerHTML = `
      <main class="screen-main${v.flush ? " is-flush" : ""}"${v.mainId ? ` id="${v.mainId}"` : ""}>
        <header class="screen-bar${v.bar === "center" ? " is-center" : ""}">
          <button class="tb" type="button" data-nav-toggle aria-controls="sidebar-root" aria-label="${navLabel()}" title="${navLabel()}">${BAR_ICON.nav}</button>
          <h1 class="screen-title">${safe(screen.title)}</h1>
          ${v.bar === "center" ? "" : '<span class="spacer"></span>'}${out.actions || ""}
          ${out.aside ? `<button class="tb" type="button" data-inspector-toggle aria-controls="inspector" aria-expanded="${!closed}" aria-label="${closed ? "Mostrar" : "Ocultar"} ${asideLabel}" title="${closed ? "Mostrar" : "Ocultar"} ${asideLabel}">${BAR_ICON.panel}</button>` : ""}
        </header>
        <div class="screen-body">${out.head ? `<div class="page-head">${out.head}</div>` : ""}${out.main || ""}</div>
      </main>
      ${out.aside ? `<aside class="inspector${closed ? " is-collapsed" : ""}" id="inspector" aria-label="${safe(asideLabel)}"><div class="insp-col">${out.aside}</div></aside>` : ""}`;
    afterRender();
    typed.forEach(([id, value]) => {
      const el = document.getElementById(id);
      if (!el || el.type === "password" && !value) return;
      if (el.tagName === "SELECT" && ![...el.options].some(o => o.value === value)) return;
      el.value = value; el.dataset.dirty = "1"; // applyConfigDefaults must not overwrite it
    });
    const main = body.querySelector(".screen-main");
    if (main && top) main.scrollTop = top;
  }

  function go(view) {
    view = legacyViews[view] || view;
    if (view.startsWith("soon:")) { S.soon = view.slice(5); S.view = "soon"; }
    else { S.view = view; }
    save(); closePops(); renderSidebar(); renderView();
    document.body.classList.remove("sidebar-open", "inspector-sheet-open");
  }
  function refresh() { save(); renderSbStatus(); renderView(); }
  D.__refresh = refresh; // lets moneyprinter-runtime.js repaint after syncing real video data
  D.__go = go; // lets moneyprinter-runtime.js jump to Visão geral once a video finishes
  D.__refreshTopbar = renderSbStatus; // status/notifications-only repaint, keeps form fields intact
  // Repaints the grid after a job/video changes, but never under an open publish form.
  // Also skipped when nothing listed changed, or while a video plays: a repaint rebuilds the player and the search field.
  let bibPainted = "";
  D.__refreshBiblioteca = () => {
    if (S.view !== "producoes" || document.getElementById("bibPublishSlot")?.hidden === false) return;
    const listed = JSON.stringify([D.PENDING_JOBS, D.VIDEOS]);
    if (listed === bibPainted || [...document.querySelectorAll("#viewBody video")].some(video => !video.paused && !video.ended)) return;
    bibPainted = listed;
    renderView();
  };

  /* ── popovers ───────────────────────────────── */
  function closePops() { document.querySelectorAll(".pop.is-open").forEach(p => p.classList.remove("is-open")); }
  document.addEventListener("click", e => {
    const trig = e.target.closest("[data-pop]");
    if (trig) {
      const el = document.getElementById(trig.dataset.pop);
      const open = el.classList.contains("is-open");
      closePops(); if (!open) el.classList.add("is-open");
      e.stopPropagation(); return;
    }
    if (!e.target.closest(".pop")) closePops();
  });

  /* ── delegação global de ações ──────────────── */
  document.addEventListener("click", e => {
    const t = e.target;
    const set = t.closest("[data-set]");
    if (set) { S[set.dataset.set] = set.dataset.val; closePops(); refresh(); return; }
    if (t.closest("[data-reset]")) { S.org = "all"; S.period = "30d"; S.env = "Produção"; refresh(); return; }
    const per = t.closest("[data-persona]");
    if (per) { S.persona = per.dataset.persona; S.view = "overview"; closePops(); save(); renderSidebar(); renderView(); return; }
    const chatAction = t.closest("[data-chat-open], [data-chat-rename], [data-chat-archive], [data-chat-delete], [data-chat-toggle-archived]");
    if (chatAction) {
      const R = window.MoneyPrinterRuntime, data = chatAction.dataset;
      const run = data.chatOpen ? R.openConversation(data.chatOpen)
        : data.chatRename ? R.renameConversation(data.chatRename)
        : data.chatArchive ? R.archiveConversation(data.chatArchive)
        : data.chatDelete ? R.deleteConversation(data.chatDelete)
        : R.toggleArchivedChats();
      run.catch(error => showToast(error.message));
      return;
    }
    const nav = t.closest("[data-view]"); if (nav) { if (nav.tagName === "A") e.preventDefault(); go(nav.dataset.view); return; }
    const goto = t.closest("[data-goto]"); if (goto) { if (goto.dataset.jobId) D.__openJob?.(goto.dataset.jobId); else go(goto.dataset.goto); return; }
    const library = t.closest("[data-open-library]");
    if (library) {
      const format = library.dataset.libraryKind === "horiz" ? "long" : "short";
      go("producoes");
      const slot = document.getElementById("bibPublishSlot");
      if (slot) {
        slot.innerHTML = V.libraryCard(format);
        slot.hidden = false;
        if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindYoutubeLibraryPublish(document.getElementById("viewBody"), showToast);
        const select = document.getElementById("ytLibrarySelect");
        if (select && library.dataset.openLibrary) select.value = library.dataset.openLibrary;
        document.body.classList.remove("inspector-sheet-open");
        slot.scrollIntoView({ block: "start", behavior: "smooth" });
      }
      return;
    }
    const bibFilterBtn = t.closest("[data-bib-filter]");
    if (bibFilterBtn) { S.bibFilter = bibFilterBtn.dataset.bibFilter; save(); renderView(); return; }
    const bibCard = t.closest("[data-bib-item]");
    if (bibCard) {
      S.bibSelectedIndex = +bibCard.dataset.bibItem; save();
      const item = F.producoes.items()[S.bibSelectedIndex];
      document.querySelectorAll("#bibGrid [data-bib-item]").forEach(el => { el.classList.toggle("is-selected", el === bibCard); el.setAttribute("aria-pressed", String(el === bibCard)); });
      const slot = document.getElementById("bibInspectorBody");
      if (slot) slot.innerHTML = F.producoes.inspector(item);
      // Choosing a video always shows its details, as in the canvas.
      if (!inspectorOpen()) setInspectorOpen(true);
      return;
    }
    const bibDel = t.closest("[data-bib-del-kind]");
    if (bibDel) {
      const kind = bibDel.dataset.bibDelKind, idx = +bibDel.dataset.bibDelIdx;
      // The job id, not the index: syncVideos can reorder D.VIDEOS while the inspector stays open.
      const jobId = bibDel.dataset.bibDelJob;
      if (!confirm("Excluir este vídeo? Essa ação não pode ser desfeita.")) return;
      (jobId && window.MoneyPrinterRuntime ? window.MoneyPrinterRuntime.deleteJob(jobId) : Promise.resolve(D.VIDEOS[kind].splice(idx, 1)))
        .then(() => { showToast("Vídeo excluído"); renderView(); })
        .catch(error => showToast(error.message));
      return;
    }
    const openJobBtn = t.closest("[data-open-job]"); if (openJobBtn) { D.__openJob?.(openJobBtn.dataset.openJob); return; }
    const openBatchBtn = t.closest("[data-open-batch]");
    if (openBatchBtn) { window.MoneyPrinterRuntime.openGeneration(openBatchBtn.dataset.openBatch, openBatchBtn.dataset.batchFormat); return; }
    const stopJobBtn = t.closest("[data-stop-job]");
    if (stopJobBtn) {
      if (!confirm("Parar esta geração? O vídeo em andamento será perdido.")) return;
      window.MoneyPrinterRuntime.stopJob(stopJobBtn.dataset.stopJob).then(() => { showToast("Geração interrompida."); renderView(); }).catch(error => showToast(error.message));
      return;
    }
    const retryJobBtn = t.closest("[data-retry-job]");
    if (retryJobBtn) {
      window.MoneyPrinterRuntime.retryJob(retryJobBtn.dataset.retryJob).then(() => { showToast("Job reenviado para o Turbo"); renderView(); }).catch(error => showToast(error.message));
      return;
    }
    const deleteJobBtn = t.closest("[data-delete-job]");
    if (deleteJobBtn) {
      if (!confirm("Excluir este job? Essa ação não pode ser desfeita.")) return;
      window.MoneyPrinterRuntime.deleteJob(deleteJobBtn.dataset.deleteJob).then(() => { showToast("Job excluído"); renderView(); }).catch(error => showToast(error.message));
      return;
    }
    const stopBatchItemBtn = t.closest("[data-stop-batch-item]");
    if (stopBatchItemBtn) {
      if (!confirm("Parar esta geração? O vídeo em andamento será perdido.")) return;
      window.MoneyPrinterRuntime.stopBatchItem(stopBatchItemBtn.dataset.batchId, stopBatchItemBtn.dataset.stopBatchItem).then(() => { showToast("Geração interrompida."); renderView(); }).catch(error => showToast(error.message));
      return;
    }
    const deleteBatchItemBtn = t.closest("[data-delete-batch-item]");
    if (deleteBatchItemBtn) {
      if (!confirm("Excluir este vídeo? Essa ação não pode ser desfeita.")) return;
      window.MoneyPrinterRuntime.deleteBatchItem(deleteBatchItemBtn.dataset.batchId, deleteBatchItemBtn.dataset.deleteBatchItem).then(() => { showToast("Vídeo excluído"); renderView(); }).catch(error => showToast(error.message));
      return;
    }
    const sistemaTabBtn = t.closest("[data-sistema-tab]");
    if (sistemaTabBtn) {
      S.sistemaTab = sistemaTabBtn.dataset.sistemaTab; save();
      document.querySelectorAll("#sistemaTabs [data-sistema-tab]").forEach(el => el.classList.toggle("is-active", el === sistemaTabBtn));
      document.querySelectorAll("[data-sistema-pane]").forEach(pane => { pane.hidden = pane.dataset.sistemaPane !== sistemaTabBtn.dataset.sistemaTab; });
      // Tab switches used to only toggle [hidden]; Logs/Notificações never re-fetched,
      // so a failed first load stayed stuck and debug runs looked like "tabs unused".
      if (S.sistemaTab === "logs" && window.MoneyPrinterRuntime?.refreshLogs) {
        window.MoneyPrinterRuntime.refreshLogs();
      }
      if (S.sistemaTab === "notificacoes" && window.MoneyPrinterRuntime?.syncNotifications) {
        window.MoneyPrinterRuntime.syncNotifications().then(() => renderView()).catch(() => {});
      }
      if (S.sistemaTab === "jobs" && window.MoneyPrinterRuntime?.syncVideos) {
        window.MoneyPrinterRuntime.syncVideos();
      }
      return;
    }
    const copy = t.closest("[data-copy]");
    if (copy) {
      closePops();
      navigator.clipboard.writeText(location.origin + copy.dataset.copy).then(() => showToast("Link do vídeo copiado"), () => showToast("Não foi possível copiar o link"));
      return;
    }
    const toast = t.closest("[data-toast]"); if (toast) { showToast(toast.dataset.toast); return; }
    if (t.closest("#themeBtn")) {
      S.theme = { auto: "light", light: "dark" }[S.theme] || "auto";
      applyTheme();
      showToast(`Tema ${THEME_NAMES[S.theme]}`);
      save(); renderSbStatus(); return;
    }
    const navToggle = t.closest("[data-nav-toggle]");
    if (navToggle) {
      if (isNarrow()) document.body.classList.toggle("sidebar-open");
      else { S.navCollapsed = !S.navCollapsed; document.body.classList.toggle("nav-collapsed", S.navCollapsed); save(); }
      document.querySelectorAll("[data-nav-toggle]").forEach(b => { b.setAttribute("aria-label", navLabel()); b.title = navLabel(); });
      return;
    }
    if (t.closest("[data-inspector-toggle]")) { setInspectorOpen(!inspectorOpen()); return; }
    if (t.closest(".sb-backdrop")) { document.body.classList.remove("sidebar-open", "inspector-sheet-open"); return; }
    if (t.closest(".dr-backdrop") || t.closest("#drClose")) { closeDrawer(); return; }
    if (t.closest("#newOrgBtn")) { draft = V.newOrgRec(); S.orgTab = "dados"; go("orgnew"); return; }
    if (t.closest("#newChBtn")) { draftCh = V.newCanalRec(); S.chTab = "dados"; go("canalnovo"); return; }
    const oo = t.closest("[data-open-org]");
    if (oo) { e.preventDefault(); openOrgPage(oo.dataset.openOrg); return; }
    const ot = t.closest("[data-otab]");
    if (ot) { collectOrg(currentOrg()); S.orgTab = ot.dataset.otab; save(); renderView(); return; }
    const eo = t.closest("[data-edit-org]");
    if (eo) { S.orgName = eo.dataset.editOrg; S.orgEditing = 1; snapshotOrg(); save(); renderView(); return; }
    if (t.closest("[data-save-org]")) { saveOrg(); return; }
    if (t.closest("[data-cancel-org]")) {
      if (S.view === "orgnew") { draft = null; go("clientes"); return; }
      restoreOrg(); S.orgEditing = 0; save(); renderView(); return;
    }
    if (t.closest("[data-create-org]")) { createOrg(); return; }
    const oact = t.closest("[data-org-act]"); if (oact) { orgAction(oact.dataset.orgAct); return; }
    const chr = t.closest("[data-ch-row]"); if (chr) { openChannelPage(chr.dataset.chRow); return; }
    const cht = t.closest("[data-chtab]");
    if (cht) { if (S.chEditing) collectChannel(currentChannel()); S.chTab = cht.dataset.chtab; save(); renderView(); return; }
    const ech = t.closest("[data-edit-ch]");
    if (ech) { S.chEditing = 1; snapshotChannel(); save(); renderView(); return; }
    if (t.closest("[data-save-ch]")) { saveChannel(); return; }
    if (t.closest("[data-cancel-ch]")) {
      if (S.view === "canalnovo") { draftCh = null; go("clientes"); return; }
      restoreChannel(); S.chEditing = 0; save(); renderView(); return;
    }
    if (t.closest("[data-create-ch]")) { createChannel(); return; }
    const chact = t.closest("[data-ch-act]"); if (chact) { channelAction(chact.dataset.chAct); return; }
    if (t.closest("[data-test-prov]")) { testProvider(); return; }
    if (t.closest("[data-clear-key]")) {
      const r = V.orgRec(S.orgName); r.providerKey = ""; r.providerTest = "";
      logAudit(r, "removeu a chave de API do provedor"); save(); renderView(); showToast("Chave removida"); return;
    }
    if (t.closest("[data-ws-add]")) { const r = document.getElementById("wsNewRow"); if (r) { r.hidden = false; const e = document.getElementById("wsEmpty"); if (e) e.hidden = true; document.getElementById("wsNewName").focus(); } return; }
    if (t.closest("[data-ws-cancel]")) { const r = document.getElementById("wsNewRow"); if (r) { r.hidden = true; const e = document.getElementById("wsEmpty"); if (e) e.hidden = false; } return; }
    if (t.closest("[data-ws-save]")) { addWorkspace(); return; }
    const wsd = t.closest("[data-ws-del]");
    if (wsd) {
      const r = V.orgRec(S.orgName), i = +wsd.dataset.wsDel, w = r.workspaces[i];
      r.workspaces.splice(i, 1); logAudit(r, `excluiu o workspace ${w.name}`); save(); renderView(); showToast(`Workspace "${w.name}" excluído`); return;
    }
    const wsr = t.closest("[data-ws-rename]");
    if (wsr) {
      const r = V.orgRec(S.orgName), i = +wsr.dataset.wsRename;
      const name = prompt("Novo nome do workspace:", r.workspaces[i].name);
      if (name && name.trim()) { logAudit(r, `renomeou ${r.workspaces[i].name} para ${name.trim()}`); r.workspaces[i].name = name.trim(); save(); renderView(); showToast("Workspace renomeado"); }
      return;
    }
    const ut = t.closest("[data-user-toggle]");
    if (ut) {
      e.stopPropagation();
      const u = D.USERS.find(x => x.email === ut.dataset.userToggle);
      u.status = u.status === "canceled" ? "active" : "canceled";
      const r = V.orgRec(S.orgName); logAudit(r, `${u.status === "canceled" ? "desativou" : "reativou"} ${u.name}`);
      save(); renderView(); showToast(`${u.name} ${u.status === "canceled" ? "desativado" : "reativado"}`); return;
    }
    const oi = t.closest("[data-open-invoice]");
    if (oi) { showToast(`Fatura ${oi.dataset.openInvoice} — PDF gerado`); return; }
    const op = t.closest("[data-open-profile]");
    if (op) { closeDrawer(); S.profileUser = op.dataset.openProfile; S.profileTab = "perfil"; S.view = "perfil"; S.editing = 0; save(); renderSidebar(); renderView(); return; }
    const pt = t.closest("[data-ptab]");
    if (pt) { if (S.editing) collectProfile(); S.profileTab = pt.dataset.ptab; save(); renderView(); return; }
    const ep = t.closest("[data-edit-profile]");
    if (ep) { S.editing = 1; S.profileUser = ep.dataset.editProfile; snapshotUser(); save(); renderView(); return; }
    if (t.closest("[data-save-profile]")) { collectProfile(); S.editing = 0; save(); renderView(); showToast("Perfil e permissões salvos"); return; }
    if (t.closest("[data-cancel-profile]")) { restoreUser(); S.editing = 0; save(); renderView(); return; }
  });

  /* ── painel lateral (inspector) ─────────────── */
  function inspectorOpen() {
    const panel = document.getElementById("inspector");
    if (!panel) return false;
    return isNarrow() ? document.body.classList.contains("inspector-sheet-open") : !panel.classList.contains("is-collapsed");
  }
  function setInspectorOpen(open) {
    const panel = document.getElementById("inspector");
    if (!panel) return;
    if (isNarrow()) document.body.classList.toggle("inspector-sheet-open", open);
    else {
      S.inspectorClosed = Object.assign({}, S.inspectorClosed, { [S.view]: !open });
      panel.classList.toggle("is-collapsed", !open); save();
    }
    const label = `${open ? "Ocultar" : "Mostrar"} ${(VIEWS[S.view] || {}).asideLabel || "painel"}`;
    document.querySelectorAll("[data-inspector-toggle]").forEach(b => { b.setAttribute("aria-expanded", String(open)); b.setAttribute("aria-label", label); b.title = label; });
  }

  /* ── drawer ─────────────────────────────────── */
  function openDrawer(cfg) {
    document.getElementById("drHead").innerHTML =
      `<div style="flex:1;min-width:0"><div class="dr-title">${cfg.title}</div><div class="dr-sub">${cfg.sub}</div></div>
       <button class="icon-btn" id="drClose" aria-label="Fechar"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg></button>`;
    document.getElementById("drBody").innerHTML = cfg.body;
    document.getElementById("drFoot").innerHTML = cfg.footer || "";
    document.body.classList.add("drawer-open");
  }
  function closeDrawer() { document.body.classList.remove("drawer-open"); }

  /* ── organização: página, edição e criação ──── */
  let draft = null, orgSnapshot = null, draftCh = null, chSnapshot = null, criarPoll = null;
  function currentOrg() {
    if (S.view === "orgnew") return draft;
    if (S.view === "org" && S.orgEditing) return V.orgRec(S.orgName);
    return null;
  }
  function openOrgPage(name) {
    closeDrawer(); S.orgName = name; S.orgTab = "dados"; S.orgEditing = 0; go("org");
  }
  function openChannelPage(id) {
    S.channelId = id; S.chTab = "dados"; S.chEditing = 0; go("canal");
  }
  function collectChannel(rec) {
    if (!rec) return;
    document.querySelectorAll("#viewBody [data-cfield]").forEach(el => {
      const f = el.dataset.cfield;
      rec[f] = el.type === "checkbox" ? (el.checked ? 1 : 0) : el.value.trim();
    });
    document.querySelectorAll("#viewBody [data-vfield]").forEach(el => {
      const [format, field] = el.dataset.vfield.split(".");
      rec.video_defaults = rec.video_defaults || {};
      rec.video_defaults[format] = rec.video_defaults[format] || {};
      rec.video_defaults[format][field] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value.trim();
    });
    document.querySelectorAll("#viewBody [data-visual-guide]").forEach(el => {
      rec.visual_guides = rec.visual_guides || { short: "", long: "" };
      rec.visual_guides[el.dataset.visualGuide] = el.value.trim();
    });
  }
  function currentChannel() {
    if (S.view === "canalnovo") return draftCh;
    if (S.view === "canal" && S.chEditing) return V.canalRec(S.channelId);
    return null;
  }
  function snapshotChannel() { chSnapshot = JSON.parse(JSON.stringify(V.canalRec(S.channelId))); }
  function restoreChannel() { const r = V.canalRec(S.channelId); if (r && chSnapshot) Object.assign(r, JSON.parse(JSON.stringify(chSnapshot))); }
  function saveChannel() {
    const rec = V.canalRec(S.channelId);
    if (!rec) return;
    collectChannel(rec);
    window.MoneyPrinterRuntime.saveChannel(rec.id, {
      niche: rec.niche, language: rec.language, system_prompt: rec.system_prompt || "", publish_privacy: rec.publish_privacy || "private",
      persona: rec.persona || "", visual_style: rec.visual_style || "", image_source: rec.image_source || "", ai_mix_rule: rec.ai_mix_rule || "", thumbnail_prompt: rec.thumbnail_prompt || "",
      video_defaults: rec.video_defaults, visual_guides: rec.visual_guides || { short: "", long: "" },
    })
      .then(() => { S.chEditing = 0; save(); renderView(); showToast("Canal salvo"); })
      .catch(error => showToast(error.message));
  }
  function createChannel() {
    collectChannel(draftCh);
    // Opened synchronously inside the click, or the popup blocker eats the login tab.
    const win = window.open("", "_blank");
    window.MoneyPrinterRuntime.connectChannel(draftCh, win)
      .then(() => { draftCh = null; go("clientes"); showToast("Conclua o login na nova aba. O canal aparece aqui quando você voltar."); })
      .catch(error => { if (win) win.close(); showToast(error.message); });
  }
  function channelAction(act) {
    const rec = V.canalRec(S.channelId);
    if (!rec) return;
    if (act === "disconnect" && !confirm(`Desconectar o canal "${rec.name}"? Vídeos já publicados continuam na plataforma.`)) return;
    const win = act === "reconnect" ? window.open("", "_blank") : null;
    window.MoneyPrinterRuntime.channelAction(rec, act, win)
      .then(() => {
        if (act === "disconnect") { go("clientes"); showToast("Canal desconectado"); return; }
        if (act === "reconnect") { showToast("Conclua o login na nova aba."); return; }
        const current = V.canalRec(S.channelId);
        renderView(); showToast(current && current.status === "connected" ? "Canal conectado" : "Canal ainda não está conectado");
      })
      .catch(error => { if (win) win.close(); showToast(error.message); });
  }
  function collectOrg(rec) {
    if (!rec) return;
    document.querySelectorAll("#viewBody [data-ofield]").forEach(el => {
      const f = el.dataset.ofield;
      if (el.type === "radio") { if (el.checked) rec[f] = el.value; return; }
      rec[f] = el.type === "checkbox" ? (el.checked ? 1 : 0) : el.value.trim();
    });
  }
  function snapshotOrg() { const r = V.orgRec(S.orgName); orgSnapshot = Object.assign({}, r); }
  function restoreOrg() { const r = V.orgRec(S.orgName); if (orgSnapshot) Object.assign(r, orgSnapshot); }
  function syncOrgRow(prevName, rec) {
    const row = D.CUSTOMERS.find(c => c[0] === prevName);
    if (row) { row[0] = rec.name; row[1] = rec.plan; row[3] = rec.mrr; row[6] = rec.status; }
    if (prevName !== rec.name && D.ORGREC) { delete D.ORGREC[prevName]; D.ORGREC[rec.name] = rec; }
  }
  function saveOrg() {
    const prev = S.orgName, rec = V.orgRec(prev);
    collectOrg(rec);
    if (!rec.name) { rec.name = prev; }
    syncOrgRow(prev, rec);
    S.orgName = rec.name; S.orgEditing = 0; save(); renderView();
    showToast("Organização salva");
  }
  function createOrg() {
    collectOrg(draft);
    if (!draft.name) {
      S.orgTab = "dados"; renderView();
      const f = document.querySelector('#viewBody [data-ofield="name"]'); if (f) f.focus();
      showToast("Informe o nome da organização"); return;
    }
    const rec = draft;
    D.CUSTOMERS.unshift([rec.name, rec.plan, Number(rec.users) || 1, rec.mrr || "R$ 0", Number(rec.usage) || 0, Number(rec.health) || 100, rec.status || "trialing"]);
    D.ORGREC = D.ORGREC || {}; D.ORGREC[rec.name] = rec;
    D.ORGS.push({ id: rec.slug || rec.name.toLowerCase(), name: rec.name, short: rec.name.slice(0, 2).toUpperCase(), plan: rec.plan, color: "#0f766e" });
    draft = null;
    S.orgName = rec.name; S.orgTab = "dados"; S.orgEditing = 0; go("org");
    showToast(`Organização "${rec.name}" criada`);
  }
  let snapshot = null;
  function stamp() {
    const d = new Date();
    const p = n => String(n).padStart(2, "0");
    return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  function logAudit(rec, action) {
    if (!rec) return;
    rec.audit = rec.audit || [];
    rec.audit.unshift([stamp(), "Você (admin)", action, "191.34.20.11"]);
  }
  function addWorkspace() {
    const rec = V.orgRec(S.orgName);
    const name = (document.getElementById("wsNewName").value || "").trim();
    if (!name) { document.getElementById("wsNewName").focus(); showToast("Informe o nome do workspace"); return; }
    rec.workspaces = rec.workspaces || [];
    rec.workspaces.push({ name, owner: rec.owner || "—", users: 0, projects: 0, env: document.getElementById("wsNewEnv").value });
    logAudit(rec, `criou o workspace ${name}`);
    save(); renderView(); showToast(`Workspace "${name}" criado`);
  }
  function testProvider() {
    const rec = V.orgRec(S.orgName);
    if (!rec.providerKey) {
      rec.providerTest = "Falha: nenhuma chave de API configurada.";
      save(); renderView(); showToast("Configure a chave de API primeiro"); return;
    }
    rec.providerTest = `Conexão com ${rec.provider} verificada às ${stamp()} · latência 412 ms`;
    logAudit(rec, `testou a conexão com ${rec.provider}`);
    save(); renderView(); showToast(`Conexão com ${rec.provider} OK`);
  }
  function orgAction(act) {
    const rec = V.orgRec(S.orgName);
    if (act === "rebill") { logAudit(rec, "reprocessou a cobrança do ciclo"); showToast("Reprocessamento de cobrança enviado"); }
    else if (act === "revoke") { logAudit(rec, "revogou todas as sessões da organização"); showToast("Sessões da organização revogadas"); }
    else if (act === "invite") { logAudit(rec, `reenviou convite para ${rec.ownerEmail || "o owner"}`); showToast("Convite reenviado ao owner"); }
    else if (act === "suspend") { rec.status = "canceled"; syncOrgRow(rec.name, rec); logAudit(rec, "suspendeu a organização"); showToast("Organização suspensa"); }
    else if (act === "reactivate") { rec.status = "active"; syncOrgRow(rec.name, rec); logAudit(rec, "reativou a organização"); showToast("Organização reativada"); }
    else if (act === "export") { showToast(`${(rec.audit || []).length} eventos exportados em CSV`); return; }
    save(); renderView();
  }
  function currentUser() { return D.USERS.find(x => x.email === S.profileUser); }
  function snapshotUser() {
    const u = currentUser(); if (!u) return;
    snapshot = Object.assign({}, u, { perms: (u.perms || D.PERMS).map(p => p.slice()) });
  }
  function restoreUser() {
    const u = currentUser(); if (!u || !snapshot) return;
    Object.assign(u, snapshot);
    u.perms = snapshot.perms.map(p => p.slice());
  }
  function collectProfile() {
    const u = currentUser(); if (!u) return;
    document.querySelectorAll("#viewBody [data-field]").forEach(el => {
      const f = el.dataset.field;
      u[f] = el.type === "checkbox" ? el.checked : el.value.trim() || u[f];
    });
    document.querySelectorAll("#viewBody [data-perm]").forEach(el => {
      const [ri, ci] = el.dataset.perm.split("-").map(Number);
      if (u.perms && u.perms[ri]) u.perms[ri][ci + 1] = el.checked ? 1 : 0;
    });
  }
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { closeDrawer(); closePops(); document.body.classList.remove("sidebar-open", "inspector-sheet-open"); }
  });

  /* ── toast ──────────────────────────────────── */
  function showToast(msg) {
    const wrap = document.getElementById("toasts");
    const el = document.createElement("div");
    el.className = "toast";
    const dot = document.createElement("span"); dot.className = "t-dot";
    el.append(dot, document.createTextNode(String(msg || "")));
    wrap.appendChild(el);
    setTimeout(() => { el.style.transition = "opacity .2s"; el.style.opacity = "0"; setTimeout(() => el.remove(), 220); }, 2600);
  }

  /* ── comportamentos por view ────────────────── */
  const CRIAR_STEP_ICON = {
    done: '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#34C759"/><path d="M7.5 12.5l3 3 6-7" fill="none" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    active: '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="var(--separator)" stroke-width="2.5"/><path d="M12 3a9 9 0 0 1 9 9" fill="none" stroke="var(--accent-text)" stroke-width="2.5" stroke-linecap="round"/></svg>',
    pending: '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="var(--separator)" stroke-width="2"/></svg>',
    error: '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#FF3B30"/><path d="M12 7v6M12 16.5v.5" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round"/></svg>',
  };
  const CRIAR_STEP_LABELS = ["Roteiro", "Revisão do texto", "Termos de busca", "Escolha das cenas", "Narração e montagem", "Revisão final"];
  async function paintCriarInspector() {
    const box = document.getElementById("criarInspectorBody");
    if (!box) return;
    const jobs = D.PENDING_JOBS || [];
    if (!jobs.length) { box.innerHTML = `<div class="insp-empty">Nada em andamento agora. Peça um vídeo na conversa e ele aparece aqui.</div>`; return; }
    // A batch item without a job_id yet (roteiro/revisão/termos/cenas) has no /jobs/{id} to fetch.
    const details = await Promise.all(jobs.map(j => j.isBatchItem ? j : window.MoneyPrinterRuntime.request(`/jobs/${encodeURIComponent(j.id)}`).catch(() => j)));
    if (!document.body.contains(box)) return;
    const channelName = job => { const id = (job.publications || []).find(p => p.channel_id)?.channel_id || job.channel_id || job.channelId; return (D.CHANNELS.find(c => c.id === id) || {}).name || "Biblioteca"; };
    box.innerHTML = details.map(job => {
      const info = window.MoneyPrinterRuntime.criarStageInfo(job);
      return `<div class="insp-group criar-job-card">
          <div class="criar-job-hd">
            <div class="criar-job-thumb" aria-hidden="true"></div>
            <div class="criar-job-meta">
              <strong>${safe(job.subject)}</strong>
              <span>${safe(job.format === "long" ? "Vídeo longo" : "Short")} · ${safe(channelName(job))}</span>
              <span class="criar-job-stage">${safe(info.label)}</span>
            </div>
          </div>
          <div class="criar-job-progress" role="progressbar" aria-label="Andamento" aria-valuenow="${Math.round(info.pct)}" aria-valuemin="0" aria-valuemax="100"><div style="width:${info.pct}%"></div></div>
          ${job.isBatchItem ? "" : `<button class="btn sm" type="button" data-open-job="${safe(job.id)}">Abrir</button>`}
        </div>
        <ol class="criar-job-steps" aria-label="Etapas">${CRIAR_STEP_LABELS.map((label, i) => `<li class="is-${info.steps[i]}">${CRIAR_STEP_ICON[info.steps[i]]}${label}</li>`).join("")}</ol>
        ${info.steps.includes("error") ? `<div class="insp-group criar-job-tip"><svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#FF9F0A"/><path d="M12 7v6M12 16.5v.5" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round"/></svg><span>${safe(job.error || "Precisa de atenção.")}</span></div>` : ""}`;
    }).join("");
  }
  function afterRender() {
    const body = document.getElementById("viewBody");
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindAssistantChat(body);
    const criarInspector = body.querySelector("#criarInspectorBody");
    if (criarInspector) {
      paintCriarInspector();
      if (criarPoll) clearInterval(criarPoll);
      criarPoll = setInterval(() => {
        if (!document.body.contains(criarInspector)) { clearInterval(criarPoll); criarPoll = null; return; }
        const active = (D.PENDING_JOBS || []).some(j => j.state === "queued" || j.state === "running" || j.isBatchItem);
        if (!active) { paintCriarInspector(); return; }
        window.MoneyPrinterRuntime.syncVideos().then(() => { paintCriarInspector(); renderSidebar(); });
      }, 15000);
    } else if (criarPoll) { clearInterval(criarPoll); criarPoll = null; }
    const bibSearch = body.querySelector("#bibSearch");
    if (bibSearch) bibSearch.addEventListener("input", () => {
      const filterLabel = ["Pronto", "Em produção", "Pausado", "Publicado"].includes(S.bibFilter) ? S.bibFilter : "Todos";
      const grid = document.getElementById("bibGrid");
      if (grid) grid.innerHTML = F.producoes.search(bibSearch.value, filterLabel, S.bibSelectedIndex);
    });
    const channelLanguage = body.querySelector('[data-cfield="language"]');
    const channelVoices = [...body.querySelectorAll('[data-vfield$=".voice_name"]')];
    const syncChannelVoices = () => {
      if (!channelLanguage) return;
      const prefix = `${channelLanguage.value.split("-")[0]}-`;
      channelVoices.forEach(channelVoice => {
        [...channelVoice.options].forEach(option => { option.hidden = !option.value.startsWith(prefix); });
        if (!channelVoice.value.startsWith(prefix)) channelVoice.value = [...channelVoice.options].find(option => option.value.startsWith(prefix))?.value || "";
      });
    };
    if (channelLanguage && channelVoices.length) {
      syncChannelVoices();
      channelLanguage.addEventListener("change", syncChannelVoices);
    }
    const channelVideoTabs = body.querySelector("[data-channel-video-tabs]");
    if (channelVideoTabs) {
      channelVideoTabs.addEventListener("click", event => {
        const tab = event.target.closest("[data-channel-video-tab]");
        if (!tab) return;
        channelVideoTabs.querySelectorAll("[data-channel-video-tab]").forEach(item => item.classList.toggle("is-active", item === tab));
        body.querySelectorAll("[data-channel-video-pane]").forEach(pane => { pane.hidden = pane.dataset.channelVideoPane !== tab.dataset.channelVideoTab; });
      });
    }
    const channelPlatform = body.querySelector('[data-cfield="platform"]');
    const syncChannelVideoFormats = () => {
      if (!channelPlatform) return;
      const isTikTok = channelPlatform.value === "TikTok";
      body.querySelectorAll('[data-channel-video-tab="long"], [data-channel-video-pane="long"]').forEach(element => { element.hidden = isTikTok; });
      if (isTikTok) {
        const shortTab = body.querySelector('[data-channel-video-tab="short"]');
        if (shortTab) shortTab.click();
      }
    };
    if (channelPlatform) {
      syncChannelVideoFormats();
      channelPlatform.addEventListener("change", syncChannelVideoFormats);
    }
    body.querySelectorAll("[data-ws-env]").forEach(s => s.addEventListener("change", () => {
      const r = V.orgRec(S.orgName), i = +s.dataset.wsEnv;
      r.workspaces[i].env = s.value; logAudit(r, `alterou o ambiente de ${r.workspaces[i].name} para ${s.value}`);
      save(); showToast("Ambiente atualizado");
    }));
    body.querySelectorAll('[data-ofield="provider"]').forEach(r => r.addEventListener("change", () => {
      const rec = currentOrg(); if (!rec) return;
      collectOrg(rec); rec.provider = r.value; rec.providerModel = ""; rec.providerFallback = "Nenhum"; rec.providerBase = "";
      renderView();
    }));

    /* configurações: descartar volta ao que está salvo no Gateway */
    const cfgDiscard = body.querySelector("#cfgDiscardBtn");
    if (cfgDiscard) cfgDiscard.addEventListener("click", () => {
      body.querySelectorAll("#cfgBody input").forEach(el => { if (el.type !== "checkbox") el.value = ""; });
      if (D.__savedProviders) D.__providers = structuredClone(D.__savedProviders);
      const reload = window.MoneyPrinterRuntime && window.MoneyPrinterRuntime.fetchProviders;
      (reload ? reload() : Promise.resolve()).catch(() => {}).then(() => { body.dataset.screen = ""; renderView(); showToast("Alterações descartadas"); });
    });
    /* notificações: marcar como lida / marcar todas */
    const notifBody = body.querySelector("#notifBody");
    if (notifBody) {
      notifBody.addEventListener("click", async e => {
        const row = e.target.closest("[data-notif]"); if (!row) return;
        const n = D.NOTIFICATIONS.find(x => String(x.id) === row.dataset.notif);
        if (n && !n.read) {
          try {
            await window.MoneyPrinterRuntime.request(`/notifications/${encodeURIComponent(n.id)}/read`, { method: "PATCH" });
            n.read = true; renderSidebar(); renderView();
          } catch (error) { showToast(error.message); }
        }
      });
      const allBtn = body.querySelector("#notifReadAll");
      if (allBtn) allBtn.addEventListener("click", async e => {
        e.stopPropagation();
        try {
          await window.MoneyPrinterRuntime.request("/notifications/read-all", { method: "POST" });
          D.NOTIFICATIONS.forEach(n => n.read = true);
          renderSidebar(); renderView(); showToast("Todas as notificações marcadas como lidas");
        } catch (error) { showToast(error.message); }
      });
    }

    /* Gerador de vídeo real, via Gateway same-origin. */
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindGenerator(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindConfigSettings(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindYoutubeLibraryPublish(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindAgents(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindGrowth(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindAnalytics(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindJobsWorkers(body, showToast);
    if (window.MoneyPrinterRuntime) window.MoneyPrinterRuntime.bindLogs(body, showToast, log => openDrawer(V.logDrawer(log)));

    /* vídeos recentes: filtro por formato + modo de visualização + filtro avançado */
    const vidTabs = body.querySelector("#vidTabs"), vidView = body.querySelector("#vidView");
    if (vidTabs) {
      const curFmt = () => vidTabs.querySelector(".sev-tab.is-on").dataset.vidfmt;
      const curView = () => vidView ? vidView.querySelector(".sev-tab.is-on").dataset.vidview : "grid";
      const chSel = body.querySelector("#vidFilterChannel"), plSel = body.querySelector("#vidFilterPlatform"), tiSel = body.querySelector("#vidFilterTitle");
      const curFilt = () => ({ channel: chSel ? chSel.value : "", platform: plSel ? plSel.value : "", title: tiSel ? tiSel.value : "" });
      const rerender = () => { body.querySelector("#vidBody").innerHTML = V.videoGrids(curFmt(), curView(), curFilt()); };
      vidTabs.addEventListener("click", e => {
        const b = e.target.closest(".sev-tab"); if (!b) return;
        vidTabs.querySelectorAll(".sev-tab").forEach(x => x.classList.remove("is-on"));
        b.classList.add("is-on");
        rerender();
        e.stopPropagation();
      }, true);
      if (vidView) vidView.addEventListener("click", e => {
        const b = e.target.closest(".sev-tab"); if (!b) return;
        vidView.querySelectorAll(".sev-tab").forEach(x => x.classList.remove("is-on"));
        b.classList.add("is-on");
        rerender();
        e.stopPropagation();
      }, true);
      const advBtn = body.querySelector("#vidAdvBtn"), advPanel = body.querySelector("#vidAdvPanel");
      if (advBtn) advBtn.addEventListener("click", () => {
        advPanel.style.display = advPanel.style.display === "none" ? "flex" : "none";
        advBtn.classList.toggle("primary", advPanel.style.display !== "none");
      });
      if (chSel) chSel.addEventListener("change", rerender);
      if (plSel) plSel.addEventListener("change", rerender);
      if (tiSel) tiSel.addEventListener("input", rerender);
      const clearBtn = body.querySelector("#vidFilterClear");
      if (clearBtn) clearBtn.addEventListener("click", () => { if (chSel) chSel.value = ""; if (plSel) plSel.value = ""; if (tiSel) tiSel.value = ""; rerender(); });

      const vidBody = body.querySelector("#vidBody"), bulkBar = body.querySelector("#vidBulkBar");
      function syncVidBulk() {
        const boxes = [...vidBody.querySelectorAll(".vid-cbx")];
        const n = boxes.filter(b => b.checked).length;
        bulkBar.classList.toggle("is-on", n > 0);
        const cnt = body.querySelector("#vidBbCount"); if (cnt) cnt.textContent = n + (n === 1 ? " selecionado" : " selecionados");
        const selAll = vidBody.querySelector("#vidSelAll"); if (selAll) selAll.checked = n > 0 && n === boxes.length;
      }
      vidBody.addEventListener("change", e => {
        if (e.target.id === "vidSelAll") { vidBody.querySelectorAll(".vid-cbx").forEach(b => { b.checked = e.target.checked; }); syncVidBulk(); return; }
        if (e.target.classList.contains("vid-cbx")) syncVidBulk();
      });
      vidBody.addEventListener("click", async e => {
        const del = e.target.closest("[data-vid-del-kind]");
        if (del) {
          // The job id, not the list index: a background sync can reorder D.VIDEOS under an open menu.
          const jobId = del.dataset.vidDelJob;
          if (!confirm("Excluir este vídeo? Essa ação não pode ser desfeita.")) return;
          if (jobId && window.MoneyPrinterRuntime) {
            try { await window.MoneyPrinterRuntime.deleteJob(jobId); showToast("Vídeo excluído"); }
            catch (error) { showToast(error.message); }
          } else {
            D.VIDEOS[del.dataset.vidDelKind].splice(+del.dataset.vidDelIdx, 1);
            rerender();
            showToast("Vídeo excluído");
          }
        }
      });
      const delBtn = body.querySelector("#vidDeleteBtn");
      if (delBtn) delBtn.addEventListener("click", async () => {
        const boxes = [...vidBody.querySelectorAll(".vid-cbx:checked")];
        if (!boxes.length) return;
        const jobIds = boxes.map(b => { const e = D.VIDEOS[b.dataset.vidKind][+b.dataset.vidIdx]; return e && e[4]; }).filter(Boolean);
        if (jobIds.length && window.MoneyPrinterRuntime) {
          try { await Promise.all(jobIds.map(id => window.MoneyPrinterRuntime.deleteJob(id))); showToast(jobIds.length + " vídeo(s) excluído(s)"); }
          catch (error) { showToast(error.message); }
          return;
        }
        const byKind = { vert: [], horiz: [] };
        boxes.forEach(b => byKind[b.dataset.vidKind].push(+b.dataset.vidIdx));
        Object.keys(byKind).forEach(k => byKind[k].sort((a, b) => b - a).forEach(i => D.VIDEOS[k].splice(i, 1)));
        const n = boxes.length;
        rerender();
        showToast(`${n} ${n === 1 ? "vídeo excluído" : "vídeos excluídos"}`);
      });
    }
    const uBody = body.querySelector("#uBody");
    if (uBody) {
      const org = D.ORGS.find(o => o.id === S.org);
      const base = D.USERS.filter(u => S.org === "all" || u.org === org.name.replace(" Organization", ""));
      const q = body.querySelector("#uSearch"), rl = body.querySelector("#uRole"), st = body.querySelector("#uStatus");
      const apply = () => {
        const s = (q.value || "").toLowerCase();
        const rows = base.filter(u =>
          (!s || (u.name + u.email + u.role).toLowerCase().includes(s)) &&
          (rl.value.startsWith("Todos") || u.role === rl.value) &&
          (st.value.startsWith("Todos") || u.status === st.value));
        uBody.innerHTML = V.userRows(rows);
        body.querySelector("#uCount").textContent = rows.length + (rows.length === 1 ? " usuário" : " usuários");
        syncBulk();
      };
      [q, rl, st].forEach(el => el.addEventListener("input", apply));
      const selAll = body.querySelector("#selAll");
      function syncBulk() {
        const boxes = [...uBody.querySelectorAll(".row-cbx")];
        const n = boxes.filter(b => b.checked).length;
        boxes.forEach(b => b.closest("tr").classList.toggle("is-sel", b.checked));
        const bar = body.querySelector("#bulkbar");
        bar.classList.toggle("is-on", n > 0);
        body.querySelector("#bbCount").textContent = n + (n === 1 ? " usuário selecionado" : " usuários selecionados");
        selAll.checked = n > 0 && n === boxes.length;
      }
      selAll.addEventListener("change", () => {
        uBody.querySelectorAll(".row-cbx").forEach(b => { b.checked = selAll.checked; });
        syncBulk();
      });
      uBody.addEventListener("click", e => {
        if (e.target.classList.contains("row-cbx")) { syncBulk(); return; }
        const tr = e.target.closest("[data-user]"); if (!tr) return;
        openDrawer(V.userDrawer(D.USERS.find(u => u.email === tr.dataset.user)));
      });
      body.querySelector("#bulkbar").addEventListener("click", e => {
        const b = e.target.closest("[data-bulk]"); if (!b) return;
        const n = uBody.querySelectorAll(".row-cbx:checked").length;
        showToast(`${b.dataset.bulk} — ${n} ${n === 1 ? "usuário" : "usuários"}`);
        uBody.querySelectorAll(".row-cbx").forEach(x => { x.checked = false; });
        syncBulk();
      });
    }

    /* clientes: drawer por organização */
    const orgRows = body.querySelectorAll("[data-org-row]");
    orgRows.forEach(tr => tr.addEventListener("click", () => openOrgPage(tr.dataset.orgRow)));
  }

  /* ── boot ───────────────────────────────────── */
  (async () => {
    let startupError = null;
    try {
      await window.MoneyPrinterRuntime.establishRuntime();
      D.__status = await window.MoneyPrinterRuntime.request("/status");
    } catch (error) {
      startupError = error;
      console.error("Falha ao iniciar o Cockpit local", error);
    }
    document.body.classList.toggle("nav-collapsed", !!S.navCollapsed);
    renderSidebar(); renderView();
    window.MoneyPrinterRuntime.syncChatHistory();
    if (startupError) showToast(startupError.message || "Não foi possível iniciar o Cockpit local.");
    fetch("/api/version", { credentials: "same-origin" }).then(async response => {
      if (!response.ok) return;
      D.__appVersion = (await response.json()).version;
      renderSbStatus();
    }).catch(() => { /* a versão não deve bloquear o cockpit */ });
  })();
})();
