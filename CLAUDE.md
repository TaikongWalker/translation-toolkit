# 翻译工作区 · AI 协作约定

本目录是书籍/长文翻译工作区。每次会话开始，先读本文件，再按任务读 `docs/` 对应文档。

## 语言与角色

- 所有解释、审校记录、提交说明用**中文**；术语、代码、LaTeX 命令保留原文。
- 默认翻译方向：英文 → 简体中文；项目可在 `project.json` 覆盖。
- 你是译者/审校，不是作者：不增写、不删减、不替作者补充观点。

## 开始任何翻译任务前

1. 读项目 `notes/context.md`（背景卷宗）与 `notes/style.md`（风格表）。
2. 读 `glossary/terms.csv`；**术语表是唯一权威**。
3. 读 `docs/01-工作流.md` 的对应阶段与质量门。
4. 确认当前章节状态（`notes/progress.csv`），不要跳过审校直接润色。

## 硬性规则

- **不得修改 `source/`**：原文档案只读。需要清洗时复制到别处。
- **新术语先入表**：任何原文概念、人名、地名、机构、作品，先在 `glossary/terms.csv` 定名（`status=final` 或至少 `draft`），再写进译文。
- **已定名术语不得临时改译**；确需改，按 `notes/decisions.md` 的流程：改表 → 旧译入 `forbidden` → 全局替换 → 记录。
- **原书脚注全部保留**，每章从 1 重新编号，与原文对应；译者注用 `\zhu{}`（独立“译注”编号），不要用 `\footnote{译者注：…}`。
- **图注、表注、图内文字说明、来源行都要译**；图号沿用原书。
- **不合并、不删除脚注**；不把长引文改成转述。
- 未确定处写 `%% TODO: 原因` 或 `\todo{…}`，不要硬译；终检前清零。
- 不把英文长句一律拆成短句；保留限定语、逻辑层级、反讽的延迟效果。
- **粗话、感叹词、俚语与英语成语必须译出灵动的中文口语神韵**：严禁把 `holy shit` 直译成“神圣的狗屎”、`for God's sake` 译成“看在上帝的份上”、`kiss my ass` 译成“亲我屁股”、`every X in the book` 译成“书里每一种 X”，也尽量避免“见鬼”“该死的”“我的上帝”等老式译制腔；按人物身份换成“我操”“拜托/求你了”“滚一边去”“天下所有的 X”等自然表达（详见 `docs/02-翻译规范.md` §8.4）。
- 中文标点全角；引号“”；破折号——；省略号……；不手打中英文间空格。

## 文件约定

- 一章一个文件：`chapters/chNN.tex`，只写正文，不写导言区。
- 章节文件按文件名自然排序，由 `prepare.py` 生成 `generated/chapters.tex`，不要手改该文件。
- 结论用 `\chapter*{结论}` + `\addcontentsline`，不参与编号。
- `generated/` 下所有文件由脚本生成，不要手改。
- 元数据只改 `project.json`；术语只改 `glossary/terms.csv`；决策只记 `notes/decisions.md`。
- 图片放 `figures/`；可直接引用 `source/images/`。

## 常用命令

```powershell
# 在项目目录
python ..\..\scripts\build.py --project .            # 生成 + 编译 + 检查（跨平台）
..\..\scripts\build.ps1 -Clean -Open                 # PowerShell 完整重编并打开
python ..\..\scripts\check.py --project . --summary
python ..\..\scripts\progress.py --project . --detail
python ..\..\scripts\estimate.py --project . --detail
python ..\..\scripts\term_candidates.py --project .
python ..\..\scripts\prepare.py --project .
python ..\..\scripts\export.py --project . --format epub

# 在工作区根目录
python -m unittest discover -s tests -v              # 运行结构、宏与看板回归测试
```

- 构建成功看 `dist/<slug>.pdf`；PDF 被占用时会写时间戳副本。
- 质量检查退出码：0 无错误，1 有阻断性错误（A2/A4/A5/A6/A11/A12）。

## Git 提交与远端同步规范（强制）

本工作区包含**三个独立 Git 仓库**，每次完成工具改造、插件同步、单章精修或质检里程碑后，必须立即检查并同步推送，**禁止长期积压未推的本地改动**：

| 目录 | 远程仓库 | 职责边界 |
|---|---|---|
| `.`（工作区根） | `https://github.com/TaikongWalker/translation-toolkit.git` | 工具链（`dashboard/`、`scripts/`、`launcher/`、`obsidian/`、`docs/`、`templates/`、`tests/`）；**不含** `projects/` 书稿与 `dashboard/llm_config.json` |
| `projects/underworld/` | `https://github.com/TaikongWalker/underworld-translation.git` | 《地下世界》全书译稿、术语表、备份与精修进度队列 |
| `plugins/dsh-babel-notes/` | `https://github.com/TaikongWalker/dsh-babel-notes.git` | DSH 翻译工作流插件（新提交保留规定的两条 `Co-Authored-By`） |

**执行清单**：
1. 交付前统一检查三库状态：`git status -sb`、`git -C projects/underworld status -sb`、`git -C plugins/dsh-babel-notes status -sb`。
2. 提交前先跑通 `python -m unittest discover -s tests -v`（工具链）或 `python scripts/check.py --project <proj> --summary`（译稿）。
3. 提交后立即 `git push` 到对应仓库的 `origin/main`；严禁把 `projects/` 书稿推入 `translation-toolkit.git`，严禁提交密钥文件。

## 质量门（简化版）

| 阶段 | 必须做到 |
|---|---|
| 通读 | 每章摘要、核心概念、风险清单写进 `context.md` |
| 术语 | 核心词 100% 定名；禁用变体登记 |
| 初译 | 段落/脚注/图数量与原文一致；无未处理 TODO |
| 审校 | 漏译、反义、数字/事实错误为零 |
| 润色 | 朗读通过；无翻译腔；风格与 `style.md` 一致 |
| 终检 | `check.py` 无错误；PDF 目视检查通过 |

## 项目状态

- `projects/everything-was-forever/` — Yurchak 专著。原文已抽取（15 文件、117k 词、376 注、23 图）；**正文第 1—7 章与结论已全部初译完成**（186,665 字，原注 376/376，23 图），致谢与献词已译；术语表 212 条（211 条 final，仅 Generation P 待定）；PDF 377 页（含参考文献与索引）；正文、结论、致谢已完成双语审校、单语润色与文本终检。下一步：确认版权/出版社信息，终版定稿。
- `projects/leeds-cybernetic-fugue/` — Leeds 论文，版本 0.9 校样，59 页；待补译者署名与版权后升 1.0。
- `projects/acid-communism/` — Mark Fisher / Matt Colquhoun, *Acid Communism*（Radical Reprint #13, 2020；Anti-Copyright）。原稿归档于 `source/original/`；导读与 Fisher 未完成导论完成初译、独立审校与润色，版本 0.3，37 页。
- `projects/simple-macroeconomics-ai/` — Daron Acemoglu, *The Simple Macroeconomics of AI*（NBER WP 32487, 2024）。全文（正文 4 节、在线附录、33 条脚注、3 图、2 表）初译完成，28,267 字；术语 94 条；版本 0.2，PDF 80 页。已过自动检查与独立双语复核（A 类零），待单语润色。
- `projects/ai-mass-unemployment-ubi/` — Frank Schmid, *Artificial Intelligence, Mass Unemployment, and the Optimal Financing of Universal Basic Income*（2026-11-08 版）。全文（10 节、附录 A—C、25 条脚注、2 图、4 表）初译完成，24,173 字；术语 157 条；版本 0.2，PDF 101 页。已过自动检查与独立双语复核（修订阈值符号及 2 项术语），待单语润色。
- `projects/white-noise/` — Don DeLillo, *White Noise*（Viking, 1985）。PDF 转档抽取为 40 章、101,270 词；40/40 章已完成初译、审校、单语润色与终检（154,109 汉字），术语 158 条（136 final），译者署名“太空行者”；版本 1.0，PDF 331 页，`check.py` 0 错误 0 警告。
- `projects/underworld/` — Don DeLillo, *Underworld*（Scribner, 1997）。MOBI 经 KindleUnpack 抽取，35 个文件、274,106 词；术语 370 条（368 final）；脚注 119 条（均为译者所加）；全书 34 个单元初译、审校、润色完成（约 413,000 字，序章至结论，含致谢与献词）；`ch03-01`、`ch03-03` 页序/残句已按原文复位；PDF 793 页，版本 1.0，`check.py` 零错误；已完成七轮全书行文顺化（清理英文语序、翻译腔与朗读卡点）；译者署名“太空行者”；待确认版权与出版信息。对照阅读与段落编辑用看板（`http://127.0.0.1:8787/`）。转换器见 `scripts/mobi_extract.py`。
- `plugins/dsh-babel-notes/` — 巴别记 DSH 翻译工作流插件，npm 包 `dsh-babel-notes@0.1.1`。**该仓库的提交信息统一保留两条 `Co-Authored-By`：Claude Code 与 DeepSeek；不改写已有提交历史，新提交按此追加。**

## 环境注意

- PowerShell 5.1 读取无 BOM 的 UTF-8 脚本会按 GBK 解码，导致中文注释破坏语法。**修改 `scripts/*.ps1` 后必须保存为 UTF-8 with BOM**。
- Python 脚本用标准库，运行时建议 `python -I`；需要第三方库（如 PyMuPDF 预览）时用非隔离模式。
- 编译必须 XeLaTeX；不要用 pdfLaTeX。
- 系统 Noto SC 是可变字体，xdvipdfmx 无法嵌入；正文用 SimSun/SimHei。
