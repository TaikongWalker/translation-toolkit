const { Plugin, ItemView, PluginSettingTab, Setting, Notice, FuzzySuggestModal } = require("obsidian");

const VIEW_TYPE = "babel-translation-view";
const DEFAULT_SETTINGS = {
  serviceUrl: "http://127.0.0.1:8787",
  projectRoot: "",
};

function parseCSVRows(text) {
  const src = String(text || "").replace(/^\uFEFF/, "");
  const rows = [];
  let row = [];
  let cell = "";
  let inQuotes = false;

  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (inQuotes) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i += 1;
      row.push(cell);
      if (row.some((c) => c.trim() !== "")) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  row.push(cell);
  if (row.some((c) => c.trim() !== "")) rows.push(row);
  return rows;
}

function parseCSV(text) {
  const rows = parseCSVRows(text);
  if (!rows.length) return [];
  const header = rows.shift().map((cell) => cell.trim());
  return rows.map((cells) => {
    const obj = {};
    header.forEach((key, index) => {
      if (key) obj[key] = (cells[index] || "").trim();
    });
    return obj;
  });
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

class TermModal extends FuzzySuggestModal {
  constructor(app, terms) {
    super(app);
    this.terms = terms;
    this.setPlaceholder("输入原文或译名，回车复制");
  }

  getItems() {
    return this.terms;
  }

  getItemText(item) {
    return `${item.source} → ${item.target}`;
  }

  onChooseItem(item) {
    const value = item.target || item.source;
    navigator.clipboard.writeText(value).then(
      () => new Notice(`已复制：${value}`),
      () => new Notice(`译名：${value}`)
    );
  }
}

class BabelSettingTab extends PluginSettingTab {
  constructor(app, plugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display() {
    const { containerEl } = this;
    containerEl.empty();
    containerEl.createEl("h2", { text: "Babel Translation" });

    new Setting(containerEl)
      .setName("本地服务地址")
      .setDesc("看板服务，默认 http://127.0.0.1:8787")
      .addText((text) =>
        text
          .setPlaceholder("http://127.0.0.1:8787")
          .setValue(this.plugin.settings.serviceUrl)
          .onChange(async (value) => {
            this.plugin.settings.serviceUrl = value.trim().replace(/\/+$/, "");
            await this.plugin.saveSettings();
          })
      );

    new Setting(containerEl)
      .setName("项目目录")
      .setDesc("相对 vault 根目录，例如 projects/underworld；留空表示 vault 根目录")
      .addText((text) =>
        text
          .setPlaceholder("projects/underworld")
          .setValue(this.plugin.settings.projectRoot)
          .onChange(async (value) => {
            this.plugin.settings.projectRoot = value.trim().replace(/^\/+|\/+$/g, "");
            await this.plugin.saveSettings();
            this.plugin.refreshViews();
          })
      );

    containerEl.createEl("p", {
      text: "需要先启动：python scripts/dashboard_server.py --workspace <工作区>",
      cls: "setting-item-description",
    });
  }
}

class TranslationView extends ItemView {
  constructor(leaf, plugin) {
    super(leaf);
    this.plugin = plugin;
  }

  getViewType() {
    return VIEW_TYPE;
  }

  getDisplayText() {
    return "翻译工作台";
  }

  getIcon() {
    return "book-open";
  }

  async onOpen() {
    await this.render();
  }

  async read(path) {
    try {
      if (!(await this.app.vault.adapter.exists(path))) return null;
      return await this.app.vault.adapter.read(path);
    } catch (error) {
      return null;
    }
  }

  projectPath(name) {
    const root = this.plugin.settings.projectRoot;
    return root ? `${root}/${name}` : name;
  }

  async load() {
    const metaText = await this.read(this.projectPath("project.json"));
    const progressText = await this.read(this.projectPath("notes/progress.csv"));
    const termsText = await this.read(this.projectPath("glossary/terms.csv"));
    if (!metaText && !progressText) return null;

    let meta = {};
    try {
      meta = metaText ? JSON.parse(metaText) : {};
    } catch (error) {
      meta = {};
    }
    const rows = progressText ? parseCSV(progressText) : [];
    const terms = termsText ? parseCSV(termsText).length : 0;
    const counts = {};
    let chars = 0;
    for (const row of rows) {
      const status = row.status || "未译";
      counts[status] = (counts[status] || 0) + 1;
      chars += Number.parseInt(row.zh_chars || "0", 10) || 0;
    }
    const root = this.plugin.settings.projectRoot || this.app.vault.getName();
    const slug = meta.slug || root.split("/").filter(Boolean).pop() || root;
    return { meta, rows, terms, counts, chars, slug };
  }

  openUrl(url) {
    window.open(url, "_blank");
  }

  async render() {
    const root = this.contentEl;
    root.empty();
    root.addClass("babel-view");

    const data = await this.load();
    const header = el("div", "babel-header");
    const title = el("div");
    title.appendChild(el("h2", null, "翻译工作台"));
    title.appendChild(el("div", "babel-sub", data ? `${data.meta.title || data.slug} · ${this.plugin.settings.projectRoot || "vault 根目录"}` : "未找到项目"));
    header.appendChild(title);
    const refresh = el("button", "babel-btn", "刷新");
    refresh.addEventListener("click", () => this.render());
    header.appendChild(refresh);
    root.appendChild(header);

    if (!data) {
      const help = el("div", "babel-empty");
      help.appendChild(el("p", null, "没有找到 project.json 或 notes/progress.csv。"));
      help.appendChild(el("p", "babel-muted", "在设置里填写项目目录，例如 projects/underworld，并确认文件在 vault 内。"));
      const open = el("button", "babel-btn", "打开看板");
      open.addEventListener("click", () => this.openUrl(this.plugin.settings.serviceUrl));
      help.appendChild(open);
      root.appendChild(help);
      return;
    }

    const cards = el("div", "babel-cards");
    const addCard = (label, value, hint) => {
      const card = el("div", "babel-card");
      card.appendChild(el("span", "babel-label", label));
      card.appendChild(el("strong", null, String(value)));
      if (hint) card.appendChild(el("small", null, hint));
      cards.appendChild(card);
    };
    addCard("单元", data.rows.length, "个");
    addCard("译文汉字", data.chars.toLocaleString("zh-CN"), "");
    addCard("术语", data.terms, "条");
    addCard("状态", Object.keys(data.counts).length, Object.entries(data.counts).map(([k, v]) => `${k} ${v}`).join(" · "));
    root.appendChild(cards);

    const actions = el("div", "babel-actions");
    const dashboard = el("button", "babel-btn primary", "打开看板");
    dashboard.addEventListener("click", () => this.openUrl(this.plugin.settings.serviceUrl));
    actions.appendChild(dashboard);
    const compare = el("button", "babel-btn", "打开当前项目对照");
    const first = data.rows.find((row) => row.status && row.status !== "未译");
    compare.addEventListener("click", () => {
      if (!first) {
        new Notice("没有已译单元");
        return;
      }
      this.openUrl(`${this.plugin.settings.serviceUrl}/#/compare/${encodeURIComponent(data.slug)}/${encodeURIComponent(first.unit)}`);
    });
    actions.appendChild(compare);
    root.appendChild(actions);

    const table = el("table", "babel-table");
    const thead = el("thead");
    const headRow = el("tr");
    ["单元", "状态", "汉字", ""].forEach((label) => headRow.appendChild(el("th", null, label)));
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = el("tbody");
    for (const row of data.rows) {
      const tr = el("tr");
      tr.appendChild(el("td", "babel-unit", row.unit || "—"));
      const status = el("td");
      const badge = el("span", "babel-badge", row.status || "—");
      badge.dataset.status = row.status || "";
      status.appendChild(badge);
      tr.appendChild(status);
      tr.appendChild(el("td", "babel-num", Number.parseInt(row.zh_chars || "0", 10).toLocaleString("zh-CN")));
      const action = el("td");
      const open = el("button", "babel-btn small", "对照");
      open.addEventListener("click", () => {
        this.openUrl(`${this.plugin.settings.serviceUrl}/#/compare/${encodeURIComponent(data.slug)}/${encodeURIComponent(row.unit)}`);
      });
      action.appendChild(open);
      tr.appendChild(action);
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    root.appendChild(table);
  }
}

class BabelTranslationPlugin extends Plugin {
  async onload() {
    await this.loadSettings();
    this.registerView(VIEW_TYPE, (leaf) => new TranslationView(leaf, this));
    this.addRibbonIcon("book-open", "打开翻译工作台", () => this.activateView());
    this.addCommand({
      id: "open-translation-workbench",
      name: "打开翻译工作台",
      callback: () => this.activateView(),
    });
    this.addCommand({
      id: "open-translation-dashboard",
      name: "在浏览器打开看板",
      callback: () => window.open(this.settings.serviceUrl, "_blank"),
    });
    this.addCommand({
      id: "open-current-unit-compare",
      name: "打开当前单元的对照页",
      callback: () => this.openCurrentUnit(),
    });
    this.addCommand({
      id: "lookup-translation-term",
      name: "查术语并复制译名",
      callback: async () => {
        const terms = await this.loadTerms();
        if (!terms.length) {
          new Notice("没有找到 glossary/terms.csv");
          return;
        }
        new TermModal(this.app, terms).open();
      },
    });
    this.addSettingTab(new BabelSettingTab(this.app, this));
  }

  onunload() {
    this.app.workspace.detachLeavesOfType(VIEW_TYPE);
  }

  async activateView() {
    const { workspace } = this.app;
    let leaf = workspace.getLeavesOfType(VIEW_TYPE)[0];
    if (!leaf) {
      leaf = workspace.getRightLeaf(false) || workspace.getLeaf(true);
      await leaf.setViewState({ type: VIEW_TYPE, active: true });
    }
    workspace.revealLeaf(leaf);
  }

  async loadTerms() {
    const root = this.settings.projectRoot;
    const path = root ? `${root}/glossary/terms.csv` : "glossary/terms.csv";
    try {
      if (!(await this.app.vault.adapter.exists(path))) return [];
      const text = await this.app.vault.adapter.read(path);
      return parseCSV(text)
        .filter((row) => row.source)
        .map((row) => ({ source: row.source, target: row.target || "" }));
    } catch (error) {
      return [];
    }
  }

  async openCurrentUnit() {
    const file = this.app.workspace.getActiveFile();
    if (!file) {
      new Notice("没有打开的文件");
      return;
    }
    const match = file.path.match(/(?:^|\/)(?:chapters|source)\/([^/]+)\.(?:tex|md)$/);
    if (!match) {
      new Notice("当前文件不在 chapters/ 或 source/ 下");
      return;
    }
    const root = this.settings.projectRoot;
    const slug = root ? root.split("/").filter(Boolean).pop() : this.app.vault.getName();
    window.open(`${this.settings.serviceUrl}/#/compare/${encodeURIComponent(slug)}/${encodeURIComponent(match[1])}`);
  }

  refreshViews() {
    for (const leaf of this.app.workspace.getLeavesOfType(VIEW_TYPE)) {
      if (leaf.view instanceof TranslationView) leaf.view.render();
    }
  }

  async loadSettings() {
    this.settings = Object.assign({}, DEFAULT_SETTINGS, await this.loadData());
  }

  async saveSettings() {
    await this.saveData(this.settings);
  }
}

module.exports = BabelTranslationPlugin;
