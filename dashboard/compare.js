(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const nf = new Intl.NumberFormat("zh-CN");
  const fmtInt = (v) => (v === null || v === undefined ? "—" : nf.format(Math.round(v)));

  function escapeHTML(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function escapeRegExp(str) {
    return String(str).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  const cmpState = {
    ctx: null,
    project: null,
    slug: "",
    unit: "",
    data: null,
    exportPath: "",
    fontSize: "m",
    filter: "all",
    query: "",
    // openDrawers: Map<pid, { mode: "edit"|"insert", noteIndex: number|null, anchor: string, sentenceIndex: number|null, draft: string, kind: string }>
    openDrawers: new Map(),
    // openRawEditors: Set<pid>
    openRawEditors: new Set(),
    // openDiffs: Set<pid>
    openDiffs: new Set(),
    // openPolish: Map<pid, { scope: "paragraph"|"sentence", sentenceIndex: number|null, style: string, instruction: string, loading: boolean, error: string, candidates: Array, activeIdx: number }>
    openPolish: new Map(),
    // draftOverrides: Map<pid, string> (用于“填入编辑框微调”)
    draftOverrides: new Map(),
    focusedPid: null,
    selectedSentence: null, // { pid, side, idx }
    activeTermId: null,
    dynamicHighlight: null, // { pid, side: "src"|"tgt", word: string }
    popover: null,
    llmConfig: null,
    immersive: false,
    targetOnly: false,
    initialPid: "",
  };

  function readPosKey(slug, unit) {
    return `babel.readpos.${slug}.${unit}`;
  }

  function saveReadPos(pid) {
    if (!pid || !cmpState.slug || !cmpState.unit) return;
    try {
      localStorage.setItem(readPosKey(cmpState.slug, cmpState.unit), pid);
    } catch {
      // ignore storage errors
    }
  }

  function loadReadPos(slug, unit) {
    try {
      return localStorage.getItem(readPosKey(slug, unit)) || "";
    } catch {
      return "";
    }
  }

  // 未保存离开保护
  window.addEventListener("beforeunload", (event) => {
    if (cmpState.openRawEditors.size > 0 || cmpState.openDrawers.size > 0) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  function setStatus(message, tone = "") {
    const el = $("#cmp-status");
    if (!el) return;
    el.textContent = message;
    el.className = `note cmp-status ${tone}`.trim();
  }

  function alignModeBadge(data) {
    const mode = data?.align_mode || (data?.aligned ? "exact" : "approx");
    if (mode === "exact") {
      return `<span class="badge final" title="源文与译文段落数完全一致">逐段精确对齐</span>`;
    }
    if (mode === "manual") {
      return `<span class="badge final" title="已保存手动源文对齐微调，可随时点击右侧按钮重置">手动锁定对齐</span>`;
    }
    if (mode === "target_only") {
      return `<span class="badge draft" title="单文件源文项目，当前显示译文单栏编辑">译文编辑模式</span>`;
    }
    return `<span class="badge review" title="源文与译文存在拆段或合段，已按内容锚点与长度自动配对；悬停左栏可上下微调">智能容错对齐</span>`;
  }

  /**
   * 在纯文本片段中将命中的术语或动态匹配词包裹为可点击/高亮的 span
   */
  function decorateTextWithTerms(rawText, terms, side, dynamicWord) {
    if (!rawText) return "";
    const candidates = [];
    for (const t of terms || []) {
      const phrase = side === "src" ? (t.source_match || t.source) : t.target;
      if (!phrase || phrase.length < (side === "src" ? 2 : 1)) continue;
      candidates.push({ phrase, id: t.id, isTerm: true });
    }
    if (dynamicWord && dynamicWord.length >= 1) {
      candidates.push({ phrase: dynamicWord, id: "__dyn__", isTerm: false });
    }
    if (!candidates.length) {
      return side === "src" ? formatSourcePlain(rawText) : escapeHTML(rawText);
    }

    // 长词优先，避免短词切碎长词
    candidates.sort((a, b) => b.phrase.length - a.phrase.length);
    const seen = new Set();
    const parts = [];
    const lookup = new Map();
    for (const c of candidates) {
      const key = side === "src" ? c.phrase.toLowerCase() : c.phrase;
      if (seen.has(key)) continue;
      seen.add(key);
      lookup.set(key, c);
      if (side === "src" && /^[A-Za-z0-9]/.test(c.phrase)) {
        parts.push(`(?<![A-Za-z])${escapeRegExp(c.phrase)}(?:s|es|ed|ing|'s|’s)?(?![A-Za-z])`);
      } else {
        parts.push(escapeRegExp(c.phrase));
      }
    }
    if (!parts.length) {
      return side === "src" ? formatSourcePlain(rawText) : escapeHTML(rawText);
    }

    const rx = new RegExp(parts.join("|"), side === "src" ? "gi" : "g");
    let out = "";
    let last = 0;
    for (const match of rawText.matchAll(rx)) {
      const idx = match.index ?? 0;
      const word = match[0];
      if (idx > last) {
        const plain = rawText.slice(last, idx);
        out += side === "src" ? formatSourcePlain(plain) : escapeHTML(plain);
      }
      // 查找对应的候选词项
      let meta = lookup.get(side === "src" ? word.toLowerCase() : word);
      if (!meta && side === "src") {
        const wLow = word.toLowerCase();
        for (const [k, v] of lookup.entries()) {
          if (wLow.startsWith(k)) {
            meta = v;
            break;
          }
        }
      }
      if (meta && !meta.isTerm) {
        out += `<mark class="cmp-dyn-hit">${escapeHTML(word)}</mark>`;
      } else if (meta) {
        const activeCls = cmpState.activeTermId === meta.id ? " active" : "";
        out += `<span class="cmp-term${activeCls}" data-term-id="${escapeHTML(meta.id)}" data-side="${side}">${escapeHTML(word)}</span>`;
      } else {
        out += escapeHTML(word);
      }
      last = idx + word.length;
    }
    if (last < rawText.length) {
      const tail = rawText.slice(last);
      out += side === "src" ? formatSourcePlain(tail) : escapeHTML(tail);
    }
    return out;
  }

  function formatSourcePlain(value) {
    let html = escapeHTML(value);
    // 原文中的 [^12] 脚注角标
    html = html.replace(/\[\^([^\]]+)\]/g, (_, fnId) => {
      const fnBody = cmpState.data?.source_footnotes?.[fnId] || "";
      const tip = fnBody ? ` title="${escapeHTML(fnBody)}"` : "";
      return `<sup class="cmp-src-fn" data-src-fn="${escapeHTML(fnId)}"${tip}>[${escapeHTML(fnId)}]</sup>`;
    });
    html = html.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    return html;
  }

  function renderSourceSentences(paragraph) {
    const sentences = paragraph.source_sentences_display || paragraph.source_sentences || [];
    if (!sentences.length) {
      return `<span class="cmp-empty-src">（无对应源文段）</span>`;
    }
    const dyn = cmpState.dynamicHighlight?.pid === paragraph.id && cmpState.dynamicHighlight?.side === "src"
      ? cmpState.dynamicHighlight.word
      : "";
    return sentences.map((sentence, index) => {
      const inner = decorateTextWithTerms(sentence, paragraph.terms, "src", dyn);
      return `<span class="cmp-sent src" data-side="src" data-pid="${paragraph.id}" data-idx="${index}">${inner}</span>`;
    }).join(" ");
  }

  function renderTargetTokens(tokens, paragraph, sentenceIdx) {
    const dyn = cmpState.dynamicHighlight?.pid === paragraph.id && cmpState.dynamicHighlight?.side === "tgt"
      ? cmpState.dynamicHighlight.word
      : "";
    const drawer = cmpState.openDrawers.get(paragraph.id);

    return (tokens || []).map((tok) => {
      if (tok.type === "note") {
        const isOpen = Boolean(drawer && drawer.mode === "edit" && drawer.noteIndex === tok.note_index);
        const cls = tok.kind === "footnote" ? "fn" : "zhu";
        const active = isOpen ? " active" : "";
        const tip = tok.preview ? ` title="${escapeHTML(tok.preview)}（点击展开编辑）"` : ` title="点击在段落下方展开编辑"`;
        return `<button type="button" class="cmp-note-badge ${cls}${active}" data-note-badge="${paragraph.id}" data-note-idx="${tok.note_index}"${tip}>〔${escapeHTML(tok.label)}〕</button>`;
      }
      if (tok.type === "term_macro") {
        const inner = decorateTextWithTerms(tok.target, paragraph.terms, "tgt", dyn);
        return `<span class="cmp-term-macro">${inner}<small class="cmp-term-orig">（<em>${escapeHTML(tok.source)}</em>）</small></span>`;
      }
      if (tok.type === "todo") {
        return `<span class="cmp-todo-badge">TODO：${escapeHTML(tok.text)}</span>`;
      }
      if (tok.type === "emph") {
        return `<em>${decorateTextWithTerms(tok.text, paragraph.terms, "tgt", dyn)}</em>`;
      }
      if (tok.type === "bold") {
        return `<strong>${decorateTextWithTerms(tok.text, paragraph.terms, "tgt", dyn)}</strong>`;
      }
      if (tok.type === "code") {
        return `<code>${escapeHTML(tok.text)}</code>`;
      }
      return decorateTextWithTerms(tok.text || "", paragraph.terms, "tgt", dyn);
    }).join("");
  }

  function renderTargetSentences(paragraph) {
    const tokenSentences = paragraph.target_sentences_tokens;
    if (Array.isArray(tokenSentences) && tokenSentences.length) {
      return tokenSentences.map((tokens, index) => {
        const inner = renderTargetTokens(tokens, paragraph, index);
        return `<span class="cmp-sent tgt" data-side="tgt" data-pid="${paragraph.id}" data-idx="${index}">${inner}</span>`;
      }).join("");
    }
    const plain = paragraph.target_sentences_display || [];
    return plain.map((sentence, index) => `
      <span class="cmp-sent tgt" data-side="tgt" data-pid="${paragraph.id}" data-idx="${index}">${escapeHTML(sentence)}</span>`).join("");
  }

  function renderNoteDrawer(paragraph) {
    const drawer = cmpState.openDrawers.get(paragraph.id);
    if (!drawer) return "";

    const notes = paragraph.notes || [];
    const isInsert = drawer.mode === "insert";
    const currentNote = !isInsert && drawer.noteIndex !== null ? notes[drawer.noteIndex] : null;

    const tabsHtml = notes.map((n) => {
      const active = !isInsert && drawer.noteIndex === n.index ? " active" : "";
      const kindCls = n.kind === "footnote" ? "fn" : "zhu";
      return `<button type="button" class="cmp-drawer-tab ${kindCls}${active}" data-drawer-switch="${paragraph.id}" data-note-idx="${n.index}">〔${escapeHTML(n.label)}〕</button>`;
    }).join("");

    const insertTabActive = isInsert ? " active" : "";
    const titleInfo = isInsert
      ? `新增译者注 · 将插入到 ${drawer.anchor ? `“<strong>${escapeHTML(drawer.anchor)}</strong>”之后` : (drawer.sentenceIndex !== null ? `第 ${drawer.sentenceIndex + 1} 句末尾` : "本段末尾")}`
      : `编辑 〔${escapeHTML(currentNote?.label || "注释")}〕${currentNote?.anchor ? ` · 挂靠于“<strong>${escapeHTML(currentNote.anchor)}</strong>”` : ""}`;

    const sents = paragraph.target_sentences_display || [];
    const sentOptions = sents.map((s, idx) => {
      const short = s.length > 22 ? s.slice(0, 22) + "…" : s;
      const sel = drawer.sentenceIndex === idx ? " selected" : "";
      return `<option value="${idx}"${sel}>第 ${idx + 1} 句末（${escapeHTML(short)}）</option>`;
    }).join("");

    const anchorChips = isInsert
      ? [...new Set((paragraph.terms || []).map((t) => t.target).filter(Boolean))].slice(0, 8)
      : [];
    const chipsHtml = anchorChips.length
      ? `<div class="cmp-anchor-chips"><span class="meta-text">点选挂靠词：</span>${anchorChips.map((w) =>
          `<button type="button" class="cmp-chip${drawer.anchor === w ? " active" : ""}" data-drawer-chip="${paragraph.id}" data-chip-word="${escapeHTML(w)}">${escapeHTML(w)}</button>`
        ).join("")}</div>`
      : "";

    return `
      <div class="cmp-note-drawer" data-drawer="${paragraph.id}">
        <div class="cmp-drawer-bar">
          <div class="cmp-drawer-tabs">
            ${tabsHtml}
            <button type="button" class="cmp-drawer-tab add${insertTabActive}" data-drawer-add="${paragraph.id}">+ 新增译注</button>
          </div>
          <button type="button" class="btn btn-small" data-drawer-close="${paragraph.id}">收起</button>
        </div>
        <div class="cmp-drawer-meta">${titleInfo}</div>
        ${chipsHtml}
        ${isInsert ? `
          <div class="cmp-drawer-pos">
            <label>挂靠词（选填，优先插在该词后）
              <input type="text" data-drawer-anchor="${paragraph.id}" value="${escapeHTML(drawer.anchor || "")}" placeholder="如：杜罗彻（留空则按句末位置插入）">
            </label>
            <label>备用句末位置
              <select data-drawer-sent="${paragraph.id}">
                <option value="">本段末尾</option>
                ${sentOptions}
              </select>
            </label>
          </div>
        ` : ""}
        <textarea class="cmp-drawer-input" data-drawer-input="${paragraph.id}" rows="3" placeholder="输入注释正文（无需填写 \\zhu{}，保存时自动封装为 LaTeX 宏）">${escapeHTML(drawer.draft)}</textarea>
        <div class="cmp-drawer-actions">
          <button type="button" class="btn btn-small primary" data-drawer-save="${paragraph.id}">${isInsert ? "确认插入译注" : "保存注释修改"}</button>
          ${!isInsert && currentNote ? `<button type="button" class="btn btn-small danger" data-drawer-delete="${paragraph.id}" data-note-idx="${currentNote.index}">删除此注</button>` : ""}
          <button type="button" class="btn btn-small" data-drawer-close="${paragraph.id}">取消</button>
          <span class="note">Ctrl+Enter 保存 · Esc 收起</span>
        </div>
      </div>`;
  }

  function paragraphMatchesFilter(paragraph) {
    if (cmpState.filter === "issues" && !(paragraph.issues && paragraph.issues.length)) return false;
    if (cmpState.filter === "modified" && !paragraph.modified) return false;
    if (cmpState.filter === "notes" && !(paragraph.notes && paragraph.notes.length)) return false;
    if (cmpState.filter === "terms" && !(paragraph.terms && paragraph.terms.length)) return false;
    if (cmpState.filter === "mismatch") {
      const mm = (paragraph.source_sentences || []).length !== (paragraph.target_sentences || []).length
        || (paragraph.source_indices || []).length !== 1;
      if (!mm) return false;
    }
    if (cmpState.filter === "todo" && !/todo/i.test(paragraph.target || "")) return false;

    const q = cmpState.query.trim().toLowerCase();
    if (q) {
      const hay = [
        paragraph.source || "",
        paragraph.target_display || "",
        ...(paragraph.notes || []).map((n) => n.content_display || n.content || ""),
        ...(paragraph.issues || []).map((x) => `${x.code} ${x.message}`),
      ].join("\n").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function renderParagraphIssues(paragraph) {
    const issues = paragraph.issues || [];
    if (!issues.length) return "";
    return `
      <div class="cmp-issues">
        ${issues.map((item) => {
          const sevCls = item.severity === "ERROR" ? "err" : (item.severity === "WARN" ? "warn" : "info");
          return `<button type="button" class="cmp-issue-pill ${sevCls}" data-edit="${paragraph.id}" title="点击直接编辑本段修复"><strong>${escapeHTML(item.code)}</strong> ${escapeHTML(item.message)}</button>`;
        }).join("")}
      </div>`;
  }

  function renderDiffBox(paragraph) {
    if (!paragraph.modified || !cmpState.openDiffs.has(paragraph.id)) return "";
    return `
      <div class="cmp-diff-box" data-diff-box="${paragraph.id}">
        <div class="cmp-diff-head">
          <span>编辑前备份快照对比</span>
          <div class="cmp-diff-actions">
            <button type="button" class="btn btn-small danger" data-revert="${paragraph.id}">一键还原此段</button>
            <button type="button" class="btn btn-small" data-diff-toggle="${paragraph.id}">收起</button>
          </div>
        </div>
        <div class="cmp-diff-grid">
          <div class="cmp-diff-col old"><small>修改前</small><pre>${escapeHTML(paragraph.original_target || "")}</pre></div>
          <div class="cmp-diff-col new"><small>当前版本</small><pre>${escapeHTML(paragraph.target || "")}</pre></div>
        </div>
      </div>`;
  }

  const POLISH_STYLES = [
    { id: "natural", label: "自然地道" },
    { id: "colloquial", label: "更口语鲜活" },
    { id: "concise", label: "更紧凑凝练" },
    { id: "preserve_rhythm", label: "保留长句节奏" },
  ];

  function renderPolishDrawer(paragraph) {
    const st = cmpState.openPolish.get(paragraph.id);
    if (!st) return "";

    const targetSents = paragraph.target_sentences || [];
    const displaySents = paragraph.target_sentences_display || targetSents;
    const scopeOptions = [
      `<option value="paragraph"${st.scope === "paragraph" ? " selected" : ""}>润色整段</option>`,
      ...displaySents.map((s, idx) => {
        const short = s.length > 20 ? s.slice(0, 20) + "…" : s;
        const sel = st.scope === "sentence" && st.sentenceIndex === idx ? " selected" : "";
        return `<option value="sent:${idx}"${sel}>仅重译第 ${idx + 1} 句（${escapeHTML(short)}）</option>`;
      }),
    ].join("");

    const stylePills = POLISH_STYLES.map((item) =>
      `<button type="button" class="cmp-chip${st.style === item.id ? " active" : ""}" data-polish-style="${paragraph.id}" data-style-id="${item.id}">${escapeHTML(item.label)}</button>`
    ).join("");

    const origPreview = st.scope === "sentence" && st.sentenceIndex !== null
      ? (targetSents[st.sentenceIndex] || "")
      : (paragraph.target || "");

    const curCand = st.candidates.length ? st.candidates[st.activeIdx] : null;
    const navHtml = st.candidates.length > 1
      ? `<span class="cmp-cand-nav">
           <button type="button" class="btn btn-small" data-polish-prev="${paragraph.id}"${st.activeIdx <= 0 ? " disabled" : ""}>‹</button>
           <span>版本 ${st.activeIdx + 1} / ${st.candidates.length}</span>
           <button type="button" class="btn btn-small" data-polish-next="${paragraph.id}"${st.activeIdx >= st.candidates.length - 1 ? " disabled" : ""}>›</button>
         </span>`
      : "";

    let resultHtml = "";
    if (st.loading) {
      resultHtml = `<div class="cmp-ai-card loading">正在对照原文生成润色建议…</div>`;
    } else if (st.error) {
      const needCfg = /API Key|配置|401/i.test(st.error);
      resultHtml = `
        <div class="cmp-ai-card error">
          <div>${escapeHTML(st.error)}</div>
          ${needCfg ? `<button type="button" class="btn btn-small" data-polish-open-cfg>去配置 AI 接口</button>` : ""}
        </div>`;
    } else if (curCand) {
      resultHtml = `
        <div class="cmp-diff-grid">
          <div class="cmp-diff-col old"><small>当前译文（${st.scope === "sentence" ? `第 ${(st.sentenceIndex ?? 0) + 1} 句` : "整段"}）</small><pre>${escapeHTML(origPreview)}</pre></div>
          <div class="cmp-diff-col new"><small>✦ AI 润色稿（${escapeHTML(curCand.model || "")}）</small><pre>${escapeHTML(curCand.polished)}</pre></div>
        </div>
        ${curCand.reason ? `<div class="cmp-polish-reason">修改说明：${escapeHTML(curCand.reason)}</div>` : ""}
        <div class="cmp-drawer-actions">
          <button type="button" class="btn btn-small primary" data-polish-apply="${paragraph.id}">✓ 采纳并保存</button>
          <button type="button" class="btn btn-small" data-polish-to-edit="${paragraph.id}">✎ 填入编辑框微调</button>
          <button type="button" class="btn btn-small ai" data-polish-run="${paragraph.id}">↻ 不满意，重新生成</button>
          ${navHtml}
        </div>`;
    } else {
      resultHtml = `
        <div class="cmp-drawer-actions">
          <button type="button" class="btn btn-small primary" data-polish-run="${paragraph.id}">✦ 生成润色稿</button>
        </div>`;
    }

    return `
      <div class="cmp-polish-drawer" data-polish-drawer="${paragraph.id}">
        <div class="cmp-drawer-bar">
          <div class="cmp-polish-title"><strong>✦ AI 整段 / 单句润色与重新生成</strong></div>
          <button type="button" class="btn btn-small" data-polish-close="${paragraph.id}">收起</button>
        </div>
        <div class="cmp-polish-controls">
          <label>范围
            <select data-polish-scope="${paragraph.id}">${scopeOptions}</select>
          </label>
          <label class="cmp-polish-inst">附加要求（选填）
            <input type="text" data-polish-inst="${paragraph.id}" value="${escapeHTML(st.instruction || "")}" placeholder="如：对白更自然、把后半句拆短、语气更冷峻…">
          </label>
        </div>
        <div class="cmp-anchor-chips">
          <span class="meta-text">风格：</span>
          ${stylePills}
        </div>
        ${resultHtml}
      </div>`;
  }

  function renderCompareRow(paragraph) {
    const num = Number(paragraph.id.slice(1));
    const mismatch = (paragraph.source_sentences || []).length > 0
      && (paragraph.source_sentences || []).length !== (paragraph.target_sentences || []).length;
    const srcSpanInfo = (paragraph.source_indices || []).length > 1
      ? `<div class="cmp-src-tag" title="对应源文第 ${paragraph.source_indices.join(", ")} 段">源 #${paragraph.source_indices[0]}–${paragraph.source_indices[paragraph.source_indices.length - 1]}</div>`
      : ((paragraph.source_indices || []).length === 0 && cmpState.data?.align_mode !== "target_only"
        ? `<div class="cmp-src-tag">译文独立段</div>`
        : "");
    const isRawEdit = cmpState.openRawEditors.has(paragraph.id);
    const notesCount = (paragraph.notes || []).length;
    const focusedCls = cmpState.focusedPid === paragraph.id ? " focused" : "";
    const editorInitial = cmpState.draftOverrides.has(paragraph.id)
      ? cmpState.draftOverrides.get(paragraph.id)
      : paragraph.target;

    const targetBody = isRawEdit
      ? `
        <textarea class="cmp-editor" data-editor="${paragraph.id}" spellcheck="false">${escapeHTML(editorInitial)}</textarea>
        <div class="cmp-edit-actions">
          <button class="btn btn-small primary" type="button" data-save="${paragraph.id}">保存段落</button>
          <button class="btn btn-small" type="button" data-save-split="${paragraph.id}" title="如果正文里敲了空行，按空行拆分为多段保存">按空行拆段保存</button>
          <button class="btn btn-small" type="button" data-merge-next="${paragraph.id}" title="将本段与下一段合并为一段">合并下一段</button>
          <button class="btn btn-small" type="button" data-cancel="${paragraph.id}">取消</button>
          <span class="note">Ctrl+Enter 保存</span>
        </div>`
      : renderTargetSentences(paragraph);

    const totalParas = (cmpState.data?.paragraphs || []).length;
    const alignMode = cmpState.data?.align_mode || (cmpState.data?.aligned ? "exact" : "approx");
    const canAdjustAlign = (alignMode === "approx" || alignMode === "manual") && (paragraph.source_indices || []).length > 0;
    const srcActionsHtml = canAdjustAlign
      ? `<div class="cmp-src-actions">
          ${num > 1 ? `<button class="btn btn-small" type="button" data-align-move="move_up" data-pid="${paragraph.id}" title="将本段首条源文移归上一段">↑ 归上段</button>` : ""}
          ${num < totalParas ? `<button class="btn btn-small" type="button" data-align-move="move_down" data-pid="${paragraph.id}" title="将本段末条源文移归下一段">↓ 归下段</button>` : ""}
        </div>`
      : "";

    return `
      <section class="cmp-row${cmpState.openDrawers.has(paragraph.id) || cmpState.openPolish.has(paragraph.id) ? " has-drawer" : ""}${focusedCls}" id="row-${paragraph.id}" data-pid="${paragraph.id}">
        <div class="cmp-num">
          <span>${num}</span>
          ${paragraph.modified ? `<div class="cmp-mod-tag" title="本段已修改（相对 notes/archive 备份）">已改</div>` : ""}
          ${srcSpanInfo}
        </div>
        <div class="cmp-cell cmp-src">
          <div class="cmp-src-body">${renderSourceSentences(paragraph)}</div>
          ${srcActionsHtml}
        </div>
        <div class="cmp-cell cmp-tgt">
          <div class="cmp-text" data-text="${paragraph.id}">${targetBody}</div>
          ${renderParagraphIssues(paragraph)}
          <div class="cmp-tgt-foot">
            ${mismatch ? `<span class="cmp-flag" title="中英句数不一致，句级对应按加权算法生成">比例对齐</span>` : ""}
            <div class="cmp-actions">
              <button class="btn btn-small ai" type="button" data-polish-open="${paragraph.id}" title="整段或单句 AI 润色与重新生成（快捷键 R）">✦ AI 润色</button>
              ${paragraph.modified ? `<button class="btn btn-small" type="button" data-diff-toggle="${paragraph.id}" title="对比修改前快照或一键还原">对比/还原</button>` : ""}
              <button class="btn btn-small" type="button" data-add-note="${paragraph.id}" title="在本段下方展开面板插入译者注">+ 译注${notesCount ? ` (${notesCount})` : ""}</button>
              <button class="btn btn-small" type="button" data-edit="${paragraph.id}" title="编辑本段原始 LaTeX 文本、拆段或合段">编辑正文</button>
            </div>
          </div>
        </div>
        ${renderDiffBox(paragraph)}
        ${renderPolishDrawer(paragraph)}
        ${renderNoteDrawer(paragraph)}
      </section>`;
  }

  function refreshSingleRow(pid) {
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    const existing = document.getElementById(`row-${pid}`);
    if (!paragraph || !existing) return;
    const tpl = document.createElement("template");
    tpl.innerHTML = renderCompareRow(paragraph).trim();
    const nextNode = tpl.content.firstElementChild;
    existing.replaceWith(nextNode);
  }

  function refreshHeaderStats() {
    const stats = cmpState.data?.stats || {};
    const sub = $("#cmp-head-stats");
    if (sub) {
      const issuePart = stats.issues ? ` · 质检提示 ${fmtInt(stats.issues)} 处` : " · 质检 0 问题";
      sub.textContent = `${cmpState.project.title} · ${fmtInt(stats.paragraphs)} 段 · ${fmtInt(stats.notes || 0)} 条注释 · ${fmtInt(stats.target_cjk)} 字${issuePart}`;
    }
    const filterSel = $("#cmp-filter");
    if (filterSel) {
      const optIssues = filterSel.querySelector('option[value="issues"]');
      if (optIssues) optIssues.textContent = `含质检问题（${stats.issue_paragraphs || 0} 段）`;
      const optMod = filterSel.querySelector('option[value="modified"]');
      if (optMod) optMod.textContent = `本次已修改（${stats.modified_paragraphs || 0} 段）`;
    }
  }

  function renderBodyRows() {
    const body = $("#compare-body");
    if (!body || !cmpState.data) return;
    const visible = (cmpState.data.paragraphs || []).filter(paragraphMatchesFilter);
    const countEl = $("#cmp-filter-count");
    if (countEl) {
      countEl.textContent = `${visible.length} / ${(cmpState.data.paragraphs || []).length} 段`;
    }
    if (!visible.length) {
      body.innerHTML = `<div class="empty-state">没有符合筛选条件的段落</div>`;
      return;
    }
    body.innerHTML = visible.map(renderCompareRow).join("");
  }

  function closePopover() {
    if (cmpState.popover) {
      cmpState.popover.remove();
      cmpState.popover = null;
    }
  }

  function clearDynamicHighlight() {
    const prev = cmpState.dynamicHighlight;
    cmpState.dynamicHighlight = null;
    if (prev?.pid) {
      refreshSingleRow(prev.pid);
    }
  }

  function clearSentenceSelection() {
    cmpState.selectedSentence = null;
    $$("#compare-body .cmp-sent.hl, #compare-body .cmp-sent.active").forEach((el) => {
      el.classList.remove("hl", "active");
    });
  }

  function highlightSentencePair(pid, side, sentIdx) {
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    const row = document.getElementById(`row-${pid}`);
    if (!paragraph || !row) return { targetSentIdx: null, sourceSentIdx: null };

    $$("#compare-body .cmp-sent.hl, #compare-body .cmp-sent.active").forEach((el) => el.classList.remove("hl", "active"));
    const clicked = row.querySelector(`.cmp-sent.${side}[data-idx="${sentIdx}"]`);
    if (clicked) clicked.classList.add("active");

    const sourceIndexes = new Set();
    const targetIndexes = new Set();
    const map = paragraph.sentence_map || [];
    if (side === "tgt") {
      targetIndexes.add(sentIdx);
      map.filter(([t]) => t === sentIdx).forEach(([, s]) => sourceIndexes.add(s));
      if (!sourceIndexes.size) (paragraph.source_sentences || []).forEach((_, i) => sourceIndexes.add(i));
    } else {
      sourceIndexes.add(sentIdx);
      map.filter(([, s]) => s === sentIdx).forEach(([t]) => targetIndexes.add(t));
      if (!targetIndexes.size) (paragraph.target_sentences || []).forEach((_, i) => targetIndexes.add(i));
    }

    $$(".cmp-sent.src", row).forEach((el) => {
      if (sourceIndexes.has(Number(el.dataset.idx))) el.classList.add("hl");
    });
    $$(".cmp-sent.tgt", row).forEach((el) => {
      if (targetIndexes.has(Number(el.dataset.idx))) el.classList.add("hl");
    });

    const firstTarget = targetIndexes.size ? [...targetIndexes][0] : null;
    const firstSource = sourceIndexes.size ? [...sourceIndexes][0] : null;
    return { targetSentIdx: firstTarget, sourceSentIdx: firstSource };
  }

  function highlightTermAcrossRow(pid, termId) {
    cmpState.activeTermId = termId;
    $$(".cmp-term.active").forEach((el) => el.classList.remove("active"));
    const row = document.getElementById(`row-${pid}`);
    if (!row) return;
    $$(`.cmp-term[data-term-id="${CSS.escape(termId)}"]`, row).forEach((el) => {
      el.classList.add("active");
    });
  }

  function positionPopover(card, anchorRect) {
    document.body.appendChild(card);
    const rect = card.getBoundingClientRect();
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    let left = anchorRect.left + scrollX;
    let top = anchorRect.bottom + scrollY + 8;
    if (left + rect.width > scrollX + window.innerWidth - 16) {
      left = Math.max(16, scrollX + window.innerWidth - rect.width - 16);
    }
    if (anchorRect.bottom + rect.height + 24 > window.innerHeight && anchorRect.top > rect.height + 20) {
      top = anchorRect.top + scrollY - rect.height - 8;
    }
    card.style.left = `${Math.max(12, left)}px`;
    card.style.top = `${Math.max(12, top)}px`;
  }

  function openNoteDrawerForInsert(pid, { anchor = "", sentenceIndex = null, draft = "" } = {}) {
    cmpState.openDrawers.set(pid, {
      mode: "insert",
      noteIndex: null,
      anchor,
      sentenceIndex,
      draft,
      kind: "zhu",
    });
    closePopover();
    refreshSingleRow(pid);
    const input = document.querySelector(`textarea[data-drawer-input="${pid}"]`);
    if (input) {
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
  }

  function toggleExistingNoteDrawer(pid, noteIndex) {
    const existing = cmpState.openDrawers.get(pid);
    if (existing && existing.mode === "edit" && existing.noteIndex === noteIndex) {
      cmpState.openDrawers.delete(pid);
      refreshSingleRow(pid);
      return;
    }
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    const note = paragraph?.notes?.[noteIndex];
    if (!note) return;
    cmpState.openDrawers.set(pid, {
      mode: "edit",
      noteIndex,
      anchor: note.anchor || "",
      sentenceIndex: null,
      draft: note.content || "",
      kind: note.kind || "zhu",
    });
    refreshSingleRow(pid);
    const input = document.querySelector(`textarea[data-drawer-input="${pid}"]`);
    input?.focus();
  }

  /**
   * 弹出划词/术语查询与一键插注卡片
   */
  async function showSelectionLookupPopover({ query, pid, side, sentenceIdx, anchorRect, prematchedTerm = null }) {
    closePopover();
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    if (!paragraph) return;

    const { targetSentIdx } = highlightSentencePair(pid, side, sentenceIdx);

    const card = document.createElement("div");
    card.className = "cmp-popover";
    card.innerHTML = `
      <div class="cmp-pop-head">
        <div>
          <span class="cmp-pop-kicker">${side === "src" ? "原文选中词" : "译文选中词"}</span>
          <strong class="cmp-pop-word">${escapeHTML(query)}</strong>
        </div>
        <button type="button" class="icon-btn" data-pop-close aria-label="关闭">×</button>
      </div>
      <div class="cmp-pop-body"><span class="meta-text">正在检索术语表与全书语料…</span></div>`;
    cmpState.popover = card;
    positionPopover(card, anchorRect);

    card.querySelector("[data-pop-close]")?.addEventListener("click", () => {
      closePopover();
    });

    let lookup = null;
    try {
      const url = `/api/lookup?project=${encodeURIComponent(cmpState.slug)}&unit=${encodeURIComponent(cmpState.unit)}&q=${encodeURIComponent(query)}`;
      const resp = await fetch(url, { cache: "no-store" });
      if (resp.ok) lookup = await resp.json();
    } catch {
      lookup = null;
    }
    if (cmpState.popover !== card) return; // 已被关闭或被新划词取代

    // 确定另一侧对应的目标词，并在该段另一侧实时高亮它！
    let counterpart = prematchedTerm
      ? (side === "src" ? prematchedTerm.target : (prematchedTerm.source_match || prematchedTerm.source))
      : "";
    if (!counterpart && lookup) {
      if (side === "src") {
        // 优先取在当前段译文中实际出现的候选译名
        const candidates = [
          lookup.primary_target,
          ...(lookup.discovered_targets || []),
          ...(lookup.glossary || []).map((g) => g.target),
        ].filter(Boolean);
        counterpart = candidates.find((c) => (paragraph.target_display || "").includes(c)) || candidates[0] || "";
      } else {
        const candidates = (lookup.glossary || []).flatMap((g) => [g.source, ...(g.variants || [])]).filter(Boolean);
        counterpart = candidates.find((c) => (paragraph.source || "").toLowerCase().includes(c.toLowerCase())) || candidates[0] || "";
      }
    }

    if (counterpart) {
      const otherSide = side === "src" ? "tgt" : "src";
      const otherText = otherSide === "tgt" ? (paragraph.target_display || "") : (paragraph.source || "");
      if (otherText.toLowerCase().includes(counterpart.toLowerCase())) {
        cmpState.dynamicHighlight = { pid, side: otherSide, word: counterpart };
        refreshSingleRow(pid);
        highlightSentencePair(pid, side, sentenceIdx);
      }
    }

    const glossaryHits = lookup?.glossary || (prematchedTerm ? [prematchedTerm] : []);
    const concordance = (lookup?.concordance || []).slice(0, 3);
    const anchorInTarget = side === "tgt"
      ? query
      : (counterpart && (paragraph.target_display || "").includes(counterpart) ? counterpart : "");
    const suggestedDraft = lookup?.suggested_note
      || (prematchedTerm?.notes ? `${prematchedTerm.target}（${prematchedTerm.source}），${prematchedTerm.notes}` : (side === "src" ? `原文作 ${query}，` : ""));

    const glossaryHtml = glossaryHits.length
      ? `<div class="cmp-pop-section">
          <div class="cmp-pop-title">项目术语表匹配</div>
          ${glossaryHits.slice(0, 3).map((g) => `
            <div class="cmp-pop-term">
              <div>
                <strong>${escapeHTML(g.source)}</strong> → <strong class="cmp-pop-tgt">${escapeHTML(g.target)}</strong>
                <span class="badge ${g.status === "final" ? "final" : "draft"}">${escapeHTML(g.category)} · ${escapeHTML(g.status)}</span>
              </div>
              ${g.notes ? `<div class="cmp-pop-note">${escapeHTML(g.notes)}</div>` : ""}
              ${g.forbidden ? `<div class="cmp-pop-forbid">禁用：${escapeHTML(g.forbidden)}</div>` : ""}
            </div>`).join("")}
        </div>`
      : `<div class="cmp-pop-section"><div class="meta-text">未在 glossary/terms.csv 中登记${counterpart ? ` · 语料发现对应词：<strong>${escapeHTML(counterpart)}</strong>` : ""}</div></div>`;

    const concHtml = concordance.length
      ? `<div class="cmp-pop-section">
          <div class="cmp-pop-title">本书平行语料（${concordance.length} 条）</div>
          ${concordance.map((c) => `
            <div class="cmp-pop-conc">
              <small>${escapeHTML(c.unit)} · ${escapeHTML(c.paragraph_id)}</small>
              <div class="en">${escapeHTML(c.source)}</div>
              <div class="zh">${escapeHTML(c.target)}</div>
            </div>`).join("")}
        </div>`
      : "";

    const dictUrl = /^[A-Za-z\s'-]+$/.test(query)
      ? `https://www.merriam-webster.com/dictionary/${encodeURIComponent(query.trim())}`
      : `https://dict.youdao.com/result?word=${encodeURIComponent(query.trim())}&lang=en`;

    const bodyEl = card.querySelector(".cmp-pop-body");
    bodyEl.innerHTML = `
      ${counterpart ? `<div class="cmp-pop-match">已定位对应词：<strong>${escapeHTML(counterpart)}</strong></div>` : ""}
      <div class="cmp-pop-ai" data-pop-ai></div>
      ${glossaryHtml}
      ${concHtml}
      <details class="cmp-pop-addterm">
        <summary>顺手登记/更新到术语表</summary>
        <div class="cmp-pop-termform">
          <input type="text" data-term-src placeholder="原文术语" value="${escapeHTML(side === "src" ? query : (counterpart || ""))}">
          <input type="text" data-term-tgt placeholder="中文定名" value="${escapeHTML(side === "tgt" ? query : (counterpart || ""))}">
          <select data-term-cat>
            <option value="术语">术语</option>
            <option value="人名">人名</option>
            <option value="地名">地名</option>
            <option value="机构">机构</option>
            <option value="作品">作品</option>
            <option value="其他">其他</option>
          </select>
          <button type="button" class="btn btn-small" data-term-save>存入</button>
        </div>
      </details>
      <div class="cmp-pop-actions">
        <div class="cmp-pop-btn-group">
          <button type="button" class="btn btn-small ai" data-pop-ai-run>✦ AI 划词直译</button>
          <button type="button" class="btn btn-small primary" data-pop-insert>+ 插入译注</button>
        </div>
        <a class="btn btn-small" href="${dictUrl}" target="_blank" rel="noopener">词典 ↗</a>
      </div>`;

    // 重新校准位置，防止内容撑开后越出视口
    positionPopover(card, anchorRect);

    const runAiTranslate = async () => {
      const aiBox = bodyEl.querySelector("[data-pop-ai]");
      const aiBtn = bodyEl.querySelector("[data-pop-ai-run]");
      if (!aiBox) return;
      if (aiBtn) aiBtn.disabled = true;
      aiBox.innerHTML = `<div class="cmp-ai-card loading">正在调用大模型分析语境直译…</div>`;
      positionPopover(card, anchorRect);

      try {
        const resp = await fetch("/api/llm-translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project: cmpState.slug,
            unit: cmpState.unit,
            id: pid,
            selection: query,
            side,
            source_context: paragraph.source || "",
            target_context: paragraph.target_display || "",
          }),
        });
        const res = await resp.json();
        if (cmpState.popover !== card) return;
        if (!resp.ok) {
          const needCfg = resp.status === 400 || /API Key|配置|401/i.test(res.error || "");
          aiBox.innerHTML = `
            <div class="cmp-ai-card error">
              <div>${escapeHTML(res.error || `请求失败 (${resp.status})`)}</div>
              ${needCfg ? `<button type="button" class="btn btn-small" data-open-llm-cfg>去配置 AI 接口</button>` : ""}
            </div>`;
          aiBox.querySelector("[data-open-llm-cfg]")?.addEventListener("click", () => {
            closePopover();
            openLlmConfigModal();
          });
          positionPopover(card, anchorRect);
          return;
        }

        // 若 AI 精准找出了译文段中的对应词，实时在另一侧高亮！
        const aiCounterpart = res.counterpart_in_target || "";
        if (side === "src" && aiCounterpart && (paragraph.target_display || "").includes(aiCounterpart)) {
          cmpState.dynamicHighlight = { pid, side: "tgt", word: aiCounterpart };
          refreshSingleRow(pid);
          highlightSentencePair(pid, side, sentenceIdx);
        }

        const altsHtml = (res.alternatives || []).length
          ? `<div class="cmp-ai-alts">备选：${res.alternatives.map((a) => `<span>${escapeHTML(a)}</span>`).join("")}</div>`
          : "";
        const draftHtml = res.note_draft
          ? `<div class="cmp-ai-draft">译注草稿：${escapeHTML(res.note_draft)}</div>`
          : "";

        aiBox.innerHTML = `
          <div class="cmp-ai-card">
            <div class="cmp-ai-head">
              <span class="cmp-ai-label">✦ AI 语境直译</span>
              <small>${escapeHTML(res.model || "")}</small>
            </div>
            <div class="cmp-ai-trans">${escapeHTML(res.translation || "（未返回直译）")}</div>
            ${res.meaning ? `<div class="cmp-ai-meaning">${escapeHTML(res.meaning)}</div>` : ""}
            ${altsHtml}
            ${draftHtml}
            <div class="cmp-ai-ops">
              ${res.note_draft ? `<button type="button" class="btn btn-small primary" data-ai-use-note>用此草稿插译注</button>` : ""}
              ${res.translation ? `<button type="button" class="btn btn-small" data-ai-fill-term>填入术语表</button>` : ""}
            </div>
          </div>`;
        positionPopover(card, anchorRect);

        aiBox.querySelector("[data-ai-use-note]")?.addEventListener("click", () => {
          const finalAnchor = (aiCounterpart && (paragraph.target_display || "").includes(aiCounterpart))
            ? aiCounterpart
            : anchorInTarget;
          openNoteDrawerForInsert(pid, {
            anchor: finalAnchor,
            sentenceIndex: targetSentIdx,
            draft: res.note_draft,
          });
        });

        aiBox.querySelector("[data-ai-fill-term]")?.addEventListener("click", () => {
          const details = bodyEl.querySelector(".cmp-pop-addterm");
          if (details) details.open = true;
          const srcInput = bodyEl.querySelector("[data-term-src]");
          const tgtInput = bodyEl.querySelector("[data-term-tgt]");
          if (side === "src") {
            if (srcInput) srcInput.value = query;
            if (tgtInput) tgtInput.value = res.translation;
          } else {
            if (tgtInput) tgtInput.value = query;
            if (srcInput && res.translation) srcInput.value = res.translation;
          }
          positionPopover(card, anchorRect);
        });
      } catch (err) {
        if (cmpState.popover !== card) return;
        aiBox.innerHTML = `<div class="cmp-ai-card error">请求失败：${escapeHTML(err.message)}</div>`;
        positionPopover(card, anchorRect);
      } finally {
        if (aiBtn) aiBtn.disabled = false;
      }
    };

    bodyEl.querySelector("[data-pop-ai-run]")?.addEventListener("click", runAiTranslate);

    if (cmpState.llmConfig?.ready && cmpState.llmConfig?.auto_translate) {
      runAiTranslate();
    }

    bodyEl.querySelector("[data-pop-insert]")?.addEventListener("click", () => {
      openNoteDrawerForInsert(pid, {
        anchor: anchorInTarget,
        sentenceIndex: targetSentIdx,
        draft: suggestedDraft,
      });
    });

    bodyEl.querySelector("[data-term-save]")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      const srcVal = bodyEl.querySelector("[data-term-src]").value.trim();
      const tgtVal = bodyEl.querySelector("[data-term-tgt]").value.trim();
      const catVal = bodyEl.querySelector("[data-term-cat]").value;
      if (!srcVal || !tgtVal) {
        setStatus("术语原文与中文定名均不能为空", "error");
        return;
      }
      btn.disabled = true;
      try {
        const resp = await fetch("/api/term", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project: cmpState.slug,
            source: srcVal,
            target: tgtVal,
            category: catVal,
            status: "final",
            first_seen: cmpState.unit,
          }),
        });
        const res = await resp.json();
        if (!resp.ok) throw new Error(res.error || `${resp.status}`);
        // 重新拉取本章对齐，使新术语立刻双向高亮
        const fresh = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
        cmpState.data = fresh;
        refreshSingleRow(pid);
        closePopover();
        setStatus(`已存入术语表：${srcVal} → ${tgtVal}`, "ok");
      } catch (err) {
        setStatus(`存入术语失败：${err.message}`, "error");
        btn.disabled = false;
      }
    });
  }

  function compareUrl(slug, unit) {
    return `/api/alignment?project=${encodeURIComponent(slug)}&unit=${encodeURIComponent(unit)}`;
  }

  async function submitDrawerNote(pid) {
    const drawer = cmpState.openDrawers.get(pid);
    if (!drawer) return;
    const input = document.querySelector(`textarea[data-drawer-input="${pid}"]`);
    const anchorInput = document.querySelector(`input[data-drawer-anchor="${pid}"]`);
    const sentSelect = document.querySelector(`select[data-drawer-sent="${pid}"]`);
    if (!input) return;

    const content = input.value.trim();
    if (!content) {
      setStatus("注释内容不能为空", "error");
      input.focus();
      return;
    }

    const payload = {
      project: cmpState.slug,
      unit: cmpState.unit,
      id: pid,
      action: drawer.mode === "insert" ? "insert" : "update",
      note_index: drawer.mode === "edit" ? drawer.noteIndex : null,
      content,
      anchor: anchorInput ? anchorInput.value.trim() : (drawer.anchor || ""),
      sentence_index: sentSelect && sentSelect.value !== "" ? Number(sentSelect.value) : drawer.sentenceIndex,
      kind: drawer.kind || "zhu",
    };

    setStatus(`正在保存 ${pid} 的注释…`, "busy");
    try {
      const resp = await fetch("/api/note", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);

      // 更新整个章节的注释序号可能顺延，拉取最新对齐数据并仅重绘当前视口或单行
      const fresh = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      cmpState.data = fresh;
      cmpState.openDrawers.delete(pid);
      renderBodyRows();
      refreshHeaderStats();
      setStatus(drawer.mode === "insert" ? `已在 ${pid} 插入译注，并以行内徽章呈现。` : `已更新 ${pid} 的注释。`, "ok");
    } catch (err) {
      setStatus(`保存注释失败：${err.message}`, "error");
    }
  }

  async function deleteDrawerNote(pid, noteIndex) {
    if (!confirm("确定删除这条注释吗？（写入前会自动保留备份）")) return;
    setStatus(`正在删除 ${pid} 的注释…`, "busy");
    try {
      const resp = await fetch("/api/note", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: cmpState.slug,
          unit: cmpState.unit,
          id: pid,
          action: "delete",
          note_index: noteIndex,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      const fresh = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      cmpState.data = fresh;
      cmpState.openDrawers.delete(pid);
      renderBodyRows();
      refreshHeaderStats();
      setStatus(`已删除 ${pid} 中的注释。`, "ok");
    } catch (err) {
      setStatus(`删除失败：${err.message}`, "error");
    }
  }

  async function saveRawParagraph(pid, allowSplit = false) {
    const textarea = document.querySelector(`textarea[data-editor="${pid}"]`);
    if (!textarea) return;
    setStatus(allowSplit ? `正在拆分并保存 ${pid}…` : `正在保存 ${pid}…`, "busy");
    try {
      const resp = await fetch("/api/paragraph", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: cmpState.slug,
          unit: cmpState.unit,
          id: pid,
          target: textarea.value,
          allow_split: allowSplit,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);

      cmpState.draftOverrides.delete(pid);
      cmpState.openRawEditors.delete(pid);
      if (allowSplit && res.split_count > 1) {
        cmpState.data = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
        renderBodyRows();
        refreshHeaderStats();
        setStatus(`已将 ${pid} 拆分为 ${res.split_count} 段并重新对齐。`, "ok");
        return;
      }

      if (res.paragraph) {
        const idx = cmpState.data.paragraphs.findIndex((p) => p.id === pid);
        if (idx >= 0) cmpState.data.paragraphs[idx] = res.paragraph;
        cmpState.data.stats = res.stats || cmpState.data.stats;
      } else {
        cmpState.data = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      }
      refreshSingleRow(pid);
      refreshHeaderStats();
      setStatus(`已保存 ${pid}（未影响其他段落）。`, "ok");
    } catch (err) {
      setStatus(`保存失败：${err.message}`, "error");
    }
  }

  async function mergeParagraphWithNext(pid) {
    if (!confirm(`确定将 ${pid} 与下一段合并为一段？（写入前会自动备份）`)) return;
    setStatus(`正在合并 ${pid} 与下一段…`, "busy");
    try {
      const resp = await fetch("/api/paragraph-merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: cmpState.slug, unit: cmpState.unit, id: pid }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      cmpState.openRawEditors.clear();
      cmpState.draftOverrides.clear();
      cmpState.data = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      renderBodyRows();
      refreshHeaderStats();
      setStatus(`已合并 ${pid} 与下一段，并刷新对齐结果。`, "ok");
    } catch (err) {
      setStatus(`合并失败：${err.message}`, "error");
    }
  }

  function openPolishDrawer(pid, { scope = "paragraph", sentenceIndex = null, autoRun = true } = {}) {
    const existing = cmpState.openPolish.get(pid);
    const st = existing || {
      scope,
      sentenceIndex,
      style: "natural",
      instruction: "",
      loading: false,
      error: "",
      candidates: [],
      activeIdx: -1,
    };
    if (scope !== st.scope || sentenceIndex !== st.sentenceIndex) {
      st.scope = scope;
      st.sentenceIndex = sentenceIndex;
      st.candidates = [];
      st.activeIdx = -1;
      st.error = "";
    }
    cmpState.openPolish.set(pid, st);
    refreshSingleRow(pid);
    if (autoRun && !st.loading && st.candidates.length === 0) {
      runPolish(pid);
    }
  }

  async function runPolish(pid) {
    const st = cmpState.openPolish.get(pid);
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    if (!st || !paragraph) return;

    let srcText = paragraph.source || "";
    let tgtText = paragraph.target || "";
    if (st.scope === "sentence" && st.sentenceIndex !== null) {
      const tSents = paragraph.target_sentences || [];
      const sSents = paragraph.source_sentences || [];
      tgtText = tSents[st.sentenceIndex] || tgtText;
      const mappedS = (paragraph.sentence_map || [])
        .filter(([t]) => t === st.sentenceIndex)
        .map(([, s]) => sSents[s])
        .filter(Boolean);
      if (mappedS.length) srcText = mappedS.join(" ");
    }

    const prevDraft = st.candidates.length ? st.candidates[st.activeIdx]?.polished || "" : "";
    st.loading = true;
    st.error = "";
    refreshSingleRow(pid);

    try {
      const resp = await fetch("/api/llm-polish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: cmpState.slug,
          unit: cmpState.unit,
          id: pid,
          scope: st.scope,
          style: st.style,
          instruction: st.instruction,
          source_text: srcText,
          target_text: tgtText,
          previous_draft: prevDraft,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `请求失败 (${resp.status})`);
      st.candidates.push({
        polished: res.polished,
        reason: res.reason || "",
        style: res.style,
        model: res.model,
      });
      st.activeIdx = st.candidates.length - 1;
      setStatus(`已为 ${pid} 生成第 ${st.candidates.length} 版润色建议。`, "ok");
    } catch (err) {
      st.error = err.message;
    } finally {
      st.loading = false;
      refreshSingleRow(pid);
    }
  }

  async function applyPolishCandidate(pid) {
    const st = cmpState.openPolish.get(pid);
    if (!st || !st.candidates.length) return;
    const cand = st.candidates[st.activeIdx];
    if (!cand?.polished) return;

    setStatus(`正在采纳并保存 ${pid} 的润色稿…`, "busy");
    try {
      const body = {
        project: cmpState.slug,
        unit: cmpState.unit,
        id: pid,
        target: cand.polished,
      };
      if (st.scope === "sentence" && st.sentenceIndex !== null) {
        body.sentence_index = st.sentenceIndex;
      }
      const resp = await fetch("/api/paragraph", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      if (res.paragraph) {
        const idx = cmpState.data.paragraphs.findIndex((p) => p.id === pid);
        if (idx >= 0) cmpState.data.paragraphs[idx] = res.paragraph;
        cmpState.data.stats = res.stats || cmpState.data.stats;
      } else {
        cmpState.data = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      }
      cmpState.openPolish.delete(pid);
      refreshSingleRow(pid);
      refreshHeaderStats();
      setStatus(`已采纳并保存 ${pid} 的 AI 润色稿（原稿已保留备份，可随时还原）。`, "ok");
    } catch (err) {
      setStatus(`采纳保存失败：${err.message}`, "error");
    }
  }

  async function adjustAlignment(pid, action) {
    const scrollY = window.scrollY;
    setStatus(action === "reset" ? "正在重置为自动对齐…" : "正在微调源文段落归属…", "busy");
    try {
      const resp = await fetch("/api/alignment-adjust", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: cmpState.slug,
          unit: cmpState.unit,
          id: pid || "",
          action,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      if (res.alignment) {
        cmpState.data = res.alignment;
      }
      const badgeHost = $("#cmp-align-badge");
      if (badgeHost) badgeHost.innerHTML = alignModeBadge(cmpState.data);
      const resetBtn = $("#cmp-align-reset");
      if (resetBtn) resetBtn.classList.toggle("hidden", !cmpState.data.has_override);
      renderBodyRows();
      refreshHeaderStats();
      window.scrollTo(0, scrollY);
      setStatus(
        action === "reset"
          ? "已清除手动微调，恢复内容锚点自动对齐。"
          : `已调整 ${pid} 源文归属并持久化保存（可随时点击顶部「重置自动对齐」恢复）。`,
        "ok",
      );
    } catch (err) {
      setStatus(`调整对齐失败：${err.message}`, "error");
    }
  }

  async function buildProjectPdf() {
    const btn = $("#cmp-build-pdf");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "编译中…";
    }
    setStatus("正在运行 XeLaTeX 编译当前项目 PDF，请稍候…", "busy");
    try {
      const resp = await fetch("/api/build-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: cmpState.slug }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      const pdfLink = $("#cmp-preview-pdf");
      if (pdfLink) {
        pdfLink.href = res.pdf_url;
        pdfLink.classList.remove("hidden");
      }
      setStatus(`PDF 编译完成（${res.pages ?? "?"} 页），可点击右上角「预览 PDF ↗」查看最新校样。`, "ok");
    } catch (err) {
      setStatus(`PDF 编译失败：${err.message}`, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "编译 PDF";
      }
    }
  }

  async function exportComparison() {
    const button = $("#export-run");
    const result = $("#export-result");
    const format = $("#export-format").value;
    const path = $("#export-path").value.trim();
    if (button) button.disabled = true;
    if (result) result.textContent = "导出中…";
    try {
      const response = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: cmpState.slug, unit: cmpState.unit, format, path: path || null }),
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

  function onBodyClick(event) {
    // 1. 点击行内 〔译注N〕 / 〔原注N〕 徽章 -> 在段落下方展开/收起注释编辑框
    const badge = event.target.closest("[data-note-badge]");
    if (badge) {
      event.stopPropagation();
      closePopover();
      toggleExistingNoteDrawer(badge.dataset.noteBadge, Number(badge.dataset.noteIdx));
      return;
    }

    // 2. 点击原书英文 [^N] 脚注角标
    const srcFn = event.target.closest("[data-src-fn]");
    if (srcFn) {
      const fnId = srcFn.dataset.srcFn;
      const fnText = cmpState.data?.source_footnotes?.[fnId];
      if (fnText) {
        setStatus(`原文注 [${fnId}]：${fnText}`);
      }
      return;
    }

    // 3. 点击已标记术语词 -> 双向词级锁定高亮 + 弹出查询/插注卡片
    const termEl = event.target.closest(".cmp-term[data-term-id]");
    if (termEl) {
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed && sel.toString().trim().length > 0) {
        return; // 交给划词 mouseup 处理
      }
      event.stopPropagation();
      const sentEl = termEl.closest(".cmp-sent");
      const row = termEl.closest(".cmp-row");
      if (!row || !sentEl) return;
      const pid = row.dataset.pid;
      const side = sentEl.dataset.side;
      const sentIdx = Number(sentEl.dataset.idx);
      const termId = termEl.dataset.termId;
      const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
      const termObj = paragraph?.terms?.find((t) => t.id === termId) || null;

      highlightTermAcrossRow(pid, termId);
      showSelectionLookupPopover({
        query: termEl.textContent.trim(),
        pid,
        side,
        sentenceIdx: sentIdx,
        anchorRect: termEl.getBoundingClientRect(),
        prematchedTerm: termObj,
      });
      return;
    }

    // 4. 段落操作按钮
    const alignMove = event.target.closest("[data-align-move]");
    if (alignMove) {
      event.stopPropagation();
      adjustAlignment(alignMove.dataset.pid, alignMove.dataset.alignMove);
      return;
    }
    const polishOpen = event.target.closest("[data-polish-open]");
    if (polishOpen) {
      const pid = polishOpen.dataset.polishOpen;
      if (cmpState.openPolish.has(pid)) {
        cmpState.openPolish.delete(pid);
        refreshSingleRow(pid);
      } else {
        const selSent = cmpState.selectedSentence?.pid === pid && cmpState.selectedSentence?.side === "tgt"
          ? cmpState.selectedSentence.idx
          : null;
        openPolishDrawer(pid, {
          scope: selSent !== null ? "sentence" : "paragraph",
          sentenceIndex: selSent,
          autoRun: Boolean(cmpState.llmConfig?.ready),
        });
      }
      return;
    }
    const polishClose = event.target.closest("[data-polish-close]");
    if (polishClose) {
      const pid = polishClose.dataset.polishClose;
      cmpState.openPolish.delete(pid);
      refreshSingleRow(pid);
      return;
    }
    const polishStyle = event.target.closest("[data-polish-style]");
    if (polishStyle) {
      const pid = polishStyle.dataset.polishStyle;
      const st = cmpState.openPolish.get(pid);
      if (st) {
        st.style = polishStyle.dataset.styleId;
        refreshSingleRow(pid);
      }
      return;
    }
    const polishRun = event.target.closest("[data-polish-run]");
    if (polishRun) {
      runPolish(polishRun.dataset.polishRun);
      return;
    }
    const polishApply = event.target.closest("[data-polish-apply]");
    if (polishApply) {
      applyPolishCandidate(polishApply.dataset.polishApply);
      return;
    }
    const polishToEdit = event.target.closest("[data-polish-to-edit]");
    if (polishToEdit) {
      const pid = polishToEdit.dataset.polishToEdit;
      const st = cmpState.openPolish.get(pid);
      const para = cmpState.data?.paragraphs?.find((p) => p.id === pid);
      const cand = st?.candidates?.[st.activeIdx];
      if (cand && para) {
        let nextRaw = cand.polished;
        if (st.scope === "sentence" && st.sentenceIndex !== null) {
          const oldSent = (para.target_sentences || [])[st.sentenceIndex];
          if (oldSent && para.target.includes(oldSent)) {
            nextRaw = para.target.replace(oldSent, cand.polished);
          }
        }
        cmpState.draftOverrides.set(pid, nextRaw);
        cmpState.openPolish.delete(pid);
        cmpState.openRawEditors.add(pid);
        refreshSingleRow(pid);
        document.querySelector(`textarea[data-editor="${pid}"]`)?.focus();
      }
      return;
    }
    const polishPrev = event.target.closest("[data-polish-prev]");
    if (polishPrev) {
      const pid = polishPrev.dataset.polishPrev;
      const st = cmpState.openPolish.get(pid);
      if (st && st.activeIdx > 0) {
        st.activeIdx -= 1;
        refreshSingleRow(pid);
      }
      return;
    }
    const polishNext = event.target.closest("[data-polish-next]");
    if (polishNext) {
      const pid = polishNext.dataset.polishNext;
      const st = cmpState.openPolish.get(pid);
      if (st && st.activeIdx < st.candidates.length - 1) {
        st.activeIdx += 1;
        refreshSingleRow(pid);
      }
      return;
    }
    if (event.target.closest("[data-polish-open-cfg]")) {
      openLlmConfigModal();
      return;
    }
    const saveSplitBtn = event.target.closest("[data-save-split]");
    if (saveSplitBtn) {
      saveRawParagraph(saveSplitBtn.dataset.saveSplit, true);
      return;
    }
    const mergeNextBtn = event.target.closest("[data-merge-next]");
    if (mergeNextBtn) {
      mergeParagraphWithNext(mergeNextBtn.dataset.mergeNext);
      return;
    }
    const diffBtn = event.target.closest("[data-diff-toggle]");
    if (diffBtn) {
      const pid = diffBtn.dataset.diffToggle;
      if (cmpState.openDiffs.has(pid)) cmpState.openDiffs.delete(pid);
      else cmpState.openDiffs.add(pid);
      refreshSingleRow(pid);
      return;
    }
    const revertBtn = event.target.closest("[data-revert]");
    if (revertBtn) {
      revertParagraphToBackup(revertBtn.dataset.revert);
      return;
    }
    const chipBtn = event.target.closest("[data-drawer-chip]");
    if (chipBtn) {
      const pid = chipBtn.dataset.drawerChip;
      const word = chipBtn.dataset.chipWord || "";
      const d = cmpState.openDrawers.get(pid);
      if (d) {
        d.anchor = word;
        refreshSingleRow(pid);
        document.querySelector(`textarea[data-drawer-input="${pid}"]`)?.focus();
      }
      return;
    }
    const addNoteBtn = event.target.closest("[data-add-note]");
    if (addNoteBtn) {
      openNoteDrawerForInsert(addNoteBtn.dataset.addNote);
      return;
    }
    const editBtn = event.target.closest("[data-edit]");
    if (editBtn) {
      const pid = editBtn.dataset.edit;
      cmpState.openRawEditors.add(pid);
      refreshSingleRow(pid);
      document.querySelector(`textarea[data-editor="${pid}"]`)?.focus();
      return;
    }
    const saveBtn = event.target.closest("[data-save]");
    if (saveBtn) {
      saveRawParagraph(saveBtn.dataset.save);
      return;
    }
    const cancelBtn = event.target.closest("[data-cancel]");
    if (cancelBtn) {
      const pid = cancelBtn.dataset.cancel;
      cmpState.openRawEditors.delete(pid);
      cmpState.draftOverrides.delete(pid);
      refreshSingleRow(pid);
      return;
    }

    // 5. 段落下方注释抽屉按钮
    const switchTab = event.target.closest("[data-drawer-switch]");
    if (switchTab) {
      toggleExistingNoteDrawer(switchTab.dataset.drawerSwitch, Number(switchTab.dataset.noteIdx));
      return;
    }
    const addTab = event.target.closest("[data-drawer-add]");
    if (addTab) {
      openNoteDrawerForInsert(addTab.dataset.drawerAdd);
      return;
    }
    const closeDrawer = event.target.closest("[data-drawer-close]");
    if (closeDrawer) {
      const pid = closeDrawer.dataset.drawerClose;
      cmpState.openDrawers.delete(pid);
      refreshSingleRow(pid);
      return;
    }
    const saveDrawer = event.target.closest("[data-drawer-save]");
    if (saveDrawer) {
      submitDrawerNote(saveDrawer.dataset.drawerSave);
      return;
    }
    const delDrawer = event.target.closest("[data-drawer-delete]");
    if (delDrawer) {
      deleteDrawerNote(delDrawer.dataset.drawerDelete, Number(delDrawer.dataset.noteIdx));
      return;
    }

    // 6. 普通点击句子 -> 双向高亮对应句（若用户不是在拖拽划词）
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed && sel.toString().trim().length > 0) return;

    const sent = event.target.closest(".cmp-sent");
    if (sent) {
      closePopover();
      const { pid, side, idx } = sent.dataset;
      const numIdx = Number(idx);
      // 再次点击同一句 -> 取消选中高亮
      if (
        cmpState.selectedSentence
        && cmpState.selectedSentence.pid === pid
        && cmpState.selectedSentence.side === side
        && cmpState.selectedSentence.idx === numIdx
      ) {
        clearSentenceSelection();
        setStatus("已取消句子选中。");
        return;
      }
      cmpState.selectedSentence = { pid, side, idx: numIdx };
      setFocusedParagraph(pid, false);
      highlightSentencePair(pid, side, numIdx);
      const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
      const mismatch = (paragraph?.source_sentences || []).length !== (paragraph?.target_sentences || []).length;
      const hint = side === "tgt"
        ? `（再点此句或按 Esc 取消选中；按 R 可单独重译第 ${numIdx + 1} 句）`
        : "（再点此句或按 Esc 取消选中；划选任意词可双向查词）";
      setStatus(
        mismatch
          ? `第 ${Number(pid.slice(1))} 段：已按比例高亮对应句 ${hint}`
          : `第 ${Number(pid.slice(1))} 段：已高亮对应句 ${hint}`
      );
      return;
    }

    // 点击段落空白处（非按钮、非抽屉、非输入框）取消句子选中
    if (
      cmpState.selectedSentence
      && !event.target.closest("button, a, input, textarea, select, .cmp-note-drawer, .cmp-polish-drawer, .cmp-diff-box")
    ) {
      clearSentenceSelection();
    }
  }

  function onBodyMouseUp(event) {
    // 忽略在输入框、按钮和抽屉内的划选
    if (event.target.closest("textarea, input, button, select, .cmp-note-drawer")) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return;

    const rawText = sel.toString().trim();
    if (!rawText || rawText.length > 80) return;
    // 过滤纯标点
    if (!/[A-Za-z0-9\u4e00-\u9fff]/.test(rawText)) return;

    const anchorEl = sel.anchorNode?.nodeType === 1 ? sel.anchorNode : sel.anchorNode?.parentElement;
    const sentEl = anchorEl?.closest?.(".cmp-sent");
    const rowEl = anchorEl?.closest?.(".cmp-row");
    if (!sentEl || !rowEl) return;

    const range = sel.getRangeAt(0);
    const rect = range.getBoundingClientRect();
    if (!rect.width && !rect.height) return;

    const pid = rowEl.dataset.pid;
    const side = sentEl.dataset.side;
    const sentenceIdx = Number(sentEl.dataset.idx);

    // 若当前段落正处于“新增译注”模式且用户在右栏译文划选了一个词，自动填入挂靠锚点词！
    const drawer = cmpState.openDrawers.get(pid);
    if (drawer && drawer.mode === "insert" && side === "tgt") {
      drawer.anchor = rawText;
      const anchorInput = document.querySelector(`input[data-drawer-anchor="${pid}"]`);
      if (anchorInput) anchorInput.value = rawText;
    }

    showSelectionLookupPopover({
      query: rawText,
      pid,
      side,
      sentenceIdx,
      anchorRect: rect,
    });
  }

  function onBodyInput(event) {
    const polishScope = event.target.closest("select[data-polish-scope]");
    if (polishScope) {
      const pid = polishScope.dataset.polishScope;
      const st = cmpState.openPolish.get(pid);
      if (st) {
        const val = polishScope.value;
        if (val.startsWith("sent:")) {
          st.scope = "sentence";
          st.sentenceIndex = Number(val.slice(5));
        } else {
          st.scope = "paragraph";
          st.sentenceIndex = null;
        }
        st.candidates = [];
        st.activeIdx = -1;
        st.error = "";
        refreshSingleRow(pid);
      }
      return;
    }
    const polishInst = event.target.closest("input[data-polish-inst]");
    if (polishInst) {
      const st = cmpState.openPolish.get(polishInst.dataset.polishInst);
      if (st) st.instruction = polishInst.value;
      return;
    }
    const drawerInput = event.target.closest("textarea[data-drawer-input]");
    if (drawerInput) {
      const d = cmpState.openDrawers.get(drawerInput.dataset.drawerInput);
      if (d) d.draft = drawerInput.value;
      return;
    }
    const anchorInput = event.target.closest("input[data-drawer-anchor]");
    if (anchorInput) {
      const d = cmpState.openDrawers.get(anchorInput.dataset.drawerAnchor);
      if (d) d.anchor = anchorInput.value;
      return;
    }
    const sentSelect = event.target.closest("select[data-drawer-sent]");
    if (sentSelect) {
      const d = cmpState.openDrawers.get(sentSelect.dataset.drawerSent);
      if (d) d.sentenceIndex = sentSelect.value === "" ? null : Number(sentSelect.value);
    }
  }

  function onBodyKeydown(event) {
    const rawEditor = event.target.closest("textarea[data-editor]");
    if (rawEditor) {
      const pid = rawEditor.dataset.editor;
      if (event.key === "Escape") {
        event.preventDefault();
        cmpState.openRawEditors.delete(pid);
        refreshSingleRow(pid);
      } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        saveRawParagraph(pid);
      }
      return;
    }

    const drawerInput = event.target.closest("textarea[data-drawer-input]");
    if (drawerInput) {
      const pid = drawerInput.dataset.drawerInput;
      if (event.key === "Escape") {
        event.preventDefault();
        cmpState.openDrawers.delete(pid);
        refreshSingleRow(pid);
      } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        submitDrawerNote(pid);
      }
    }
  }

  async function revertParagraphToBackup(pid) {
    const paragraph = cmpState.data?.paragraphs?.find((p) => p.id === pid);
    if (!paragraph?.original_target) return;
    if (!confirm(`确定将 ${pid} 还原到编辑前的备份内容？`)) return;
    setStatus(`正在还原 ${pid}…`, "busy");
    try {
      const resp = await fetch("/api/paragraph", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project: cmpState.slug,
          unit: cmpState.unit,
          id: pid,
          target: paragraph.original_target,
        }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      const fresh = await cmpState.ctx.fetchJSON(compareUrl(cmpState.slug, cmpState.unit));
      cmpState.data = fresh;
      cmpState.openDiffs.delete(pid);
      cmpState.openRawEditors.delete(pid);
      cmpState.openDrawers.delete(pid);
      renderBodyRows();
      refreshHeaderStats();
      setStatus(`已将 ${pid} 还原为编辑前版本。`, "ok");
    } catch (err) {
      setStatus(`还原失败：${err.message}`, "error");
    }
  }

  async function saveUnitStatus(newStatus) {
    setStatus(`正在更新本章状态为「${newStatus}」…`, "busy");
    try {
      const resp = await fetch("/api/unit-status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: cmpState.slug, unit: cmpState.unit, status: newStatus }),
      });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.error || `${resp.status}`);
      cmpState.data.unit_status = res.status;
      const unitObj = (cmpState.project.units || []).find((u) => u.id === cmpState.unit);
      if (unitObj) unitObj.status = res.status;
      setStatus(`已写入 notes/progress.csv：${cmpState.unit} → ${res.status}`, "ok");
    } catch (err) {
      setStatus(`更新状态失败：${err.message}`, "error");
    }
  }

  function setFocusedParagraph(pid, scroll = true) {
    if (cmpState.focusedPid === pid && !scroll) return;
    const prev = cmpState.focusedPid ? document.getElementById(`row-${cmpState.focusedPid}`) : null;
    prev?.classList.remove("focused");
    cmpState.focusedPid = pid;
    const next = pid ? document.getElementById(`row-${pid}`) : null;
    if (next) {
      next.classList.add("focused");
      if (scroll) next.scrollIntoView({ behavior: "smooth", block: "center" });
      saveReadPos(pid);
    }
    updateImmersiveHud();
  }

  function stepIssueParagraph(delta) {
    const issueRows = (cmpState.data?.paragraphs || []).filter((p) => p.issues && p.issues.length);
    if (!issueRows.length) {
      setStatus("本章当前 0 处质检问题。", "ok");
      return;
    }
    const curIdx = cmpState.focusedPid ? issueRows.findIndex((p) => p.id === cmpState.focusedPid) : -1;
    let nextIdx;
    if (curIdx < 0) {
      nextIdx = delta > 0 ? 0 : issueRows.length - 1;
    } else {
      nextIdx = (curIdx + delta + issueRows.length) % issueRows.length;
    }
    const targetPid = issueRows[nextIdx].id;
    // 若当前筛选隐藏了该段，先重置为全部段落
    if (!document.getElementById(`row-${targetPid}`)) {
      cmpState.filter = "all";
      const sel = $("#cmp-filter");
      if (sel) sel.value = "all";
      renderBodyRows();
    }
    setFocusedParagraph(targetPid, true);
    setStatus(`已定位到第 ${nextIdx + 1}/${issueRows.length} 个质检问题段（${targetPid}）。`);
  }

  function updateImmersiveHud() {
    const hud = $("#cmp-immersive-hud");
    if (!hud) return;
    const total = (cmpState.data?.paragraphs || []).length;
    const curNum = cmpState.focusedPid ? Number(cmpState.focusedPid.slice(1)) : 1;
    const pct = total ? Math.min(100, Math.round((curNum / total) * 100)) : 0;
    const issuesCnt = cmpState.data?.stats?.issue_paragraphs || 0;
    const posEl = $("#hud-pos", hud);
    if (posEl) posEl.textContent = `${cmpState.unit} · p${String(curNum).padStart(4, "0")} / ${total} (${pct}%)`;
    const modeBtn = $("#hud-layout-btn", hud);
    if (modeBtn) modeBtn.textContent = cmpState.targetOnly ? "切换双栏" : "仅看译文";
    const issueLabel = $("#hud-issues", hud);
    if (issueLabel) issueLabel.textContent = `问题段 ${issuesCnt}`;
  }

  function setImmersiveMode(enabled) {
    cmpState.immersive = Boolean(enabled);
    document.body.classList.toggle("immersive-mode", cmpState.immersive);
    if (!cmpState.immersive) {
      cmpState.targetOnly = false;
      document.body.classList.remove("cmp-target-only");
    }
    const btn = $("#cmp-immersive-btn");
    if (btn) btn.textContent = cmpState.immersive ? "退出沉浸" : "沉浸阅读";

    let hud = $("#cmp-immersive-hud");
    if (cmpState.immersive) {
      if (!hud) {
        hud = document.createElement("div");
        hud.id = "cmp-immersive-hud";
        hud.className = "cmp-immersive-hud";
        hud.innerHTML = `
          <span class="hud-pos" id="hud-pos"></span>
          <span class="hud-sep"></span>
          <button type="button" class="btn btn-small" id="hud-layout-btn">仅看译文</button>
          <button type="button" class="btn btn-small" id="hud-prev-issue" title="上一处质检问题（快捷键 [）">‹ 上一问题</button>
          <span class="meta-text" id="hud-issues"></span>
          <button type="button" class="btn btn-small" id="hud-next-issue" title="下一处质检问题（快捷键 ]）">下一问题 ›</button>
          <button type="button" class="btn btn-small primary" id="hud-exit-btn" title="退出沉浸阅读（快捷键 F / Esc）">退出沉浸</button>`;
        document.body.appendChild(hud);
        $("#hud-layout-btn", hud).addEventListener("click", () => {
          cmpState.targetOnly = !cmpState.targetOnly;
          document.body.classList.toggle("cmp-target-only", cmpState.targetOnly);
          updateImmersiveHud();
        });
        $("#hud-prev-issue", hud).addEventListener("click", () => stepIssueParagraph(-1));
        $("#hud-next-issue", hud).addEventListener("click", () => stepIssueParagraph(1));
        $("#hud-exit-btn", hud).addEventListener("click", () => setImmersiveMode(false));
      }
      updateImmersiveHud();
    } else if (hud) {
      hud.remove();
    }
  }

  function stepFocusedParagraph(delta) {
    const rows = $$("#compare-body .cmp-row");
    if (!rows.length) return;
    const curIdx = cmpState.focusedPid ? rows.findIndex((r) => r.dataset.pid === cmpState.focusedPid) : -1;
    const nextIdx = curIdx < 0
      ? (delta > 0 ? 0 : rows.length - 1)
      : Math.max(0, Math.min(rows.length - 1, curIdx + delta));
    const nextPid = rows[nextIdx].dataset.pid;
    setFocusedParagraph(nextPid, true);
    setStatus(`已定位到第 ${Number(nextPid.slice(1))} 段（E 编辑正文 · N 编辑/新增译注 · J/K 切换段落）。`);
  }

  document.addEventListener("keydown", (event) => {
    if (!location.hash.startsWith("#/compare/")) return;
    if (event.target.closest("input, textarea, select")) return;
    if (event.ctrlKey || event.metaKey) return;

    if ((event.altKey && event.key === "ArrowDown") || (!event.altKey && event.key === "j")) {
      event.preventDefault();
      stepFocusedParagraph(1);
    } else if ((event.altKey && event.key === "ArrowUp") || (!event.altKey && event.key === "k")) {
      event.preventDefault();
      stepFocusedParagraph(-1);
    } else if (!event.altKey && event.key === "e" && cmpState.focusedPid) {
      event.preventDefault();
      cmpState.openRawEditors.add(cmpState.focusedPid);
      refreshSingleRow(cmpState.focusedPid);
      document.querySelector(`textarea[data-editor="${cmpState.focusedPid}"]`)?.focus();
    } else if (!event.altKey && event.key === "n" && cmpState.focusedPid) {
      event.preventDefault();
      const para = cmpState.data?.paragraphs?.find((p) => p.id === cmpState.focusedPid);
      if (para?.notes?.length) {
        toggleExistingNoteDrawer(cmpState.focusedPid, 0);
      } else {
        openNoteDrawerForInsert(cmpState.focusedPid);
      }
    } else if (!event.altKey && event.key === "f") {
      event.preventDefault();
      setImmersiveMode(!cmpState.immersive);
    } else if (!event.altKey && event.key === "[") {
      event.preventDefault();
      stepIssueParagraph(-1);
    } else if (!event.altKey && event.key === "]") {
      event.preventDefault();
      stepIssueParagraph(1);
    } else if (event.key === "Escape" && cmpState.selectedSentence && !cmpState.popover) {
      event.preventDefault();
      clearSentenceSelection();
      setStatus("已取消句子选中。");
    } else if (event.key === "Escape" && cmpState.immersive && !cmpState.popover) {
      setImmersiveMode(false);
    } else if (!event.altKey && event.key === "r" && cmpState.focusedPid) {
      event.preventDefault();
      const selSent = cmpState.selectedSentence?.pid === cmpState.focusedPid && cmpState.selectedSentence?.side === "tgt"
        ? cmpState.selectedSentence.idx
        : null;
      openPolishDrawer(cmpState.focusedPid, {
        scope: selSent !== null ? "sentence" : "paragraph",
        sentenceIndex: selSent,
        autoRun: Boolean(cmpState.llmConfig?.ready),
      });
    }
  });

  // 点击浮层外部关闭划词卡片
  document.addEventListener("mousedown", (event) => {
    if (cmpState.popover && !event.target.closest(".cmp-popover, .cmp-term")) {
      closePopover();
      if (cmpState.dynamicHighlight) {
        clearDynamicHighlight();
      }
    }
  });

  async function loadLlmConfig() {
    try {
      const resp = await fetch("/api/llm-config", { cache: "no-store" });
      if (resp.ok) cmpState.llmConfig = await resp.json();
    } catch {
      cmpState.llmConfig = null;
    }
    updateLlmButton();
  }

  function updateLlmButton() {
    const btn = $("#cmp-llm-btn");
    if (!btn) return;
    const cfg = cmpState.llmConfig;
    if (cfg?.ready) {
      btn.classList.add("ready");
      btn.innerHTML = `<span class="cmp-dot"></span>AI：${escapeHTML(cfg.model)}`;
      btn.title = `已连接 ${cfg.base_url}（点击修改配置）`;
    } else {
      btn.classList.remove("ready");
      btn.textContent = "✦ 配置 AI 划词";
      btn.title = "配置 OpenAI 兼容大模型接口，开启划词直译与译注草稿";
    }
  }

  function closeLlmConfigModal() {
    $("#llm-config-modal")?.remove();
  }

  function openLlmConfigModal() {
    if ($("#llm-config-modal")) return;
    const cfg = cmpState.llmConfig || {
      base_url: "https://api.deepseek.com/v1",
      model: "deepseek-chat",
      has_key: false,
      key_hint: "",
      auto_translate: false,
      presets: [],
    };
    const presetsHtml = (cfg.presets || []).map((p) =>
      `<button type="button" class="btn btn-small" data-llm-preset-url="${escapeHTML(p.base_url)}" data-llm-preset-model="${escapeHTML(p.model)}">${escapeHTML(p.label)}</button>`
    ).join("");

    const modal = document.createElement("div");
    modal.id = "llm-config-modal";
    modal.className = "modal-backdrop";
    modal.innerHTML = `
      <form class="modal-card" id="llm-config-form">
        <div class="modal-head">
          <h2>AI 划词直译接口配置</h2>
          <button class="icon-btn" type="button" data-close aria-label="关闭">×</button>
        </div>
        <p class="note">支持任意 OpenAI Chat Completions 兼容接口。密钥仅保存在本地 <code>dashboard/llm_config.json</code>（已加入 .gitignore，不入库）。</p>
        ${presetsHtml ? `<div class="cmp-llm-presets"><span class="meta-text">快捷预设：</span>${presetsHtml}</div>` : ""}
        <label>接口地址（Base URL）
          <input name="base_url" type="url" required value="${escapeHTML(cfg.base_url || "")}" placeholder="https://api.deepseek.com/v1">
        </label>
        <label>模型名称（Model）
          <input name="model" type="text" required value="${escapeHTML(cfg.model || "")}" placeholder="deepseek-chat">
        </label>
        <label>API Key${cfg.has_key ? `（已保存：${escapeHTML(cfg.key_hint)}，留空则沿用）` : "（本地 Ollama 可留空）"}
          <input name="api_key" type="password" autocomplete="off" placeholder="${cfg.has_key ? "留空保持现有密钥不变" : "sk-…"}">
        </label>
        <label class="cmp-checkbox">
          <input name="auto_translate" type="checkbox"${cfg.auto_translate ? " checked" : ""}>
          <span>每次划词后自动调用 AI 直译（取消勾选则仅在点击「✦ AI 划词直译」时调用）</span>
        </label>
        <div class="modal-actions">
          ${cfg.has_key ? `<button class="btn danger" type="button" id="llm-clear-key">清除已存密钥</button>` : ""}
          <button class="btn" type="button" data-close>取消</button>
          <button class="btn primary" type="submit">保存配置</button>
        </div>
        <div class="note" id="llm-cfg-status" role="status"></div>
      </form>`;
    document.body.appendChild(modal);

    modal.addEventListener("click", (ev) => {
      if (ev.target === modal || ev.target.closest("[data-close]")) {
        closeLlmConfigModal();
        return;
      }
      const preset = ev.target.closest("[data-llm-preset-url]");
      if (preset) {
        const form = $("#llm-config-form");
        form.elements.base_url.value = preset.dataset.llmPresetUrl;
        form.elements.model.value = preset.dataset.llmPresetModel;
      }
    });

    $("#llm-clear-key")?.addEventListener("click", async () => {
      const form = $("#llm-config-form");
      const st = $("#llm-cfg-status");
      try {
        const resp = await fetch("/api/llm-config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            base_url: form.elements.base_url.value.trim(),
            model: form.elements.model.value.trim(),
            clear_key: true,
            auto_translate: form.elements.auto_translate.checked,
          }),
        });
        const res = await resp.json();
        if (!resp.ok) throw new Error(res.error || `${resp.status}`);
        cmpState.llmConfig = res;
        updateLlmButton();
        closeLlmConfigModal();
        setStatus("已清除本地保存的 API Key。", "ok");
      } catch (err) {
        if (st) st.textContent = `操作失败：${err.message}`;
      }
    });

    $("#llm-config-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      const st = $("#llm-cfg-status");
      const btn = form.querySelector('button[type="submit"]');
      btn.disabled = true;
      if (st) st.textContent = "保存中…";
      try {
        const resp = await fetch("/api/llm-config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            base_url: form.elements.base_url.value.trim(),
            model: form.elements.model.value.trim(),
            api_key: form.elements.api_key.value.trim(),
            auto_translate: form.elements.auto_translate.checked,
          }),
        });
        const res = await resp.json();
        if (!resp.ok) throw new Error(res.error || `${resp.status}`);
        cmpState.llmConfig = res;
        updateLlmButton();
        closeLlmConfigModal();
        setStatus(`AI 接口已保存（${res.model}）。`, "ok");
      } catch (err) {
        if (st) st.textContent = `保存失败：${err.message}`;
        btn.disabled = false;
      }
    });
  }

  function renderPage() {
    const { project, slug, unit, data } = cmpState;
    const stats = data.stats || {};
    const units = (project.units || []).filter((u) => u.translated);
    const index = units.findIndex((u) => u.id === unit);
    const prev = index > 0 ? units[index - 1] : null;
    const next = index >= 0 && index < units.length - 1 ? units[index + 1] : null;

    const baseStatuses = ["未译", "初译", "双语审校中", "已审校", "已润色", "终检完成"];
    const curStatus = data.unit_status || "";
    const statusOptions = curStatus && !baseStatuses.includes(curStatus)
      ? [curStatus, ...baseStatuses]
      : baseStatuses;
    const issuePart = stats.issues ? ` · 质检提示 ${fmtInt(stats.issues)} 处` : " · 质检 0 问题";

    $("#app").innerHTML = `
      <div class="detail-head">
        <div>
          <a class="back" href="#/project/${encodeURIComponent(slug)}">← 返回项目</a>
          <div class="cmp-title-row">
            <h1>${escapeHTML(unit)} · 双栏对照与注释工作台</h1>
            <span id="cmp-align-badge">${alignModeBadge(data)}</span>
            <button type="button" class="btn btn-small${data.has_override ? "" : " hidden"}" id="cmp-align-reset" title="清除手动对齐微调，恢复内容锚点自动对齐">重置自动对齐</button>
          </div>
          <div class="sub" id="cmp-head-stats">
            ${escapeHTML(project.title)} · ${fmtInt(stats.paragraphs)} 段 · ${fmtInt(stats.notes || 0)} 条注释 · ${fmtInt(stats.target_cjk)} 字${issuePart}
          </div>
        </div>
        <div class="cmp-head-actions">
          <button type="button" class="btn btn-small" id="cmp-immersive-btn" title="进入沉浸式长篇审校阅读模式（快捷键 F；支持仅看译文与问题段跳转）">沉浸阅读</button>
          <a class="btn btn-small" href="#/qa/${encodeURIComponent(slug)}" title="打开全书批量质检中心">全书质检</a>
          <a class="btn btn-small" href="#/glossary/${encodeURIComponent(slug)}" title="打开独立术语表管理页并执行全书安全全局替换">术语表 (${fmtInt(data.glossary_count || 0)})</a>
          <button type="button" class="btn btn-small cmp-llm-btn" id="cmp-llm-btn">✦ 配置 AI 划词</button>
          <button type="button" class="btn btn-small" id="cmp-build-pdf" title="运行 XeLaTeX 重新编译当前项目 PDF">编译 PDF</button>
          <a class="btn btn-small${project.pdf_pages ? "" : " hidden"}" id="cmp-preview-pdf" href="/api/pdf?project=${encodeURIComponent(slug)}" target="_blank" rel="noopener">预览 PDF ↗</a>
          <label class="cmp-status-picker" title="直接更新 notes/progress.csv 中本章状态">
            <span>状态</span>
            <select id="cmp-unit-status">
              ${statusOptions.map((s) => `<option value="${escapeHTML(s)}"${s === curStatus ? " selected" : ""}>${escapeHTML(s)}</option>`).join("")}
            </select>
          </label>
          <div class="cmp-nav">
            ${prev ? `<a class="btn btn-small" href="#/compare/${encodeURIComponent(slug)}/${encodeURIComponent(prev.id)}">← ${escapeHTML(prev.id)}</a>` : ""}
            ${next ? `<a class="btn btn-small" href="#/compare/${encodeURIComponent(slug)}/${encodeURIComponent(next.id)}">${escapeHTML(next.id)} →</a>` : ""}
          </div>
          <div class="cmp-font" role="group" aria-label="字号">
            <button type="button" data-font="s"${cmpState.fontSize === "s" ? ' class="active"' : ""}>小</button>
            <button type="button" data-font="m"${cmpState.fontSize === "m" ? ' class="active"' : ""}>中</button>
            <button type="button" data-font="l"${cmpState.fontSize === "l" ? ' class="active"' : ""}>大</button>
          </div>
        </div>
      </div>

      <div class="cmp-toolbar">
        <input id="cmp-search" type="search" placeholder="搜索本章原文、译文、注释或质检码…" value="${escapeHTML(cmpState.query)}" autocomplete="off">
        <select id="cmp-filter" aria-label="筛选段落">
          <option value="all"${cmpState.filter === "all" ? " selected" : ""}>全部段落</option>
          <option value="issues"${cmpState.filter === "issues" ? " selected" : ""}>含质检问题（${stats.issue_paragraphs || 0} 段）</option>
          <option value="modified"${cmpState.filter === "modified" ? " selected" : ""}>本次已修改（${stats.modified_paragraphs || 0} 段）</option>
          <option value="notes"${cmpState.filter === "notes" ? " selected" : ""}>含注释（〔译注〕/〔原注〕）</option>
          <option value="terms"${cmpState.filter === "terms" ? " selected" : ""}>命中术语表</option>
          <option value="mismatch"${cmpState.filter === "mismatch" ? " selected" : ""}>比例或跨段对齐</option>
          <option value="todo"${cmpState.filter === "todo" ? " selected" : ""}>含 TODO</option>
        </select>
        <span class="meta-text" id="cmp-filter-count"></span>
        <button type="button" class="btn btn-small hidden" id="cmp-resume-btn"></button>
        <span class="spacer"></span>
        <span class="meta-text">划词查译名与插注 · 快捷键 F 沉浸阅读 · [/] 跳问题段 · J/K 跳段 · R AI润色</span>
      </div>

      <details class="cmp-export">
        <summary><span>导出本章</span><span class="hint">tex / md / txt · 写入项目目录</span></summary>
        <div class="cmp-export-row">
          <label>格式
            <select id="export-format">
              <option value="tex">TeX</option>
              <option value="md">Markdown</option>
              <option value="txt">纯文本</option>
            </select>
          </label>
          <label class="cmp-export-path">路径
            <input id="export-path" type="text" value="${escapeHTML(cmpState.exportPath)}" spellcheck="false">
          </label>
          <button class="btn primary" type="button" id="export-run">导出</button>
          <span class="note" id="export-result"></span>
        </div>
        <div class="cmp-export-row" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--line)">
          <span class="meta-text">本章双语对照出版级导出：</span>
          <button class="btn btn-small" type="button" data-unit-bilingual="html">双语 HTML</button>
          <button class="btn btn-small" type="button" data-unit-bilingual="epub">双语 EPUB</button>
          <button class="btn btn-small" type="button" data-unit-bilingual="md">双语 Markdown</button>
          <button class="btn btn-small" type="button" data-unit-bilingual="pdf">双语 PDF</button>
          <a class="btn btn-small hidden" id="unit-bi-preview" href="#" target="_blank" rel="noopener">预览双语 HTML ↗</a>
          <span class="note" id="unit-bi-result"></span>
        </div>
      </details>

      <div id="cmp-status" class="note cmp-status" role="status"></div>

      <div class="compare-head" aria-hidden="true">
        <span>#</span><span>原文（划词查对应译法与语料）</span><span>译文（点击〔译注〕在段落下方展开编辑）</span>
      </div>
      <section id="compare-body" class="compare-body font-${cmpState.fontSize}"></section>`;

    renderBodyRows();

    updateLlmButton();
    $("#cmp-immersive-btn")?.addEventListener("click", () => setImmersiveMode(!cmpState.immersive));
    $("#cmp-llm-btn").addEventListener("click", openLlmConfigModal);
    $("#cmp-align-reset")?.addEventListener("click", () => adjustAlignment("", "reset"));
    $("#cmp-build-pdf").addEventListener("click", buildProjectPdf);
    $("#cmp-unit-status").addEventListener("change", (ev) => {
      saveUnitStatus(ev.target.value);
    });
    $("#cmp-search").addEventListener("input", (ev) => {
      cmpState.query = ev.target.value;
      renderBodyRows();
    });
    $("#cmp-filter").addEventListener("change", (ev) => {
      cmpState.filter = ev.target.value;
      renderBodyRows();
    });
    $("#export-format").addEventListener("change", (ev) => {
      cmpState.exportPath = `exports/${unit}.${ev.target.value}`;
      $("#export-path").value = cmpState.exportPath;
    });
    $("#export-path").addEventListener("input", (ev) => {
      cmpState.exportPath = ev.target.value;
    });
    $("#export-run").addEventListener("click", exportComparison);
    $$("[data-unit-bilingual]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const fmt = btn.dataset.unitBilingual;
        const resEl = $("#unit-bi-result");
        const prevEl = $("#unit-bi-preview");
        $$("[data-unit-bilingual]").forEach((b) => { b.disabled = true; });
        if (resEl) resEl.textContent = `正在导出本章双语 ${fmt.toUpperCase()}…`;
        try {
          const resp = await fetch("/api/export-bilingual", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              project: slug,
              unit,
              format: fmt,
              layout: "side",
              model: cmpState.llmConfig?.model || "",
            }),
          });
          const body = await resp.json();
          const row = body.results?.[0];
          if (!resp.ok || !row?.ok) throw new Error(row?.error || body.error || `${resp.status}`);
          if (resEl) resEl.innerHTML = `已写入 <code>${escapeHTML(row.output)}</code>（${fmtInt(row.bytes)} 字节）`;
          if (prevEl && body.preview_url) {
            prevEl.href = body.preview_url;
            prevEl.classList.remove("hidden");
          }
        } catch (err) {
          if (resEl) resEl.textContent = `双语导出失败：${err.message}`;
        } finally {
          $$("[data-unit-bilingual]").forEach((b) => { b.disabled = false; });
        }
      });
    });

    $$(".cmp-font button").forEach((button) => {
      button.addEventListener("click", () => {
        cmpState.fontSize = button.dataset.font;
        $$(".cmp-font button").forEach((item) => item.classList.toggle("active", item === button));
        const body = $("#compare-body");
        body.classList.remove("font-s", "font-m", "font-l");
        body.classList.add(`font-${cmpState.fontSize}`);
      });
    });

    const body = $("#compare-body");
    body.addEventListener("click", onBodyClick);
    body.addEventListener("mouseup", onBodyMouseUp);
    body.addEventListener("input", onBodyInput);
    body.addEventListener("change", onBodyInput);
    body.addEventListener("keydown", onBodyKeydown);

    // 段落直达（如从批量质检中心 ?pid=p0042 跳转）或提示继续上次阅读位置
    const savedPid = loadReadPos(slug, unit);
    if (cmpState.initialPid && document.getElementById(`row-${cmpState.initialPid}`)) {
      const targetPid = cmpState.initialPid;
      cmpState.initialPid = "";
      requestAnimationFrame(() => {
        setFocusedParagraph(targetPid, true);
        const rowEl = document.getElementById(`row-${targetPid}`);
        rowEl?.classList.add("cmp-flash");
        setTimeout(() => rowEl?.classList.remove("cmp-flash"), 2200);
        setStatus(`已直达质检定位段落 ${targetPid}。`, "ok");
      });
    } else if (savedPid && savedPid !== "p0001" && document.getElementById(`row-${savedPid}`)) {
      const resumeBtn = $("#cmp-resume-btn");
      if (resumeBtn) {
        resumeBtn.textContent = `继续上次阅读 (${savedPid})`;
        resumeBtn.classList.remove("hidden");
        resumeBtn.addEventListener("click", () => {
          setFocusedParagraph(savedPid, true);
          resumeBtn.classList.add("hidden");
        });
      }
    }
  }

  async function render(ctx, slug, unit, options = {}) {
    closePopover();
    setImmersiveMode(false);
    cmpState.ctx = ctx;
    cmpState.initialPid = options?.pid || "";
    cmpState.openDrawers.clear();
    cmpState.openRawEditors.clear();
    cmpState.openDiffs.clear();
    cmpState.openPolish.clear();
    cmpState.draftOverrides.clear();
    cmpState.focusedPid = null;
    cmpState.selectedSentence = null;
    cmpState.activeTermId = null;
    cmpState.dynamicHighlight = null;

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

    $("#app").innerHTML = `<section class="welcome"><h1>正在载入双栏对照…</h1><p>${escapeHTML(unit)}</p></section>`;
    try {
      const [data] = await Promise.all([
        ctx.fetchJSON(compareUrl(slug, unit)),
        loadLlmConfig(),
      ]);
      cmpState.project = project;
      cmpState.slug = slug;
      cmpState.unit = unit;
      cmpState.data = data;
      cmpState.exportPath = `exports/${unit}.tex`;
      cmpState.query = "";
      cmpState.filter = "all";
      renderPage();
    } catch (error) {
      $("#app").innerHTML = `
        <section class="welcome">
          <h1>对照数据读取失败</h1>
          <p>${escapeHTML(error.message)}</p>
          <p>请确认 <code>chapters/${escapeHTML(unit)}.tex</code> 存在且本地看板服务正在运行。</p>
          <div class="actions"><a class="btn" href="#/project/${encodeURIComponent(slug)}">返回项目</a></div>
        </section>`;
    }
  }

  window.BabelCompare = { render };
})();
