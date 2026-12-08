(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const nf = new Intl.NumberFormat("zh-CN");
  const fmtInt = (v) => (v === null || v === undefined ? "—" : nf.format(Math.round(v)));

  function escapeHTML(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  const glState = {
    ctx: null,
    slug: "",
    project: null,
    data: null,
    query: "",
    category: "all",
    status: "all",
    preview: null,
    replaceCtx: null,
  };

  function setStatus(message, tone = "") {
    const el = $("#gl-status");
    if (!el) return;
    el.textContent = message;
    el.className = `note cmp-status ${tone}`.trim();
  }

  function statusBadge(status) {
    if (status === "final") return `<span class="badge final">已定稿</span>`;
    if (status === "deprecated") return `<span class="badge empty">已弃用</span>`;
    return `<span class="badge draft">待定</span>`;
  }

  function filteredTerms() {
    const terms = glState.data?.terms || [];
    const q = glState.query.trim().toLowerCase();
    return terms.filter((t) => {
      if (glState.category !== "all" && t.category !== glState.category) return false;
      if (glState.status === "forbidden_hits") {
        if (!t.forbidden_hit_total) return false;
      } else if (glState.status !== "all" && t.status !== glState.status) {
        return false;
      }
      if (q) {
        const hay = `${t.source} ${t.target} ${t.forbidden} ${t.notes} ${t.first_seen}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderForbiddenCell(term) {
    const raw = (term.forbidden || "").trim();
    if (!raw) return `<span class="meta-text">—</span>`;
    const hitMap = new Map((term.forbidden_hits || []).map((h) => [h.variant, h]));
    const variants = raw.split(/[|｜]/).map((s) => s.trim()).filter(Boolean);
    return `<div class="gl-forbid-list">${variants.map((v) => {
      const hit = hitMap.get(v);
      if (hit && hit.count > 0) {
        return `<span class="gl-forbid-pill hit" title="在 ${hit.units.join(", ")} 中仍有 ${hit.count} 处残留">
          <span>${escapeHTML(v)}</span>
          <strong>${hit.count}</strong>
          <button type="button" class="gl-clean-btn" data-clean-variant="${escapeHTML(v)}" data-clean-target="${escapeHTML(term.target)}" data-term-idx="${term.row_index}" title="预览并一键替换为「${escapeHTML(term.target)}」">清理</button>
        </span>`;
      }
      return `<span class="gl-forbid-pill">${escapeHTML(v)}</span>`;
    }).join("")}</div>`;
  }

  function renderRows() {
    const tbody = $("#gl-rows");
    if (!tbody) return;
    const list = filteredTerms();
    const total = (glState.data?.terms || []).length;
    const countEl = $("#gl-filter-count");
    if (countEl) countEl.textContent = `${list.length} / ${total} 条`;

    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-state">没有匹配的术语条目</td></tr>`;
      return;
    }

    tbody.innerHTML = list.map((term) => `
      <tr class="${term.forbidden_hit_total ? "gl-row-warn" : ""}" data-row-index="${term.row_index}">
        <td>
          <div class="gl-source"><strong>${escapeHTML(term.source)}</strong></div>
          ${term.first_seen ? `<div class="meta-text">首见：${escapeHTML(term.first_seen)}</div>` : ""}
        </td>
        <td>
          <div class="gl-target">${escapeHTML(term.target)}</div>
        </td>
        <td>
          <span class="gl-cat-tag">${escapeHTML(term.category)}</span>
          ${statusBadge(term.status)}
        </td>
        <td class="num">
          ${term.target_hits > 0
            ? `<strong title="出现在 ${term.target_unit_count} 个章节">${fmtInt(term.target_hits)}</strong><div class="meta-text">${term.target_unit_count} 章</div>`
            : `<span class="meta-text">0</span>`}
        </td>
        <td>${renderForbiddenCell(term)}</td>
        <td class="gl-notes-cell">${term.notes ? escapeHTML(term.notes) : `<span class="meta-text">—</span>`}</td>
        <td class="gl-ops">
          <button type="button" class="btn btn-small" data-term-replace="${term.row_index}" title="修改译名并全书一键替换">改名替换</button>
          <button type="button" class="btn btn-small" data-term-edit="${term.row_index}">编辑</button>
          <button type="button" class="btn btn-small danger" data-term-delete="${term.row_index}">删除</button>
        </td>
      </tr>
    `).join("");
  }

  function renderPage() {
    const { project, slug, data } = glState;
    const stats = data?.stats || {};
    const categories = data?.categories || ["人名", "地名", "机构", "作品", "术语", "其他"];

    $("#app").innerHTML = `
      <div class="detail-head">
        <div>
          <a class="back" href="#/project/${encodeURIComponent(slug)}">← 返回项目</a>
          <div class="cmp-title-row">
            <h1>${escapeHTML(project.title)} · 术语表管理与全局统一</h1>
          </div>
          <div class="sub">
            <code>projects/${escapeHTML(slug)}/glossary/terms.csv</code> · 共扫描 ${fmtInt(data?.chapter_count || 0)} 个译文章节
          </div>
        </div>
        <div class="cmp-head-actions">
          <button type="button" class="btn btn-small primary" id="gl-add-btn">+ 新增术语</button>
          <button type="button" class="btn btn-small" id="gl-free-replace-btn">自由全局替换</button>
        </div>
      </div>

      <section class="metrics gl-metrics" aria-label="术语表指标">
        <div class="summary-item"><div class="summary-label">总词条</div><div class="summary-value">${fmtInt(stats.total)}</div></div>
        <div class="summary-item"><div class="summary-label">已定稿 (final)</div><div class="summary-value">${fmtInt(stats.final)}</div></div>
        <div class="summary-item"><div class="summary-label">待定 (draft)</div><div class="summary-value">${fmtInt(stats.draft)}</div></div>
        <div class="summary-item gl-metric-click${stats.with_forbidden_hits ? " alert" : ""}" id="gl-metric-forbid" title="点击仅显示存在禁用变体残留的词条">
          <div class="summary-label">禁用变体残留</div>
          <div class="summary-value">${fmtInt(stats.with_forbidden_hits)}</div>
        </div>
      </section>

      <div class="cmp-toolbar">
        <input id="gl-search" type="search" placeholder="搜索原文、译名、禁用变体或备注…" value="${escapeHTML(glState.query)}" autocomplete="off">
        <select id="gl-cat-filter" aria-label="按分类筛选">
          <option value="all">全部分类</option>
          ${categories.map((c) => `<option value="${escapeHTML(c)}"${glState.category === c ? " selected" : ""}>${escapeHTML(c)}</option>`).join("")}
        </select>
        <select id="gl-status-filter" aria-label="按状态筛选">
          <option value="all"${glState.status === "all" ? " selected" : ""}>全部状态</option>
          <option value="forbidden_hits"${glState.status === "forbidden_hits" ? " selected" : ""}>仅看禁用变体残留（${stats.with_forbidden_hits || 0}）</option>
          <option value="final"${glState.status === "final" ? " selected" : ""}>已定稿 (final)</option>
          <option value="draft"${glState.status === "draft" ? " selected" : ""}>待定 (draft)</option>
          <option value="deprecated"${glState.status === "deprecated" ? " selected" : ""}>已弃用 (deprecated)</option>
        </select>
        <span class="meta-text" id="gl-filter-count"></span>
        <span class="spacer"></span>
        <span class="meta-text">替换前自动在 <code>notes/archive/</code> 备份章节，跳过 LaTeX 命令与注释</span>
      </div>

      <div id="gl-status" class="note cmp-status" role="status"></div>

      <section class="panel">
        <div class="table-wrap">
          <table class="gl-table">
            <thead>
              <tr>
                <th style="width:20%">原文</th>
                <th style="width:15%">标准译名</th>
                <th style="width:11%">分类 / 状态</th>
                <th class="num" style="width:8%">正文出现</th>
                <th style="width:18%">禁用变体（含残留检测）</th>
                <th>备注</th>
                <th style="width:170px">操作</th>
              </tr>
            </thead>
            <tbody id="gl-rows"></tbody>
          </table>
        </div>
      </section>`;

    renderRows();

    $("#gl-add-btn").addEventListener("click", () => openTermModal(null));
    $("#gl-free-replace-btn").addEventListener("click", () => openReplaceModal({
      find: "",
      replace: "",
      termIndex: null,
      mode: "free",
    }));
    $("#gl-metric-forbid").addEventListener("click", () => {
      glState.status = glState.status === "forbidden_hits" ? "all" : "forbidden_hits";
      $("#gl-status-filter").value = glState.status;
      renderRows();
    });
    $("#gl-search").addEventListener("input", (ev) => {
      glState.query = ev.target.value;
      renderRows();
    });
    $("#gl-cat-filter").addEventListener("change", (ev) => {
      glState.category = ev.target.value;
      renderRows();
    });
    $("#gl-status-filter").addEventListener("change", (ev) => {
      glState.status = ev.target.value;
      renderRows();
    });
    $("#gl-rows").addEventListener("click", onTableClick);
  }

  async function reloadGlossary(keepMessage = false) {
    const data = await glState.ctx.fetchJSON(`/api/glossary?project=${encodeURIComponent(glState.slug)}`);
    glState.data = data;
    const prevMsg = keepMessage ? ($("#gl-status")?.textContent || "") : "";
    const prevCls = keepMessage ? ($("#gl-status")?.className || "note cmp-status") : "note cmp-status";
    renderPage();
    if (keepMessage && prevMsg) {
      const el = $("#gl-status");
      if (el) {
        el.textContent = prevMsg;
        el.className = prevCls;
      }
    }
  }

  function onTableClick(event) {
    const cleanBtn = event.target.closest("[data-clean-variant]");
    if (cleanBtn) {
      openReplaceModal({
        find: cleanBtn.dataset.cleanVariant,
        replace: cleanBtn.dataset.cleanTarget,
        termIndex: null,
        mode: "clean",
        autoPreview: true,
      });
      return;
    }

    const repBtn = event.target.closest("[data-term-replace]");
    if (repBtn) {
      const idx = Number(repBtn.dataset.termReplace);
      const term = (glState.data?.terms || []).find((t) => t.row_index === idx);
      if (term) {
        openReplaceModal({
          find: term.target,
          replace: term.target,
          termIndex: term.row_index,
          termSource: term.source,
          mode: "rename",
        });
      }
      return;
    }

    const editBtn = event.target.closest("[data-term-edit]");
    if (editBtn) {
      const idx = Number(editBtn.dataset.termEdit);
      const term = (glState.data?.terms || []).find((t) => t.row_index === idx);
      if (term) openTermModal(term);
      return;
    }

    const delBtn = event.target.closest("[data-term-delete]");
    if (delBtn) {
      const idx = Number(delBtn.dataset.termDelete);
      const term = (glState.data?.terms || []).find((t) => t.row_index === idx);
      if (!term) return;
      if (!confirm(`确认从术语表中删除「${term.source} → ${term.target}」？（不会改动已译章节正文）`)) return;
      deleteTerm(idx, term.source);
    }
  }

  async function deleteTerm(rowIndex, label) {
    setStatus(`正在删除术语「${label}」…`, "busy");
    try {
      const resp = await fetch("/api/glossary/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: glState.slug, row_index: rowIndex }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      await reloadGlossary(false);
      setStatus(`已删除术语「${label}」。`, "ok");
    } catch (err) {
      setStatus(`删除失败：${err.message}`, "error");
    }
  }

  function closeTermModal() {
    $("#gl-term-modal")?.remove();
  }

  function openTermModal(term) {
    closeTermModal();
    const isEdit = Boolean(term);
    const categories = ["人名", "地名", "机构", "作品", "术语", "其他"];
    const curCat = term?.category || "术语";
    const curStatus = term?.status || "final";

    const modal = document.createElement("div");
    modal.id = "gl-term-modal";
    modal.className = "modal-backdrop";
    modal.innerHTML = `
      <form class="modal-card" id="gl-term-form">
        <div class="modal-head">
          <h2>${isEdit ? "编辑术语词条" : "新增术语词条"}</h2>
          <button class="icon-btn" type="button" data-close aria-label="关闭">×</button>
        </div>
        <label>原文（Source）
          <input name="source" type="text" required value="${escapeHTML(term?.source || "")}" placeholder="如：College-on-the-Hill">
        </label>
        <label>标准译名（Target）
          <input name="target" type="text" required value="${escapeHTML(term?.target || "")}" placeholder="如：山丘学院">
        </label>
        <div class="gl-form-row">
          <label>分类
            <select name="category">
              ${categories.map((c) => `<option value="${c}"${c === curCat ? " selected" : ""}>${c}</option>`).join("")}
            </select>
          </label>
          <label>状态
            <select name="status">
              <option value="final"${curStatus === "final" ? " selected" : ""}>已定稿 (final)</option>
              <option value="draft"${curStatus === "draft" ? " selected" : ""}>待定 (draft)</option>
              <option value="deprecated"${curStatus === "deprecated" ? " selected" : ""}>已弃用 (deprecated)</option>
            </select>
          </label>
          <label>首见章节（选填）
            <input name="first_seen" type="text" value="${escapeHTML(term?.first_seen || "")}" placeholder="如：ch01-01">
          </label>
        </div>
        <label>禁用变体（多个用 | 分隔，质检 A2 与本页残留扫描将自动标红）
          <input name="forbidden" type="text" value="${escapeHTML(term?.forbidden || "")}" placeholder="如：山上学院|丘上学院">
        </label>
        <label>备注说明（选填）
          <textarea name="notes" rows="3" placeholder="译名依据、人物身份或上下文说明">${escapeHTML(term?.notes || "")}</textarea>
        </label>
        <div class="modal-actions">
          <button class="btn" type="button" data-close>取消</button>
          <button class="btn primary" type="submit">${isEdit ? "保存修改" : "添加到术语表"}</button>
        </div>
        <div class="note" id="gl-term-msg" role="status"></div>
      </form>`;
    document.body.appendChild(modal);

    modal.addEventListener("click", (ev) => {
      if (ev.target === modal || ev.target.closest("[data-close]")) closeTermModal();
    });
    $("#gl-term-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      const msg = $("#gl-term-msg");
      const btn = form.querySelector('button[type="submit"]');
      btn.disabled = true;
      if (msg) msg.textContent = "保存中…";
      try {
        const payload = {
          project: glState.slug,
          row_index: isEdit ? term.row_index : null,
          source: form.elements.source.value.trim(),
          target: form.elements.target.value.trim(),
          category: form.elements.category.value,
          status: form.elements.status.value,
          forbidden: form.elements.forbidden.value.trim(),
          first_seen: form.elements.first_seen.value.trim(),
          notes: form.elements.notes.value.trim(),
        };
        const resp = await fetch("/api/glossary/term", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const res = await resp.json();
        if (!resp.ok) throw new Error(res.error || `${resp.status}`);
        closeTermModal();
        await reloadGlossary(false);
        setStatus(`已${isEdit ? "更新" : "新增"}术语：${payload.source} → ${payload.target}`, "ok");
      } catch (err) {
        if (msg) msg.textContent = `保存失败：${err.message}`;
        btn.disabled = false;
      }
    });
  }

  function closeReplaceModal() {
    $("#gl-replace-modal")?.remove();
    glState.preview = null;
    glState.replaceCtx = null;
  }

  function openReplaceModal(opts) {
    closeReplaceModal();
    glState.replaceCtx = opts;
    glState.preview = null;

    const title = opts.mode === "clean"
      ? "清理禁用变体 · 全书安全替换"
      : (opts.mode === "rename"
        ? `改名并全局替换（${opts.termSource || ""}）`
        : "全书自由全局替换");

    const modal = document.createElement("div");
    modal.id = "gl-replace-modal";
    modal.className = "modal-backdrop";
    modal.innerHTML = `
      <div class="modal-card gl-replace-card">
        <div class="modal-head">
          <h2>${escapeHTML(title)}</h2>
          <button class="icon-btn" type="button" data-close aria-label="关闭">×</button>
        </div>
        <div class="gl-replace-inputs">
          <label>查找旧词
            <input id="gl-rep-find" type="text" value="${escapeHTML(opts.find || "")}" placeholder="要替换的旧译名或禁用变体">
          </label>
          <label>替换为新词
            <input id="gl-rep-to" type="text" value="${escapeHTML(opts.replace || "")}" placeholder="统一后的标准译名">
          </label>
        </div>
        <div class="gl-replace-opts">
          <label class="cmp-checkbox">
            <input id="gl-rep-notes" type="checkbox" checked>
            <span>同时替换 <code>\\zhu{}</code> / <code>\\footnote{}</code> 注释正文内部</span>
          </label>
          ${opts.termIndex !== null && opts.termIndex !== undefined ? `
            <label class="cmp-checkbox">
              <input id="gl-rep-sync-term" type="checkbox" checked>
              <span>同步更新术语表标准译名，并将旧译名记入「禁用变体」防回归</span>
            </label>
          ` : ""}
        </div>
        <div class="gl-replace-bar">
          <button type="button" class="btn primary" id="gl-rep-preview-btn">扫描全书预览</button>
          <span class="note" id="gl-rep-summary">先扫描预览，确认命中上下文后再执行替换（自动跳过 LaTeX 命令与 % 注释）。</span>
        </div>
        <div id="gl-rep-results" class="gl-rep-results"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-close>取消</button>
          <button class="btn danger" type="button" id="gl-rep-apply-btn" disabled>确认执行全局替换（自动备份）</button>
        </div>
      </div>`;
    document.body.appendChild(modal);

    modal.addEventListener("click", (ev) => {
      if (ev.target === modal || ev.target.closest("[data-close]")) closeReplaceModal();
    });
    $("#gl-rep-preview-btn").addEventListener("click", runReplacePreview);
    $("#gl-rep-apply-btn").addEventListener("click", runReplaceApply);

    const focusEl = opts.mode === "rename" ? $("#gl-rep-to") : $("#gl-rep-find");
    focusEl?.focus();
    focusEl?.select();

    if (opts.autoPreview) {
      runReplacePreview();
    }
  }

  async function runReplacePreview() {
    const find = $("#gl-rep-find")?.value.trim() || "";
    const replace = $("#gl-rep-to")?.value.trim() || "";
    const includeNotes = Boolean($("#gl-rep-notes")?.checked);
    const summary = $("#gl-rep-summary");
    const box = $("#gl-rep-results");
    const applyBtn = $("#gl-rep-apply-btn");

    if (!find || !replace) {
      if (summary) summary.textContent = "请先填写「查找旧词」和「替换为新词」。";
      return;
    }
    if (find === replace) {
      if (summary) summary.textContent = "新旧译名相同，请修改「替换为新词」后再扫描。";
      return;
    }

    if (summary) summary.textContent = "正在扫描全书 chapters/*.tex …";
    if (applyBtn) applyBtn.disabled = true;
    try {
      const resp = await fetch("/api/glossary/replace-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: glState.slug,
          find,
          replace,
          include_notes: includeNotes,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      glState.preview = res;

      if (!res.total_matches) {
        if (summary) summary.textContent = `未在 chapters/*.tex 中找到「${find}」的安全匹配。`;
        const canUpdateTermOnly = glState.replaceCtx?.termIndex !== null
          && glState.replaceCtx?.termIndex !== undefined
          && $("#gl-rep-sync-term")?.checked;
        if (box) {
          box.innerHTML = `<div class="empty-state">${canUpdateTermOnly
            ? "正文中没有匹配项；仍可点击右下角按钮仅更新术语表。"
            : "没有需要替换的章节内容。"}</div>`;
        }
        if (applyBtn) applyBtn.disabled = !canUpdateTermOnly;
        return;
      }

      if (summary) {
        summary.innerHTML = `共找到 <strong>${fmtInt(res.total_matches)}</strong> 处匹配，涉及 <strong>${res.affected_units}</strong> 个章节。可取消勾选不需要改动的章节：`;
      }
      if (box) {
        box.innerHTML = `
          <div class="gl-rep-selbar">
            <button type="button" class="btn btn-small" id="gl-sel-all">全选章节</button>
            <button type="button" class="btn btn-small" id="gl-sel-none">全不选</button>
          </div>
          ${res.chapters.map((ch) => `
            <div class="gl-rep-unit">
              <div class="gl-rep-unit-head">
                <label class="cmp-checkbox">
                  <input type="checkbox" data-unit-check="${escapeHTML(ch.unit)}" checked>
                  <strong>${escapeHTML(ch.unit)}</strong>
                  <span class="meta-text">（${ch.count} 处）</span>
                </label>
                <a class="link-btn" href="#/compare/${encodeURIComponent(glState.slug)}/${encodeURIComponent(ch.unit)}" target="_blank" rel="noopener">打开对照页 ↗</a>
              </div>
              <div class="gl-rep-snippets">
                ${ch.snippets.map((sn) => `
                  <div class="gl-rep-line">
                    <span class="gl-line-no">L${sn.line}</span>
                    <span>${escapeHTML(sn.left)}<del class="gl-del">${escapeHTML(sn.match)}</del><ins class="gl-ins">${escapeHTML(sn.replacement)}</ins>${escapeHTML(sn.right)}</span>
                  </div>
                `).join("")}
                ${ch.truncated ? `<div class="meta-text">… 本章其余 ${ch.truncated} 处已折叠</div>` : ""}
              </div>
            </div>
          `).join("")}`;

        $("#gl-sel-all")?.addEventListener("click", () => {
          $$("input[data-unit-check]", box).forEach((el) => { el.checked = true; });
        });
        $("#gl-sel-none")?.addEventListener("click", () => {
          $$("input[data-unit-check]", box).forEach((el) => { el.checked = false; });
        });
      }
      if (applyBtn) applyBtn.disabled = false;
    } catch (err) {
      if (summary) summary.textContent = `扫描失败：${err.message}`;
    }
  }

  async function runReplaceApply() {
    const find = $("#gl-rep-find")?.value.trim() || "";
    const replace = $("#gl-rep-to")?.value.trim() || "";
    const includeNotes = Boolean($("#gl-rep-notes")?.checked);
    const syncTerm = Boolean($("#gl-rep-sync-term")?.checked);
    const termIndex = syncTerm ? glState.replaceCtx?.termIndex : null;
    const checkedUnits = $$("#gl-rep-results input[data-unit-check]:checked").map((el) => el.dataset.unitCheck);
    const summary = $("#gl-rep-summary");
    const applyBtn = $("#gl-rep-apply-btn");

    if (!checkedUnits.length && termIndex === null) {
      if (summary) summary.textContent = "请至少勾选一个要替换的章节。";
      return;
    }

    if (applyBtn) {
      applyBtn.disabled = true;
      applyBtn.textContent = "替换中…";
    }
    try {
      const resp = await fetch("/api/glossary/replace-apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: glState.slug,
          find,
          replace,
          units: checkedUnits.length ? checkedUnits : ["__none__"],
          include_notes: includeNotes,
          update_term_index: termIndex,
          add_old_to_forbidden: syncTerm,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);

      closeReplaceModal();
      await reloadGlossary(false);
      const parts = [];
      if (res.replaced_count > 0) {
        parts.push(`已完成全局替换：将「${find}」→「${replace}」，共替换 ${res.replaced_count} 处（${res.modified_units.length} 章）`);
      }
      if (res.term_updated) {
        parts.push("已同步更新术语表并将旧译名记入禁用变体");
      }
      if (res.backup_dir) {
        parts.push(`原文件已备份至 ${res.backup_dir}`);
      }
      setStatus(parts.join("；") + "。", "ok");
    } catch (err) {
      if (summary) summary.textContent = `替换失败：${err.message}`;
      if (applyBtn) {
        applyBtn.disabled = false;
        applyBtn.textContent = "确认执行全局替换（自动备份）";
      }
    }
  }

  async function render(ctx, slug) {
    closeTermModal();
    closeReplaceModal();
    glState.ctx = ctx;
    glState.slug = slug;
    glState.query = "";
    glState.category = "all";
    glState.status = "all";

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
    glState.project = project;

    $("#app").innerHTML = `<section class="welcome"><h1>正在载入术语表与正文扫描…</h1><p>${escapeHTML(project.title)}</p></section>`;
    try {
      glState.data = await ctx.fetchJSON(`/api/glossary?project=${encodeURIComponent(slug)}`);
      renderPage();
    } catch (err) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>术语表读取失败</h1>
          <p>${escapeHTML(err.message)}</p>
          <div class="actions"><a class="btn" href="#/project/${encodeURIComponent(slug)}">返回项目</a></div>
        </section>`;
    }
  }

  window.BabelGlossary = { render };
})();
