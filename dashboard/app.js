(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const nf = new Intl.NumberFormat("zh-CN");

  const state = {
    data: null,
    source: "live",
    error: null,
    search: "",
    stage: "all",
    sort: "remaining",
    savedPrices: null,
    savedReview: null,
    pricing: null,
    pricingError: null,
    selectedModel: null,
    compare: null,
    prices: {
      priceIn: "",
      priceOut: "",
      tokensPerWord: 1.4,
      tokensPerChar: 1.5,
    },
    review: {
      priceIn: "",
      priceOut: "",
      outputRatio: 0.3,
      inputPerChar: 1.0,
    },
  };

  const fmtInt = (value) => (value === null || value === undefined ? "—" : nf.format(Math.round(value)));
  const fmtPct = (value) => (value === null || value === undefined ? "—" : `${(value * 100).toFixed(1)}%`);
  const fmtMoney = (value) => (value === null || value === undefined ? "—" : `$${value.toFixed(2)}`);
  const fmtHours = (value) => (value === null || value === undefined ? "—" : `${Number(value).toFixed(1)} 小时`);
  const numOrNull = (value) => {
    const n = Number.parseFloat(value);
    return Number.isFinite(n) ? n : null;
  };

  function escapeHTML(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function statusClass(status) {
    if (!status) return "empty";
    if (status.includes("终检") || status.includes("定稿")) return "final";
    if (status.includes("复核") || status.includes("审校") || status.includes("润色")) return "review";
    if (status.includes("初译") || status.includes("已译") || status.includes("翻译")) return "draft";
    if (status.includes("完成")) return "final";
    return "empty";
  }

  function progressLine(progress) {
    const pct = progress === null || progress === undefined ? 0 : Math.max(0, Math.min(1, progress));
    return `
      <div class="progress-line">
        <div class="bar" aria-hidden="true"><span style="width:${(pct * 100).toFixed(1)}%"></span></div>
        <span>${fmtPct(progress)}</span>
      </div>`;
  }

  function formatTime(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  async function fetchJSON(url) {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
    const type = response.headers.get("content-type") || "";
    if (!type.includes("json")) throw new Error("not json");
    return response.json();
  }

  function loadPriceState() {
    try {
      state.savedPrices = JSON.parse(localStorage.getItem("dashboard.prices") || "null");
      state.savedReview = JSON.parse(localStorage.getItem("dashboard.reviewPrices") || "null");
    } catch {
      state.savedPrices = null;
      state.savedReview = null;
    }
  }

  function savePriceState() {
    state.savedPrices = { ...state.prices };
    try {
      localStorage.setItem("dashboard.prices", JSON.stringify(state.prices));
    } catch {
      // ignore storage failures
    }
  }

  function saveReviewState() {
    state.savedReview = { ...state.review };
    try {
      localStorage.setItem("dashboard.reviewPrices", JSON.stringify(state.review));
    } catch {
      // ignore storage failures
    }
  }

  function applyDefaults(data) {
    const defaults = data?.defaults || {};
    const saved = state.savedPrices || {};
    const savedReview = state.savedReview || {};
    state.prices = {
      priceIn: saved.priceIn ?? (defaults.price_in ?? ""),
      priceOut: saved.priceOut ?? (defaults.price_out ?? ""),
      tokensPerWord: saved.tokensPerWord ?? (defaults.tokens_per_word ?? 1.4),
      tokensPerChar: saved.tokensPerChar ?? (defaults.tokens_per_char ?? 1.5),
    };
    state.review = {
      priceIn: savedReview.priceIn ?? (defaults.review_price_in ?? state.prices.priceIn ?? ""),
      priceOut: savedReview.priceOut ?? (defaults.review_price_out ?? state.prices.priceOut ?? ""),
      outputRatio: savedReview.outputRatio ?? (defaults.review_output_ratio ?? 0.3),
      inputPerChar: savedReview.inputPerChar ?? (defaults.review_input_per_char ?? 1.0),
    };
  }

  async function loadData() {
    const params = new URLSearchParams(location.search);
    const demo = params.get("demo") === "1";
    const fixture = params.get("fixture");

    if (fixture === "empty") {
      const data = await fetchJSON("fixtures/empty.json");
      return { data, source: "fixture" };
    }
    if (demo) {
      const data = await fetchJSON("demo-data.json");
      return { data, source: "demo" };
    }

    try {
      const data = await fetchJSON("/api/data");
      return { data, source: "live" };
    } catch {
      // 静态导出模式：data.json 与 index.html 同目录
      try {
        const data = await fetchJSON("data.json");
        return { data, source: "static" };
      } catch {
        return { data: null, source: "none" };
      }
    }
  }

  async function loadPricing() {
    try {
      const pricing = await fetchJSON("pricing.json");
      if (pricing && Array.isArray(pricing.models)) {
        state.pricing = pricing;
        state.pricingError = null;
        return;
      }
      state.pricingError = "pricing.json 格式不正确";
    } catch {
      state.pricingError = "未找到 pricing.json";
    }
  }

  function updateChrome() {
    const data = state.data;
    $("#workspace-label").textContent = data?.workspace?.label
      ? `工作区：${data.workspace.label}`
      : "";
    $("#generated-at").textContent = data?.generated_at
      ? `数据 ${formatTime(data.generated_at)}`
      : "";

    const shutdown = $("#shutdown");
    if (shutdown) {
      shutdown.classList.toggle("hidden", state.source !== "live");
    }

    const notice = $("#notice");
    const text = $("#notice-text");
    const action = $("#notice-action");
    if (state.source === "fixture") {
      text.textContent = "当前显示测试数据。";
      action.textContent = "使用我自己的工作区";
      action.href = "?";
      notice.classList.remove("hidden");
    } else if (state.source === "demo") {
      text.textContent = "当前显示示例数据，不是你的项目。";
      action.textContent = "使用我自己的工作区";
      action.href = "?";
      notice.classList.remove("hidden");
    } else if (state.source === "static") {
      text.textContent = "当前显示静态导出的数据；重新生成 data.json 后刷新。";
      action.textContent = "尝试连接本地服务";
      action.href = "?";
      notice.classList.remove("hidden");
    } else {
      notice.classList.add("hidden");
    }
  }

  function renderWelcome() {
    const hasData = state.data && Array.isArray(state.data.projects);
    const empty = hasData && state.data.projects.length === 0;
    const title = empty ? "这个工作区还没有项目" : "连接你的翻译工作区";
    const lead = empty
      ? "目录存在，但没有发现可识别的项目。"
      : "概览只读；对照页的段落编辑与导出只写入项目目录。";

    $("#app").innerHTML = `
      <section class="welcome">
        <h1>${escapeHTML(title)}</h1>
        <p>${escapeHTML(lead)}</p>
        <p>在本地启动服务，或把导出的 JSON 放到 <code>dashboard/</code> 下：</p>
        <pre>python scripts/dashboard_server.py --workspace .</pre>
        <p>每个项目至少需要一个 <code>project.json</code>，或 <code>notes/progress.csv</code> 或 <code>chapters/</code> 目录。</p>
        <div class="actions">
          <a class="btn primary" href="?demo=1">加载示例数据</a>
          <button class="btn" type="button" id="welcome-refresh">刷新</button>
        </div>
        ${state.error ? `<p class="error">${escapeHTML(state.error)}</p>` : ""}
      </section>`;
    $("#welcome-refresh")?.addEventListener("click", refresh);
  }

  function renderOverview() {
    if (!state.data || !Array.isArray(state.data.projects) || state.data.projects.length === 0) {
      renderWelcome();
      return;
    }

    const { totals } = state.data;
    const stages = [...new Set(state.data.projects.map((p) => p.stage).filter(Boolean))];

    $("#app").innerHTML = `
      <div class="page-head">
        <div>
          <h1>项目总览</h1>
          <p>按正文原文词数加权；成本仅为剩余首译估算。</p>
        </div>
        <div class="page-actions">
          <span class="meta-text">${escapeHTML(state.data.workspace?.label || "")} · ${state.data.projects.length} 个项目</span>
          <button class="btn primary" type="button" id="new-project">新建项目</button>
        </div>
      </div>

      <section class="summary" aria-label="汇总">
        <div class="summary-item"><div class="summary-label">项目数</div><div class="summary-value">${fmtInt(totals.projects)}</div></div>
        <div class="summary-item"><div class="summary-label">原文词数</div><div class="summary-value">${fmtInt(totals.total_words)}</div></div>
        <div class="summary-item"><div class="summary-label">已译词数</div><div class="summary-value">${fmtInt(totals.translated_words)}</div></div>
        <div class="summary-item"><div class="summary-label">首译进度</div><div class="summary-value">${fmtPct(totals.progress)}</div></div>
        <div class="summary-item"><div class="summary-label">译文汉字</div><div class="summary-value">${fmtInt(totals.translated_cjk)}</div></div>
        <div class="summary-item"><div class="summary-label">PDF 页数</div><div class="summary-value">${fmtInt(totals.pdf_pages)}</div></div>
      </section>

      <div class="toolbar">
        <input id="search" type="search" placeholder="搜索书名、作者或 slug" autocomplete="off">
        <select id="stage-filter" aria-label="按阶段筛选">
          <option value="all">全部阶段</option>
          ${stages.map((s) => `<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join("")}
        </select>
        <select id="sort" aria-label="排序">
          <option value="remaining">按剩余词数</option>
          <option value="progress">按进度</option>
          <option value="words">按原文词数</option>
          <option value="title">按书名</option>
        </select>
        <span class="spacer"></span>
        <span class="meta-text" id="row-count"></span>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>项目</th>
              <th class="hide-sm">版本</th>
              <th>阶段</th>
              <th class="num">原文词数</th>
              <th class="num hide-sm">已译词数</th>
              <th>首译进度</th>
              <th class="num hide-md">已译汉字</th>
              <th class="num">剩余词数</th>
              <th class="num hide-md" title="剩余任务 / 全书任务">编排任务</th>
              <th class="num">PDF</th>
              <th class="hide-lg">更新</th>
            </tr>
          </thead>
          <tbody id="project-rows"></tbody>
        </table>
      </div>`;

    $("#new-project").addEventListener("click", openImportModal);
    $("#search").value = state.search;
    $("#stage-filter").value = state.stage;
    $("#sort").value = state.sort;

    $("#search").addEventListener("input", (event) => {
      state.search = event.target.value;
      updateProjectRows();
    });
    $("#stage-filter").addEventListener("change", (event) => {
      state.stage = event.target.value;
      updateProjectRows();
    });
    $("#sort").addEventListener("change", (event) => {
      state.sort = event.target.value;
      updateProjectRows();
    });

    const tbody = $("#project-rows");
    tbody.addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-slug]");
      if (row) location.hash = `#/project/${encodeURIComponent(row.dataset.slug)}`;
    });
    tbody.addEventListener("keydown", (event) => {
      const row = event.target.closest("tr[data-slug]");
      if (row && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        location.hash = `#/project/${encodeURIComponent(row.dataset.slug)}`;
      }
    });

    updateProjectRows();
  }

  function filteredProjects() {
    let projects = [...(state.data?.projects || [])];
    const query = state.search.trim().toLowerCase();
    if (query) {
      projects = projects.filter((p) =>
        [p.title, p.slug, p.author].some((value) => String(value || "").toLowerCase().includes(query))
      );
    }
    if (state.stage !== "all") {
      projects = projects.filter((p) => p.stage === state.stage);
    }
    const value = (p) => (p.remaining_words === null || p.remaining_words === undefined ? -1 : p.remaining_words);
    if (state.sort === "progress") {
      projects.sort((a, b) => (b.progress ?? -1) - (a.progress ?? -1));
    } else if (state.sort === "words") {
      projects.sort((a, b) => (b.total_words ?? -1) - (a.total_words ?? -1));
    } else if (state.sort === "title") {
      projects.sort((a, b) => String(a.title).localeCompare(String(b.title), "zh-CN"));
    } else {
      projects.sort((a, b) => value(b) - value(a));
    }
    return projects;
  }

  function updateProjectRows() {
    const projects = filteredProjects();
    const tbody = $("#project-rows");
    if (!tbody) return;
    $("#row-count").textContent = `${projects.length} / ${state.data.projects.length}`;

    if (projects.length === 0) {
      tbody.innerHTML = `<tr><td colspan="11"><div class="empty-state">没有匹配的项目</div></td></tr>`;
      return;
    }

    tbody.innerHTML = projects.map((p) => `
      <tr data-slug="${escapeHTML(p.slug)}" tabindex="0">
        <td class="title-cell">
          <strong>${escapeHTML(p.title)}</strong>
          <small>${escapeHTML(p.slug)}${p.author ? ` · ${escapeHTML(p.author)}` : ""}</small>
        </td>
        <td class="hide-sm">${escapeHTML(p.version || "—")}</td>
        <td><span class="badge ${statusClass(p.stage)}">${escapeHTML(p.stage || "—")}</span></td>
        <td class="num">${fmtInt(p.total_words)}</td>
        <td class="num hide-sm">${fmtInt(p.translated_words)}</td>
        <td class="progress-cell">${progressLine(p.progress)}</td>
        <td class="num hide-md">${fmtInt(p.translated_cjk)}</td>
        <td class="num">${fmtInt(p.remaining_words)}</td>
        <td class="num hide-md" title="剩余任务 / 全书任务">${fmtInt(p.estimate?.remaining?.totals?.chunks ?? 0)} / ${fmtInt(p.estimate?.full?.totals?.chunks ?? 0)}</td>
        <td class="num">${fmtInt(p.pdf_pages)}</td>
        <td class="hide-lg">${escapeHTML(p.last_updated || "—")}</td>
      </tr>`).join("");
  }

  function renderDetail(slug, tab = "units") {
    const project = state.data?.projects?.find((p) => p.slug === slug);
    if (!project) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>未找到项目</h1>
          <p>没有名为 <code>${escapeHTML(slug)}</code> 的项目。</p>
          <div class="actions"><a class="btn" href="#/">返回总览</a></div>
        </section>`;
      return;
    }

    const prices = state.prices;
    const estRemaining = project.estimate?.remaining?.totals;
    const estFull = project.estimate?.full?.totals;
    const hasRemaining = (estRemaining?.words || 0) > 0;
    const est = hasRemaining ? estRemaining : estFull;
    const estAssumptions = hasRemaining
      ? project.estimate?.remaining?.assumptions
      : project.estimate?.full?.assumptions;
    const estScope = hasRemaining ? "剩余部分" : "全书";
    const estCompare = est?.wall_hours_by_concurrency || {};
    const review = project.review;
    const reviewTotals = review?.totals;
    const compareText = Object.entries(estCompare)
      .map(([c, hours]) => `${c} 并发 ${fmtHours(hours)}`)
      .join(" · ");
    const counts = Object.entries(project.unit_counts || {})
      .sort((a, b) => b[1] - a[1])
      .map(([status, count]) => `<span class="badge ${statusClass(status)}">${escapeHTML(status)} ${count}</span>`)
      .join("");

    $("#app").innerHTML = `
      <div class="detail-head">
        <div>
          <a class="back" href="#/">← 返回总览</a>
          <h1>${escapeHTML(project.title)}</h1>
          <div class="sub">
            ${project.author ? `${escapeHTML(project.author)} · ` : ""}
            版本 ${escapeHTML(project.version || "—")} ·
            <span class="badge ${statusClass(project.stage)}">${escapeHTML(project.stage || "—")}</span>
          </div>
        </div>
        <div class="meta-text">
          ${project.pdf_pages !== null ? `${project.pdf_pages} 页` : "页数 —"}
          ${project.last_updated ? ` · 更新 ${escapeHTML(project.last_updated)}` : ""}
        </div>
      </div>

      <section class="metrics" aria-label="项目指标">
        <div class="summary-item"><div class="summary-label">原文词数</div><div class="summary-value">${fmtInt(project.total_words)}</div></div>
        <div class="summary-item"><div class="summary-label">已译词数</div><div class="summary-value">${fmtInt(project.translated_words)}</div></div>
        <div class="summary-item"><div class="summary-label">首译进度</div><div class="summary-value">${fmtPct(project.progress)}</div></div>
        <div class="summary-item"><div class="summary-label">已译汉字</div><div class="summary-value">${fmtInt(project.translated_cjk)}</div></div>
        <div class="summary-item"><div class="summary-label">剩余词数</div><div class="summary-value">${fmtInt(project.remaining_words)}</div></div>
        <div class="summary-item"><div class="summary-label">预计剩余汉字</div><div class="summary-value" id="remaining-cjk">—</div></div>
      </section>

      <nav class="tabs" id="detail-tabs" aria-label="项目视图">
        <button class="tab" type="button" data-tab="units">单元与进度</button>
        <button class="tab" type="button" data-tab="review">审校${reviewTotals?.rows ? `<span class="tab-badge${reviewTotals.blocking ? " alert" : ""}">${fmtInt(reviewTotals.rows)}</span>` : ""}</button>
        <button class="tab" type="button" data-tab="cost">成本与工时</button>
        <button class="tab" type="button" data-tab="data">数据</button>
        <button class="tab" type="button" data-tab="report">整体报告</button>
      </nav>

      <div class="tab-panel" data-panel="units">
        <section class="panel">
          <div class="panel-head"><h2>状态分布</h2><span class="hint">${project.units?.length || 0} 个单元</span></div>
          <div class="status-line">${counts || '<span class="badge empty">暂无数据</span>'}</div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <h2>逐单元明细</h2>
            <span class="hint">${project.basis === "fulltext" ? "单文件项目，按进度表估算" : "按原文词数加权"}</span>
          </div>
          <div class="units-toolbar">
            <select id="unit-status" aria-label="按状态筛选"><option value="all">全部状态</option></select>
            <select id="unit-sort" aria-label="单元排序">
              <option value="id">按单元</option>
              <option value="words">按原文词数</option>
            </select>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>单元</th><th class="num">原文词数</th><th>状态</th><th class="num">已译汉字</th><th class="num">任务</th><th class="num">预计工时</th><th>进度</th><th>对照</th></tr></thead>
              <tbody id="unit-rows"></tbody>
            </table>
          </div>
        </section>
      </div>

      <div class="tab-panel" data-panel="review" hidden>
        ${reviewTotals?.units ? `
        <section class="panel">
          <div class="panel-head">
            <h2>审校问题</h2>
            <span class="hint">${fmtInt(reviewTotals.units)} 个单元 · ${fmtInt(reviewTotals.rows)} 条未结</span>
          </div>
          <div class="estimate-grid">
            <div class="summary-item"><div class="summary-label">审校单元</div><div class="summary-value">${fmtInt(reviewTotals.units)}</div></div>
            <div class="summary-item"><div class="summary-label">阻断</div><div class="summary-value">${fmtInt(reviewTotals.blocking)}</div></div>
            <div class="summary-item"><div class="summary-label">重要</div><div class="summary-value">${fmtInt(reviewTotals.major)}</div></div>
            <div class="summary-item"><div class="summary-label">次要</div><div class="summary-value">${fmtInt(reviewTotals.minor)}</div></div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>单元</th><th class="num">阻断</th><th class="num">重要</th><th class="num">次要</th><th class="num">合计</th></tr></thead>
              <tbody>${review.units.map((u) => `<tr>
                <td><strong>${escapeHTML(u.unit)}</strong></td>
                <td class="num">${fmtInt(u.blocking)}</td>
                <td class="num">${fmtInt(u.major)}</td>
                <td class="num">${fmtInt(u.minor)}</td>
                <td class="num">${fmtInt(u.rows)}</td>
              </tr>`).join("")}</tbody>
            </table>
          </div>
          <div class="note">来源：notes/reviews/*.md。用 scripts/review.py 汇总或推进状态。</div>
        </section>` : `<div class="detail-empty">还没有审校报告。运行 scripts/review.py 汇总后显示在这里。</div>`}
      </div>

      <div class="tab-panel" data-panel="cost" hidden>
        ${est ? `
        <section class="panel">
          <div class="panel-head">
            <h2>翻译编排预估</h2>
            <span class="hint">${estScope} · ${fmtInt(estAssumptions?.words_per_agent)} 词/任务 · ${fmtInt(estAssumptions?.concurrency)} 并发</span>
          </div>
          <div class="estimate-grid">
            <div class="summary-item"><div class="summary-label">任务数</div><div class="summary-value">${fmtInt(est.chunks)}</div></div>
            <div class="summary-item"><div class="summary-label">agent 数</div><div class="summary-value">${fmtInt(est.agents)}</div></div>
            <div class="summary-item"><div class="summary-label">并发轮次</div><div class="summary-value">${fmtInt(est.waves)}</div></div>
            <div class="summary-item"><div class="summary-label">预计译文</div><div class="summary-value">${fmtInt(est.est_cjk)}</div></div>
            <div class="summary-item"><div class="summary-label">总 agent 工时</div><div class="summary-value">${fmtHours(est.agent_hours)}</div></div>
            <div class="summary-item"><div class="summary-label">预计墙钟（10 并发）</div><div class="summary-value">${fmtHours(est.wall_hours)}</div></div>
          </div>
          ${compareText ? `<div class="note">并发对照：${compareText}</div>` : ""}
          <div class="note">按段落边界切分；agent 工时是总劳动量，墙钟是日历时间。估算只含首译生成与单任务开销，不含审校、事实核查和人工阅读。</div>
        </section>` : `<div class="detail-empty">暂无工时估算数据。</div>`}

        <section class="panel">
          <div class="panel-head">
            <h2>剩余首译成本</h2>
            <span class="hint">单价：美元 / 百万 token</span>
          </div>
          <div class="model-picker">
            <label for="model-search">模型价格预设</label>
            <input id="model-search" type="search" autocomplete="off"
                   placeholder="搜索模型或提供商，例如 deepseek"
                   ${state.pricing ? "" : "disabled"}>
            <div id="model-menu" class="model-menu hidden"></div>
            <div id="model-hint" class="note"></div>
          </div>
          <div class="cost-grid">
            <div class="field"><label for="price-in">输入单价</label><input id="price-in" type="number" min="0" step="0.01" inputmode="decimal" placeholder="如 0.27" value="${prices.priceIn}"></div>
            <div class="field"><label for="price-out">输出单价</label><input id="price-out" type="number" min="0" step="0.01" inputmode="decimal" placeholder="如 1.10" value="${prices.priceOut}"></div>
            <div class="field"><label for="tokens-word">每词输入 token</label><input id="tokens-word" type="number" min="0" step="0.1" value="${prices.tokensPerWord}"></div>
            <div class="field"><label for="tokens-char">每字输出 token</label><input id="tokens-char" type="number" min="0" step="0.1" value="${prices.tokensPerChar}"></div>
          </div>
          <div class="cost-result" id="cost-result"></div>
          <div class="note">仅首译；不含审校、润色、重试与提示词开销。比例按已译部分的历史数据估算。</div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <h2>复核成本</h2>
            <span class="hint">按已译部分双语复核估算</span>
          </div>
          <div class="cost-grid">
            <div class="field"><label for="review-price-in">复核输入单价</label><input id="review-price-in" type="number" min="0" step="0.01" inputmode="decimal" placeholder="如 0.27" value="${state.review.priceIn}"></div>
            <div class="field"><label for="review-price-out">复核输出单价</label><input id="review-price-out" type="number" min="0" step="0.01" inputmode="decimal" placeholder="如 1.10" value="${state.review.priceOut}"></div>
            <div class="field"><label for="review-ratio">输出比例</label><input id="review-ratio" type="number" min="0" max="1" step="0.05" value="${state.review.outputRatio}"></div>
            <div class="field"><label for="review-input-char">每汉字输入 token</label><input id="review-input-char" type="number" min="0" step="0.1" value="${state.review.inputPerChar}"></div>
          </div>
          <div class="cost-result" id="review-result"></div>
          <div class="note">仅已译部分；输出按译文的给定比例估算，不含多轮返工、事实核查与人工时间。</div>
        </section>
      </div>

      <div class="tab-panel" data-panel="data" hidden>
        ${project.warnings?.length ? `
        <section class="panel">
          <div class="panel-head"><h2>数据提示</h2></div>
          <ul class="warnings">${project.warnings.map((w) => `<li>${escapeHTML(w)}</li>`).join("")}</ul>
        </section>` : `<div class="detail-empty">没有数据提示。</div>`}

        <section class="panel">
          <div class="panel-head"><h2>数据口径</h2></div>
          <div class="data-list">
            <div><span>统计基准</span><strong>${escapeHTML(project.basis || "—")}</strong></div>
            <div><span>最近更新</span><strong>${escapeHTML(project.last_updated || "—")}</strong></div>
            <div><span>PDF</span><strong>${project.pdf_pages ? `${project.pdf_pages} 页` : "—"}</strong></div>
            <div><span>剩余词数</span><strong>${fmtInt(project.remaining_words)}</strong></div>
          </div>
        </section>
      </div>

      <div class="tab-panel" data-panel="report" hidden>
        <div id="report-content" class="detail-empty">正在载入报告…</div>
      </div>`;

    const statusSelect = $("#unit-status");
    const statuses = [...new Set((project.units || []).map((u) => u.status).filter(Boolean))].sort();
    statusSelect.innerHTML += statuses.map((s) => `<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join("");

    statusSelect.addEventListener("change", () => updateUnitRows(project));
    $("#unit-sort").addEventListener("change", () => updateUnitRows(project));

    ["#price-in", "#price-out", "#tokens-word", "#tokens-char"].forEach((selector) => {
      $(selector).addEventListener("input", () => {
        state.prices = {
          priceIn: $("#price-in").value,
          priceOut: $("#price-out").value,
          tokensPerWord: $("#tokens-word").value,
          tokensPerChar: $("#tokens-char").value,
        };
        savePriceState();
        updateCost(project);
        updateReviewCost(project);
      });
    });

    ["#review-price-in", "#review-price-out", "#review-ratio", "#review-input-char"].forEach((selector) => {
      $(selector).addEventListener("input", () => {
        state.review = {
          priceIn: $("#review-price-in").value,
          priceOut: $("#review-price-out").value,
          outputRatio: $("#review-ratio").value,
          inputPerChar: $("#review-input-char").value,
        };
        saveReviewState();
        updateReviewCost(project);
      });
    });

    updateUnitRows(project);
    bindDetailTabs(project, tab);
    bindModelPicker(project);
    updateCost(project);
    updateReviewCost(project);
  }

  function bindDetailTabs(project, initialTab) {
    const tabs = $$("#detail-tabs .tab");
    const panels = $$(".tab-panel");
    if (!tabs.length) return;
    const allowed = new Set(tabs.map((tab) => tab.dataset.tab));
    const activate = (name, updateHash) => {
      const target = allowed.has(name) ? name : "units";
      tabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === target));
      panels.forEach((panel) => { panel.hidden = panel.dataset.panel !== target; });
      if (target === "report") loadReport(project);
      if (updateHash) {
        history.replaceState(null, "", `#/project/${encodeURIComponent(project.slug)}/${target}`);
      }
    };
    tabs.forEach((tab) => tab.addEventListener("click", () => activate(tab.dataset.tab, true)));
    activate(initialTab, false);
  }

  async function loadReport(project) {
    const box = $("#report-content");
    if (!box || box.dataset.loaded === "1") return;
    try {
      const data = await fetchJSON(`/api/report?project=${encodeURIComponent(project.slug)}`);
      box.dataset.loaded = "1";
      box.className = "report";
      box.innerHTML = renderReport(data);
      bindBookExport(data.project || project.slug);
    } catch (error) {
      box.textContent = `报告读取失败：${error.message}`;
    }
  }

  function renderReport(data) {
    const scale = data.scale || {};
    const timeline = data.timeline || {};
    const sampling = data.sampling;
    const review = data.review || {};
    const counts = data.progress?.counts || {};
    const tokens = data.tokens || {};
    const priceIn = numOrNull(state.prices.priceIn);
    const priceOut = numOrNull(state.prices.priceOut);
    const cost = priceIn !== null && priceOut !== null
      ? (tokens.input / 1_000_000) * priceIn + (tokens.output / 1_000_000) * priceOut
      : null;
    const density = scale.cjk ? (scale.notes / scale.cjk * 1000) : null;
    const statusLine = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .map(([status, count]) => `<span class="badge ${statusClass(status)}">${escapeHTML(status)} ${count}</span>`)
      .join("");
    return `
      <div class="report-grid">
        <div class="report-card"><span>项目墙钟</span><strong>${timeline.span_hours === null || timeline.span_hours === undefined ? "—" : `${timeline.span_hours} 小时`}</strong><small>最长连续段 ${timeline.session_hours === null || timeline.session_hours === undefined ? "—" : `${timeline.session_hours} 小时`}；不累加并行 agent</small></div>
        <div class="report-card"><span>翻译句数</span><strong>${fmtInt(scale.sentences)}</strong><small>${fmtInt(scale.paragraphs)} 段 / ${fmtInt(scale.cjk)} 字</small></div>
        <div class="report-card"><span>审阅时间</span><strong>${timeline.review_session_hours === null || timeline.review_session_hours === undefined ? "—" : `${timeline.review_session_hours} 小时`}</strong><small>最长连续段；总跨度 ${timeline.review_span_hours === null || timeline.review_span_hours === undefined ? "—" : `${timeline.review_span_hours} 小时`} · ${fmtInt(timeline.review_commits)} 次提交</small></div>
        <div class="report-card"><span>抽样占比</span><strong>${sampling ? fmtPct(sampling.ratio) : "—"}</strong><small>${sampling ? `${fmtInt(sampling.sampled)} / ${fmtInt(sampling.total)} 段` : "暂无抽样记录"}</small></div>
        <div class="report-card"><span>预估成本</span><strong>${cost === null ? "—" : fmtMoney(cost)}</strong><small>${cost === null ? "在成本页填入单价后显示" : `输入 ${fmtInt(tokens.input)} / 输出 ${fmtInt(tokens.output)} token`}</small></div>
        <div class="report-card"><span>译注</span><strong>${fmtInt(scale.notes)}</strong><small>${density === null ? "—" : `约 ${density.toFixed(2)} 条/千字`}</small></div>
      </div>

      <div class="report-columns">
        <section class="panel">
          <div class="panel-head"><h2>规模</h2><span class="hint">${fmtInt(scale.units)} 个单元</span></div>
          <div class="data-list">
            <div><span>原文词数</span><strong>${fmtInt(scale.words)}</strong></div>
            <div><span>译文汉字</span><strong>${fmtInt(scale.cjk)}</strong></div>
            <div><span>段落</span><strong>${fmtInt(scale.paragraphs)}</strong></div>
            <div><span>句子</span><strong>${fmtInt(scale.sentences)}</strong></div>
            <div><span>译注</span><strong>${fmtInt(scale.notes)}</strong></div>
            <div><span>PDF</span><strong>${data.pdf_pages ? `${data.pdf_pages} 页` : "—"}</strong></div>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><h2>进度与质量</h2></div>
          <div class="status-line">${statusLine || '<span class="badge empty">暂无数据</span>'}</div>
          <div class="data-list">
            <div><span>审校报告</span><strong>${fmtInt(review.units)} 个单元 / ${fmtInt(review.rows)} 条未结</strong></div>
            <div><span>阻断</span><strong>${fmtInt(review.blocking)}</strong></div>
            <div><span>重要</span><strong>${fmtInt(review.major)}</strong></div>
            <div><span>次要</span><strong>${fmtInt(review.minor)}</strong></div>
            <div><span>抽样日期</span><strong>${escapeHTML(sampling?.date || "—")}</strong></div>
            <div><span>成本口径</span><strong>按当前单价估算</strong></div>
          </div>
        </section>
      </div>

      <div class="note">项目墙钟与审阅时间按 Git 提交记录估算：主数值是最长连续段（间隔超过 30 分钟即分段），不累加并行 agent 的工时；总跨度只作参考。成本按当前看板单价与 token 估算，不含重试、人工时间与事实核查。抽样占比按最近一次 <code>notes/audit/sample-*.json</code> 计算。</div>

      <section class="panel">
        <div class="panel-head"><h2>导出成书</h2><span class="hint">Pandoc · 成品/&lt;slug&gt;/</span></div>
        <div class="export-actions">
          <button class="btn" type="button" data-book-export="md">Markdown</button>
          <button class="btn" type="button" data-book-export="html">HTML</button>
          <button class="btn" type="button" data-book-export="epub">EPUB</button>
          <button class="btn" type="button" data-book-export="docx">DOCX</button>
          <button class="btn" type="button" data-book-export="all">全部</button>
        </div>
        <div id="book-export-result" class="note" role="status"></div>
        <div class="note">PDF 仍用 build.ps1；这里只导出 Pandoc 可处理的格式。导出文件在项目上级的 <code>成品/&lt;slug&gt;/</code>。</div>
      </section>`;
  }

  function updateUnitRows(project) {
    const tbody = $("#unit-rows");
    if (!tbody) return;
    const status = $("#unit-status")?.value || "all";
    const sort = $("#unit-sort")?.value || "id";
    let units = [...(project.units || [])];
    if (status !== "all") units = units.filter((u) => u.status === status);
    if (sort === "words") {
      units.sort((a, b) => (b.words ?? -1) - (a.words ?? -1));
    } else {
      units.sort((a, b) => String(a.id).localeCompare(String(b.id), "zh-CN"));
    }

    if (units.length === 0) {
      tbody.innerHTML = `<tr><td colspan="8"><div class="empty-state">暂无逐单元数据</div></td></tr>`;
      return;
    }

    tbody.innerHTML = units.map((u) => `
      <tr>
        <td>
          <strong>${escapeHTML(u.id)}</strong>
          ${u.title && u.title !== u.id ? `<small class="unit-title" title="${escapeHTML(u.title)}">${escapeHTML(u.title)}</small>` : ""}
        </td>
        <td class="num">${fmtInt(u.words)}</td>
        <td><span class="badge ${statusClass(u.status)}">${escapeHTML(u.status || "—")}</span></td>
        <td class="num">${fmtInt(u.zh_chars)}</td>
        <td class="num">${u.estimate_chunks === null || u.estimate_chunks === undefined ? "—" : fmtInt(u.estimate_chunks)}</td>
        <td class="num">${u.estimate_minutes === null || u.estimate_minutes === undefined ? "—" : `${Math.round(u.estimate_minutes)} 分`}</td>
        <td class="progress-cell">${progressLine(u.progress)}</td>
        <td>${u.translated ? `<a class="btn btn-small" href="#/compare/${encodeURIComponent(project.slug)}/${encodeURIComponent(u.id)}">对照</a>` : "—"}</td>
      </tr>`).join("");
  }

  function formatPrice(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return n.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }

  function updateModelHint() {
    const hint = $("#model-hint");
    if (!hint) return;
    if (!state.pricing) {
      hint.textContent = state.pricingError
        ? `${state.pricingError}；运行 python scripts/fetch_pricing.py 后可选择模型。`
        : "正在载入模型价格…";
      return;
    }
    if (state.selectedModel) {
      const m = state.selectedModel;
      hint.innerHTML = `已选 <strong>${escapeHTML(m.provider)} · ${escapeHTML(m.name)}</strong>：$${formatPrice(m.input)} / $${formatPrice(m.output)} 每百万 token。`;
      return;
    }
    hint.textContent = `已载入 ${state.pricing.count.toLocaleString("zh-CN")} 个模型`
      + (state.pricing.fetched_at ? `，价格 ${formatTime(state.pricing.fetched_at)}` : "")
      + "；输入名称或提供商筛选。";
  }

  function bindModelPicker(project) {
    const input = $("#model-search");
    const menu = $("#model-menu");
    if (!input || !menu) return;

    if (state.selectedModel) {
      input.value = `${state.selectedModel.provider} · ${state.selectedModel.name}`;
    }
    updateModelHint();
    if (!state.pricing) return;

    const models = state.pricing.models;
    let matches = [];
    let active = -1;

    const render = () => {
      const query = input.value.trim().toLowerCase();
      if (!query) {
        menu.classList.add("hidden");
        matches = [];
        return;
      }
      const terms = query.split(/\s+/);
      matches = models.filter((m) => {
        const haystack = `${m.provider} ${m.name} ${m.id}`.toLowerCase();
        return terms.every((term) => haystack.includes(term));
      });
      const score = (m) => {
        const name = m.name.toLowerCase();
        const provider = m.provider.toLowerCase();
        if (provider === query) return 0;
        if (name.startsWith(query)) return 1;
        if (name.includes(query)) return 2;
        if (provider.startsWith(query)) return 3;
        return 4;
      };
      matches.sort((a, b) =>
        score(a) - score(b)
        || a.provider.localeCompare(b.provider)
        || a.name.localeCompare(b.name)
      );
      matches = matches.slice(0, 40);
      active = -1;
      if (matches.length === 0) {
        menu.innerHTML = `<div class="model-option muted">没有匹配的模型</div>`;
      } else {
        menu.innerHTML = matches.map((m, index) => `
          <div class="model-option" data-index="${index}" role="option">
            <div>
              <strong>${escapeHTML(m.name)}</strong>
              <small>${escapeHTML(m.provider)}</small>
            </div>
            <span class="price">$${formatPrice(m.input)} / $${formatPrice(m.output)}</span>
          </div>`).join("");
      }
      menu.classList.remove("hidden");
    };

    const choose = (model) => {
      state.selectedModel = model;
      state.prices = { ...state.prices, priceIn: model.input, priceOut: model.output };
      state.review = { ...state.review, priceIn: model.input, priceOut: model.output };
      savePriceState();
      saveReviewState();
      $("#price-in").value = model.input;
      $("#price-out").value = model.output;
      $("#review-price-in").value = model.input;
      $("#review-price-out").value = model.output;
      input.value = `${model.provider} · ${model.name}`;
      menu.classList.add("hidden");
      updateModelHint();
      updateCost(project);
      updateReviewCost(project);
    };

    input.addEventListener("input", render);
    input.addEventListener("focus", () => {
      if (input.value.trim()) render();
    });
    input.addEventListener("keydown", (event) => {
      if (menu.classList.contains("hidden") || matches.length === 0) return;
      if (event.key === "ArrowDown") {
        event.preventDefault();
        active = Math.min(active + 1, matches.length - 1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        active = Math.max(active - 1, 0);
      } else if (event.key === "Enter" && active >= 0) {
        event.preventDefault();
        choose(matches[active]);
        return;
      } else if (event.key === "Escape") {
        menu.classList.add("hidden");
        return;
      }
      [...menu.querySelectorAll(".model-option[data-index]")].forEach((el, index) => {
        el.classList.toggle("active", index === active);
      });
    });
    menu.addEventListener("click", (event) => {
      const option = event.target.closest(".model-option[data-index]");
      if (option) choose(matches[Number(option.dataset.index)]);
    });
  }

  function updateCost(project) {
    const priceIn = numOrNull($("#price-in")?.value);
    const priceOut = numOrNull($("#price-out")?.value);
    const tokensWord = numOrNull($("#tokens-word")?.value) ?? 1.4;
    const tokensChar = numOrNull($("#tokens-char")?.value) ?? 1.5;
    const ratio = project.cjk_per_word ?? 1.5;
    const remainingWords = project.remaining_words;
    const remainingCjk = remainingWords === null || remainingWords === undefined ? null : remainingWords * ratio;
    const inputTokens = remainingWords === null || remainingWords === undefined ? null : remainingWords * tokensWord;
    const outputTokens = remainingCjk === null ? null : remainingCjk * tokensChar;
    const cost = inputTokens !== null && priceIn !== null && priceOut !== null
      ? (inputTokens / 1_000_000) * priceIn + (outputTokens / 1_000_000) * priceOut
      : null;

    const remainingCjkEl = $("#remaining-cjk");
    if (remainingCjkEl) remainingCjkEl.textContent = fmtInt(remainingCjk);

    const el = $("#cost-result");
    if (!el) return;
    if (remainingWords === null || remainingWords === undefined) {
      el.innerHTML = `<span class="meta-text">没有可估算的剩余词数。</span>`;
      return;
    }
    el.innerHTML = `
      <span>剩余译文 <strong>${fmtInt(remainingCjk)}</strong> 字</span>
      <span>输入 <strong>${fmtInt(inputTokens)}</strong> token</span>
      <span>输出 <strong>${fmtInt(outputTokens)}</strong> token</span>
      <span>预计 <strong>${fmtMoney(cost)}</strong></span>`;
  }

  function updateReviewCost(project) {
    const priceIn = numOrNull($("#review-price-in")?.value);
    const priceOut = numOrNull($("#review-price-out")?.value);
    const outputRatio = numOrNull($("#review-ratio")?.value) ?? 0.3;
    const inputPerChar = numOrNull($("#review-input-char")?.value) ?? 1.0;
    const words = project.translated_words;
    const cjk = project.translated_cjk || 0;
    const el = $("#review-result");
    if (!el) return;

    if (!words || !cjk) {
      el.innerHTML = `<span class="meta-text">暂无已译内容，无法估算复核成本。</span>`;
      return;
    }

    const inputTokens = words * (state.prices.tokensPerWord || 1.4) + cjk * inputPerChar;
    const outputTokens = cjk * outputRatio;
    const cost = priceIn !== null && priceOut !== null
      ? (inputTokens / 1_000_000) * priceIn + (outputTokens / 1_000_000) * priceOut
      : null;

    el.innerHTML = `
      <span>已译 <strong>${fmtInt(words)}</strong> 词 / <strong>${fmtInt(cjk)}</strong> 字</span>
      <span>输入 <strong>${fmtInt(inputTokens)}</strong> token</span>
      <span>输出 <strong>${fmtInt(outputTokens)}</strong> token（${(outputRatio * 100).toFixed(0)}%）</span>
      <span>预计 <strong>${fmtMoney(cost)}</strong></span>`;
  }

  function formatSource(value) {
    let html = escapeHTML(value);
    html = html.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    return html;
  }

  function compareUrl(slug, unit) {
    return `/api/alignment?project=${encodeURIComponent(slug)}&unit=${encodeURIComponent(unit)}`;
  }

  function targetSentenceHtml(paragraph) {
    return (paragraph.target_sentences_display || []).map((sentence, index) => `
      <span class="cmp-sent tgt" data-side="tgt" data-pid="${paragraph.id}" data-idx="${index}">${escapeHTML(sentence)}</span>`).join("");
  }

  function sourceSentenceHtml(paragraph) {
    return (paragraph.source_sentences_display || []).map((sentence, index) => `
      <span class="cmp-sent src" data-side="src" data-pid="${paragraph.id}" data-idx="${index}">${formatSource(sentence)}</span>`).join(" ");
  }

  function compareRow(paragraph, index) {
    const mismatch = (paragraph.source_sentences || []).length !== (paragraph.target_sentences || []).length;
    return `
      <section class="cmp-row" data-pid="${paragraph.id}">
        <div class="cmp-num">${index + 1}</div>
        <div class="cmp-cell cmp-src">${sourceSentenceHtml(paragraph)}</div>
        <div class="cmp-cell cmp-tgt">
          <div class="cmp-actions"><button class="btn btn-small" type="button" data-edit="${paragraph.id}">编辑</button></div>
          <div class="cmp-text" data-text="${paragraph.id}">${targetSentenceHtml(paragraph)}</div>
          ${mismatch ? `<div class="cmp-flag" title="中英句数不一致，句级对应按比例生成">比例对齐</div>` : ""}
        </div>
      </section>`;
  }

  function setCompareStatus(message, tone = "") {
    const el = $("#cmp-status");
    if (!el) return;
    el.textContent = message;
    el.className = `note cmp-status ${tone}`.trim();
  }

  async function renderCompare(slug, unit) {
    const project = state.data?.projects?.find((p) => p.slug === slug);
    if (!project) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>未找到项目</h1>
          <p>没有名为 <code>${escapeHTML(slug)}</code> 的项目。</p>
          <div class="actions"><a class="btn" href="#/">返回总览</a></div>
        </section>`;
      return;
    }
    $("#app").innerHTML = `<section class="welcome"><h1>正在载入对照…</h1><p>${escapeHTML(unit)}</p></section>`;
    try {
      const data = await fetchJSON(compareUrl(slug, unit));
      state.compare = { project, slug, unit, data, exportPath: `exports/${unit}.tex` };
      renderComparePage();
    } catch (error) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>对照数据读取失败</h1>
          <p>${escapeHTML(error.message)}</p>
          <p>请确认 <code>source/${escapeHTML(unit)}.md</code> 与 <code>chapters/${escapeHTML(unit)}.tex</code> 都存在，且段落数一致。</p>
          <div class="actions"><a class="btn" href="#/project/${encodeURIComponent(slug)}">返回项目</a></div>
        </section>`;
    }
  }

  function renderComparePage() {
    const { project, slug, unit, data } = state.compare;
    const stats = data.stats || {};
    const units = (project.units || []).filter((u) => u.translated);
    const index = units.findIndex((u) => u.id === unit);
    const prev = index > 0 ? units[index - 1] : null;
    const next = index >= 0 && index < units.length - 1 ? units[index + 1] : null;
    $("#app").innerHTML = `
      <div class="detail-head">
        <div>
          <a class="back" href="#/project/${encodeURIComponent(slug)}">← 返回项目</a>
          <h1>${escapeHTML(unit)} · 对照阅读</h1>
          <div class="sub">
            ${escapeHTML(project.title)} ·
            ${fmtInt(stats.paragraphs)} 段 ·
            句数不一致 ${fmtInt(stats.sentence_mismatch_paragraphs)} 段
          </div>
        </div>
        <div class="cmp-head-actions">
          <div class="cmp-nav">
            ${prev ? `<a class="btn btn-small" href="#/compare/${encodeURIComponent(slug)}/${encodeURIComponent(prev.id)}">← ${escapeHTML(prev.id)}</a>` : ""}
            ${next ? `<a class="btn btn-small" href="#/compare/${encodeURIComponent(slug)}/${encodeURIComponent(next.id)}">${escapeHTML(next.id)} →</a>` : ""}
          </div>
          <div class="cmp-font" role="group" aria-label="字号">
            <button type="button" data-font="s">小</button>
            <button type="button" data-font="m" class="active">中</button>
            <button type="button" data-font="l">大</button>
          </div>
          <div class="meta-text">点中文句高亮对应英文；编辑只改当前段</div>
        </div>
      </div>

      <details class="cmp-export">
        <summary><span>导出</span><span class="hint">tex / md / txt · 写入项目目录</span></summary>
        <div class="cmp-export-row">
          <label>格式
            <select id="export-format">
              <option value="tex">TeX</option>
              <option value="md">Markdown</option>
              <option value="txt">纯文本</option>
            </select>
          </label>
          <label class="cmp-export-path">路径
            <input id="export-path" type="text" value="${escapeHTML(state.compare.exportPath)}" spellcheck="false">
          </label>
          <button class="btn primary" type="button" id="export-run">导出</button>
          <span class="note" id="export-result"></span>
        </div>
      </details>

      <div id="cmp-status" class="note cmp-status" role="status"></div>

      <div class="compare-head" aria-hidden="true">
        <span>#</span><span>原文</span><span>译文</span>
      </div>
      <section id="compare-body" class="compare-body">
        ${(data.paragraphs || []).map(compareRow).join("")}
      </section>`;

    $("#export-format").addEventListener("change", (event) => {
      const format = event.target.value;
      state.compare.exportPath = `exports/${unit}.${format}`;
      $("#export-path").value = state.compare.exportPath;
    });
    $("#export-path").addEventListener("input", (event) => {
      state.compare.exportPath = event.target.value;
    });
    $("#export-run").addEventListener("click", exportComparison);
    $$(".cmp-font button").forEach((button) => {
      button.addEventListener("click", () => {
        $$(".cmp-font button").forEach((item) => item.classList.toggle("active", item === button));
        const body = $("#compare-body");
        body.classList.remove("font-s", "font-m", "font-l");
        body.classList.add(`font-${button.dataset.font}`);
      });
    });
    $("#compare-body").addEventListener("click", onCompareClick);
    $("#compare-body").addEventListener("keydown", onCompareKeydown);
  }

  function onCompareClick(event) {
    const editButton = event.target.closest("[data-edit]");
    if (editButton) {
      startCompareEdit(editButton.dataset.edit);
      return;
    }
    const saveButton = event.target.closest("[data-save]");
    if (saveButton) {
      saveCompareParagraph(saveButton.dataset.save);
      return;
    }
    const cancelButton = event.target.closest("[data-cancel]");
    if (cancelButton) {
      cancelCompareEdit(cancelButton.dataset.cancel);
      return;
    }
    const sentence = event.target.closest(".cmp-sent");
    if (sentence) highlightCompareSentence(sentence);
  }

  function onCompareKeydown(event) {
    const textarea = event.target.closest("textarea[data-editor]");
    if (!textarea) return;
    if (event.key === "Escape") {
      event.preventDefault();
      cancelCompareEdit(textarea.dataset.editor);
    } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      saveCompareParagraph(textarea.dataset.editor);
    }
  }

  function highlightCompareSentence(element) {
    const { pid, side, idx } = element.dataset;
    const paragraph = state.compare.data.paragraphs.find((p) => p.id === pid);
    const row = element.closest(".cmp-row");
    if (!paragraph || !row) return;
    row.querySelectorAll(".cmp-sent.hl, .cmp-sent.active").forEach((el) => {
      el.classList.remove("hl", "active");
    });
    element.classList.add("active");

    const sourceIndexes = new Set();
    const targetIndexes = new Set();
    const map = paragraph.sentence_map || [];
    if (side === "tgt") {
      map.filter(([t]) => t === Number(idx)).forEach(([, s]) => sourceIndexes.add(s));
      if (sourceIndexes.size === 0) {
        (paragraph.source_sentences || []).forEach((_, i) => sourceIndexes.add(i));
      }
    } else {
      map.filter(([, s]) => s === Number(idx)).forEach(([t]) => targetIndexes.add(t));
      if (targetIndexes.size === 0) {
        (paragraph.target_sentences || []).forEach((_, i) => targetIndexes.add(i));
      }
    }

    row.querySelectorAll(".cmp-sent.src").forEach((el) => {
      if (sourceIndexes.has(Number(el.dataset.idx))) el.classList.add("hl");
    });
    row.querySelectorAll(".cmp-sent.tgt").forEach((el) => {
      if (targetIndexes.has(Number(el.dataset.idx))) el.classList.add("hl");
    });

    const mismatch = (paragraph.source_sentences || []).length !== (paragraph.target_sentences || []).length;
    setCompareStatus(
      mismatch
        ? `第 ${Number(pid.slice(1))} 段中英句数不一致，按比例高亮，仅供参考。`
        : `第 ${Number(pid.slice(1))} 段：已高亮对应句。`
    );
  }

  function startCompareEdit(pid) {
    const paragraph = state.compare.data.paragraphs.find((p) => p.id === pid);
    const cell = document.querySelector(`[data-text="${pid}"]`);
    if (!paragraph || !cell) return;
    cell.innerHTML = `
      <textarea class="cmp-editor" data-editor="${pid}" spellcheck="false">${escapeHTML(paragraph.target)}</textarea>
      <div class="cmp-edit-actions">
        <button class="btn btn-small primary" type="button" data-save="${pid}">保存</button>
        <button class="btn btn-small" type="button" data-cancel="${pid}">取消</button>
        <span class="note">Ctrl+Enter 保存</span>
      </div>`;
    cell.querySelector("textarea")?.focus();
  }

  function cancelCompareEdit(pid) {
    const paragraph = state.compare.data.paragraphs.find((p) => p.id === pid);
    const cell = document.querySelector(`[data-text="${pid}"]`);
    if (paragraph && cell) cell.innerHTML = targetSentenceHtml(paragraph);
  }

  async function saveCompareParagraph(pid) {
    const textarea = document.querySelector(`textarea[data-editor="${pid}"]`);
    if (!textarea) return;
    const { slug, unit } = state.compare;
    setCompareStatus(`正在保存 ${pid}…`, "busy");
    try {
      const response = await fetch("/api/paragraph", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: slug, unit, id: pid, target: textarea.value }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || `${response.status}`);
      const data = await fetchJSON(compareUrl(slug, unit));
      const scrollY = window.scrollY;
      state.compare.data = data;
      renderComparePage();
      window.scrollTo(0, scrollY);
      setCompareStatus(`已保存 ${pid}。`, "ok");
    } catch (error) {
      setCompareStatus(`保存失败：${error.message}`, "error");
    }
  }

  async function exportComparison() {
    const button = $("#export-run");
    const result = $("#export-result");
    const { slug, unit } = state.compare;
    const format = $("#export-format").value;
    const path = $("#export-path").value.trim();
    if (button) button.disabled = true;
    if (result) result.textContent = "导出中…";
    try {
      const response = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: slug, unit, format, path: path || null }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || `${response.status}`);
      if (result) result.innerHTML = `已写入 <code>${escapeHTML(body.path)}</code>（${fmtInt(body.bytes)} 字节）`;
    } catch (error) {
      if (result) result.textContent = `导出失败：${error.message}`;
    } finally {
      if (button) button.disabled = false;
    }
  }

  function bindBookExport(slug) {
    const result = $("#book-export-result");
    $$("[data-book-export]").forEach((button) => {
      button.addEventListener("click", async () => {
        const format = button.dataset.bookExport;
        $$("[data-book-export]").forEach((item) => { item.disabled = true; });
        if (result) result.textContent = `正在导出 ${format.toUpperCase()}…`;
        try {
          const response = await fetch("/api/export-book", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ project: slug, format }),
          });
          const body = await response.json();
          if (!body.results) throw new Error(body.error || `${response.status}`);
          const lines = body.results.map((row) =>
            row.ok
              ? `✓ ${row.format.toUpperCase()}：${row.output}`
              : `✗ ${row.format.toUpperCase()}：${row.error || "失败"}`
          );
          if (result) result.innerHTML = lines.map((line) => `<div>${escapeHTML(line)}</div>`).join("");
        } catch (error) {
          if (result) result.textContent = `导出失败：${error.message}`;
        } finally {
          $$("[data-book-export]").forEach((item) => { item.disabled = false; });
        }
      });
    });
  }

  function closeImportModal() {
    $("#import-modal")?.remove();
  }

  function openImportModal() {
    if ($("#import-modal")) return;
    const modal = document.createElement("div");
    modal.id = "import-modal";
    modal.className = "modal-backdrop";
    modal.innerHTML = `
      <form class="modal-card" id="import-form">
        <div class="modal-head">
          <h2>新建翻译项目</h2>
          <button class="icon-btn" type="button" data-close aria-label="关闭">×</button>
        </div>
        <label>项目名<input name="name" required pattern="[a-z0-9][a-z0-9-]{1,40}" placeholder="my-book"></label>
        <label>书名<input name="title" required placeholder="中文书名"></label>
        <label>作者<input name="author" placeholder="作者"></label>
        <label>原文文件<input name="source" placeholder="D:\\books\\book.epub（可留空）"></label>
        <label>原文语言<input name="source_lang" value="en"></label>
        <p class="note">支持 EPUB / PDF / TXT / MD / HTML / DOCX；留空则先建空项目。创建后会自动抽取并生成章节骨架。</p>
        <div class="modal-actions">
          <button class="btn" type="button" data-close>取消</button>
          <button class="btn primary" type="submit">创建</button>
        </div>
        <div class="note" id="import-status" role="status"></div>
      </form>`;
    document.body.appendChild(modal);
    modal.addEventListener("click", (event) => {
      if (event.target === modal || event.target.closest("[data-close]")) closeImportModal();
    });
    $("#import-form").addEventListener("submit", submitImport);
  }

  async function submitImport(event) {
    event.preventDefault();
    const form = event.target;
    const status = $("#import-status");
    const button = form.querySelector('button[type="submit"]');
    const data = Object.fromEntries(new FormData(form).entries());
    button.disabled = true;
    status.textContent = "正在创建并抽取原文…";
    try {
      const response = await fetch("/api/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || `${response.status}`);
      status.textContent = "已创建，正在打开…";
      closeImportModal();
      await refresh();
      location.hash = `#/project/${encodeURIComponent(body.project)}`;
    } catch (error) {
      status.textContent = `创建失败：${error.message}`;
      button.disabled = false;
    }
  }

  async function refresh() {
    const button = $("#refresh");
    if (button) {
      button.disabled = true;
      button.textContent = "刷新中…";
    }
    try {
      const result = await loadData();
      state.data = result.data;
      state.source = result.source;
      state.error = result.data ? null : "无法读取 /api/data 或 data.json。请确认本地服务已启动。";
      applyDefaults(state.data);
    } catch (error) {
      state.error = `读取失败：${error.message}`;
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = "刷新";
      }
      updateChrome();
      render();
    }
  }

  function render() {
    updateChrome();
    const hash = location.hash.replace(/^#/, "") || "/";
    const compareMatch = hash.match(/^\/compare\/([^/]+)\/([^/]+)$/);
    if (compareMatch) {
      renderCompare(decodeURIComponent(compareMatch[1]), decodeURIComponent(compareMatch[2]));
      window.scrollTo({ top: 0 });
      return;
    }
    const match = hash.match(/^\/project\/([^/]+)(?:\/([a-z]+))?$/);
    if (match) {
      renderDetail(decodeURIComponent(match[1]), match[2] || "units");
    } else {
      renderOverview();
    }
    window.scrollTo({ top: 0 });
  }

  async function shutdownServer() {
    if (!confirm("停止本地看板服务？")) return;
    try {
      await fetch("/api/shutdown", { method: "POST" });
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>服务已停止</h1>
          <p>可以关闭此页面。下次双击 <code>dashboard.exe</code> 或重新运行服务即可。</p>
        </section>`;
      $("#shutdown").classList.add("hidden");
      $("#generated-at").textContent = "";
    } catch (error) {
      alert(`停止失败：${error.message}`);
    }
  }

  async function init() {
    loadPriceState();
    $("#refresh").addEventListener("click", refresh);
    $("#shutdown").addEventListener("click", shutdownServer);
    window.addEventListener("hashchange", render);
    document.addEventListener("click", (event) => {
      if (!event.target.closest(".model-picker")) {
        $("#model-menu")?.classList.add("hidden");
      }
    });
    await loadPricing();
    await refresh();
  }

  init();
})();
