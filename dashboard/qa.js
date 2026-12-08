(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const nf = new Intl.NumberFormat("zh-CN");
  const fmtInt = (v) => (v === null || v === undefined ? "—" : nf.format(Math.round(v)));

  function escapeHTML(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  const qaState = {
    ctx: null,
    slug: "",
    project: null,
    data: null,
    codeFilter: "all",
    unitFilter: "all",
    query: "",
  };

  function setStatus(message, tone = "") {
    const el = $("#qa-status");
    if (!el) return;
    el.textContent = message;
    el.className = `note cmp-status ${tone}`.trim();
  }

  function highlightMatch(snippet, matchText) {
    if (!matchText || !snippet.includes(matchText)) return escapeHTML(snippet);
    const idx = snippet.indexOf(matchText);
    return `${escapeHTML(snippet.slice(0, idx))}<mark class="qa-hit">${escapeHTML(matchText)}</mark>${escapeHTML(snippet.slice(idx + matchText.length))}`;
  }

  function filteredUnits() {
    const units = qaState.data?.units || [];
    const q = qaState.query.trim().toLowerCase();
    const out = [];
    for (const u of units) {
      if (qaState.unitFilter !== "all" && u.unit !== qaState.unitFilter) continue;
      const items = (u.items || []).filter((item) => {
        if (qaState.codeFilter === "autofix") {
          if (!item.auto_fixable) return false;
        } else if (qaState.codeFilter !== "all" && item.code !== qaState.codeFilter) {
          return false;
        }
        if (q) {
          const hay = `${item.unit} ${item.paragraph_id} ${item.code} ${item.message} ${item.snippet}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      if (items.length) out.push({ ...u, items });
    }
    return out;
  }

  function renderResults() {
    const host = $("#qa-results");
    if (!host) return;
    const units = filteredUnits();
    const totalShown = units.reduce((acc, u) => acc + u.items.length, 0);
    const totalAll = qaState.data?.stats?.total_issues || 0;
    const countEl = $("#qa-filter-count");
    if (countEl) countEl.textContent = `${totalShown} / ${totalAll} 处问题 · ${units.length} 章`;

    if (!totalAll) {
      host.innerHTML = `<div class="welcome"><h2>全书零质检问题</h2><p>已扫描全部 ${fmtInt(qaState.data?.chapter_count || 0)} 个章节，A2/A4/A5/A6/A10/A13 均未发现异常。</p></div>`;
      return;
    }
    if (!units.length) {
      host.innerHTML = `<div class="empty-state">当前筛选条件下没有匹配的问题。</div>`;
      return;
    }

    host.innerHTML = units.map((u) => `
      <section class="panel qa-unit-card">
        <div class="panel-head">
          <div class="qa-unit-title">
            <h2>${escapeHTML(u.unit)}</h2>
            <span class="meta-text">${u.items.length} 处问题</span>
            ${u.auto_fixable ? `<span class="badge review">含 ${u.auto_fixable} 处可自动修标点</span>` : ""}
          </div>
          <div class="qa-unit-actions">
            ${u.auto_fixable ? `<button type="button" class="btn btn-small" data-qa-fix-unit="${escapeHTML(u.unit)}">一键修本章标点</button>` : ""}
            <a class="btn btn-small" href="#/compare/${encodeURIComponent(qaState.slug)}/${encodeURIComponent(u.unit)}">打开本章对照 ↗</a>
          </div>
        </div>
        <div class="qa-item-list">
          ${u.items.map((item) => {
            const sevCls = item.severity === "ERROR" ? "err" : "warn";
            const jumpUrl = `#/compare/${encodeURIComponent(qaState.slug)}/${encodeURIComponent(item.unit)}?pid=${encodeURIComponent(item.paragraph_id)}`;
            return `
              <div class="qa-item">
                <div class="qa-item-left">
                  <span class="cmp-issue-pill ${sevCls}"><strong>${escapeHTML(item.code)}</strong> ${escapeHTML(item.rule_label)}</span>
                  <span class="qa-pid">${escapeHTML(item.paragraph_id)}</span>
                  <span class="qa-msg">${escapeHTML(item.message)}</span>
                </div>
                <a class="btn btn-small primary" href="${jumpUrl}" title="跳转到对照页并自动滚到该段">直达段落 ↗</a>
                <div class="qa-snippet">${highlightMatch(item.snippet, item.match)}</div>
              </div>`;
          }).join("")}
        </div>
      </section>
    `).join("");
  }

  function renderPage() {
    const { project, slug, data } = qaState;
    const stats = data?.stats || {};
    const byCode = stats.by_code || {};
    const ruleLabels = data?.rule_labels || {};
    const allUnits = data?.units || [];

    const codeChips = Object.entries(byCode)
      .sort((a, b) => b[1] - a[1])
      .map(([code, cnt]) => {
        const active = qaState.codeFilter === code ? " active" : "";
        return `<button type="button" class="cmp-chip${active}" data-qa-code="${escapeHTML(code)}">${escapeHTML(code)} ${escapeHTML(ruleLabels[code] || "")} (${cnt})</button>`;
      }).join("");

    $("#app").innerHTML = `
      <div class="detail-head">
        <div>
          <a class="back" href="#/project/${encodeURIComponent(slug)}">← 返回项目</a>
          <div class="cmp-title-row">
            <h1>${escapeHTML(project.title)} · 全书批量质检中心</h1>
          </div>
          <div class="sub">
            共扫描 ${fmtInt(data?.chapter_count || 0)} 章 · 命中 ${fmtInt(stats.affected_units || 0)} 章 / ${fmtInt(stats.affected_paragraphs || 0)} 段
          </div>
        </div>
        <div class="cmp-head-actions">
          <button type="button" class="btn btn-small" id="qa-rescan-btn">重新扫描</button>
          <button type="button" class="btn btn-small primary" id="qa-autofix-all"${stats.auto_fixable ? "" : " disabled"} title="自动修复全书 A4 半角标点与 A6 省略号/破折号（跳过 LaTeX 命令与注释，修改前自动备份）">
            一键修安全标点 (${fmtInt(stats.auto_fixable || 0)})
          </button>
        </div>
      </div>

      <section class="metrics gl-metrics" aria-label="质检汇总">
        <div class="summary-item"><div class="summary-label">总问题数</div><div class="summary-value">${fmtInt(stats.total_issues)}</div></div>
        <div class="summary-item${stats.errors ? " gl-metric-click alert" : ""}"><div class="summary-label">阻断 / ERROR</div><div class="summary-value">${fmtInt(stats.errors)}</div></div>
        <div class="summary-item"><div class="summary-label">提示 / WARN</div><div class="summary-value">${fmtInt(stats.warns)}</div></div>
        <div class="summary-item gl-metric-click" id="qa-metric-autofix" title="点击筛选可一键自动修复的 A4/A6 标点问题">
          <div class="summary-label">可自动修标点 (A4/A6)</div>
          <div class="summary-value">${fmtInt(stats.auto_fixable)}</div>
        </div>
      </section>

      ${codeChips ? `<div class="qa-code-bar"><button type="button" class="cmp-chip${qaState.codeFilter === "all" ? " active" : ""}" data-qa-code="all">全部 (${stats.total_issues || 0})</button>${codeChips}</div>` : ""}

      <div class="cmp-toolbar">
        <input id="qa-search" type="search" placeholder="搜索章节、段落号、规则或命中片段…" value="${escapeHTML(qaState.query)}" autocomplete="off">
        <select id="qa-unit-filter" aria-label="按章节筛选">
          <option value="all">全部问题章节（${allUnits.length} 章）</option>
          ${allUnits.map((u) => `<option value="${escapeHTML(u.unit)}"${qaState.unitFilter === u.unit ? " selected" : ""}>${escapeHTML(u.unit)}（${u.issue_count} 处）</option>`).join("")}
        </select>
        <span class="meta-text" id="qa-filter-count"></span>
        <span class="spacer"></span>
        <span class="meta-text">点击任意条目的「直达段落 ↗」即可在双栏对照页自动定位并修复</span>
      </div>

      <div id="qa-status" class="note cmp-status" role="status"></div>
      <div id="qa-results"></div>`;

    renderResults();

    $("#qa-rescan-btn").addEventListener("click", () => reloadQa(true));
    $("#qa-autofix-all").addEventListener("click", () => runAutofix(null));
    $("#qa-metric-autofix").addEventListener("click", () => {
      qaState.codeFilter = qaState.codeFilter === "autofix" ? "all" : "autofix";
      renderPage();
    });
    $("#qa-search").addEventListener("input", (ev) => {
      qaState.query = ev.target.value;
      renderResults();
    });
    $("#qa-unit-filter").addEventListener("change", (ev) => {
      qaState.unitFilter = ev.target.value;
      renderResults();
    });
    $("#app").addEventListener("click", (ev) => {
      const chip = ev.target.closest("[data-qa-code]");
      if (chip) {
        qaState.codeFilter = chip.dataset.qaCode;
        renderPage();
        return;
      }
      const fixUnit = ev.target.closest("[data-qa-fix-unit]");
      if (fixUnit) {
        runAutofix([fixUnit.dataset.qaFixUnit]);
      }
    });
  }

  async function reloadQa(showNotice = false) {
    if (showNotice) setStatus("正在重新扫描全书章节…", "busy");
    qaState.data = await qaState.ctx.fetchJSON(`/api/qa-scan?project=${encodeURIComponent(qaState.slug)}`);
    renderPage();
    if (showNotice) {
      setStatus(`扫描完成：共发现 ${qaState.data.stats.total_issues} 处问题。`, "ok");
    }
  }

  async function runAutofix(units) {
    const scopeLabel = units ? `章节 ${units.join(", ")}` : "全书所有章节";
    if (!confirm(`确认对 ${scopeLabel} 执行安全机械标点自动修复（A4 半角标点 + A6 省略号/破折号）？\n\n修改前会自动在 notes/archive/ 创建备份，且跳过 LaTeX 命令与 % 注释。`)) {
      return;
    }
    setStatus(`正在对 ${scopeLabel} 执行自动修复…`, "busy");
    try {
      const resp = await fetch("/api/qa-autofix", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: qaState.slug,
          units,
          codes: ["A4", "A6"],
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      await reloadQa(false);
      if (res.fixed_count > 0) {
        setStatus(`已自动修复 ${res.fixed_count} 处安全标点（涉及 ${res.modified_units.length} 章，备份至 ${res.backup_dir}）。`, "ok");
      } else {
        setStatus("未发现可安全自动修复的机械标点。", "ok");
      }
    } catch (err) {
      setStatus(`自动修复失败：${err.message}`, "error");
    }
  }

  async function render(ctx, slug) {
    qaState.ctx = ctx;
    qaState.slug = slug;
    qaState.codeFilter = "all";
    qaState.unitFilter = "all";
    qaState.query = "";

    const project = ctx.state.data?.projects?.find((p) => p.slug === slug);
    if (!project) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>未找到项目</h1>
          <p>没有名为 <code>${escapeHTML(slug)}</code> 的项目。</p>
          <div class="actions"><a class="btn" href="#/">返回总览</a></div>
        </section>`;
      return;
    }
    qaState.project = project;

    $("#app").innerHTML = `<section class="welcome"><h1>正在执行全书批量质检…</h1><p>${escapeHTML(project.title)}</p></section>`;
    try {
      qaState.data = await ctx.fetchJSON(`/api/qa-scan?project=${encodeURIComponent(slug)}`);
      renderPage();
    } catch (err) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>批量质检失败</h1>
          <p>${escapeHTML(err.message)}</p>
          <div class="actions"><a class="btn" href="#/project/${encodeURIComponent(slug)}">返回项目</a></div>
        </section>`;
    }
  }

  window.BabelQA = { render };
})();
