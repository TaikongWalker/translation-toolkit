# 翻译工作台看板

本地看板，扫描 `<workspace>/projects/`，展示项目进度、工作量和剩余首译成本；附带段落级对照阅读与编辑。

概览与详情只读；只有对照页的“保存段落”和“导出”会写入项目目录。

## 启动

在工作区根目录运行：

```powershell
python scripts/dashboard_server.py --workspace .
```

打开 `http://127.0.0.1:8787/`。默认只绑定本机。

指定其他工作区：

```powershell
python scripts/dashboard_server.py --workspace D:\path\to\workspace --port 8787
```

## 静态导出

```powershell
python scripts/dashboard_server.py --workspace . --export dashboard/data.json
```

然后用任意静态文件服务器打开 `dashboard/`。看板会优先请求 `/api/data`，失败后读取同目录的 `data.json`。

## 示例数据

- `?demo=1`：加载 `demo-data.json`，用于预览界面。
- `?fixture=empty`：空工作区。
- 示例数据顶部会显示提示，不会和真实数据混合。

## 模型价格

```powershell
python scripts/fetch_pricing.py
```

从 models.dev 拉取文本模型价格，生成 `dashboard/pricing.json`。详情页“模型价格预设”支持按模型或提供商搜索；选中后自动填入首译和复核单价。缓存文件不入库，价格以 models.dev 和厂商页面为准。

## 工作区结构

看板只依赖以下结构，缺文件时会降级并显示提示：

```text
workspace/
└─ projects/
   └─ <slug>/
      ├─ project.json          # 书名、作者、版本
      ├─ notes/progress.csv    # 单元、状态、中文字数
      ├─ source/manifest.csv   # 逐章词数（可选）
      ├─ chapters/*.tex        # 译文（可选，用于推断字数）
      └─ dist/*.pdf            # 页数（可选）
```

支持 `chNN.tex`、`chNN-MM.tex`、`conclusion.tex` 和单文件 `fulltext.md`。

## 项目详情

详情页按“单元与进度 / 审校 / 成本与工时 / 数据”四个标签分组，默认进入单元表；标签状态写入 URL，刷新后保持。

## 对照阅读与编辑

在项目详情页的单元表点“对照”，进入 `#/compare/<project>/<unit>`：

- 左原文、右译文，按段成行对齐；点中文句高亮对应英文句，反之亦然。
- 中英句数不一致时按比例映射，行尾标注“比例对齐”，不假装精确。
- 每段可单独编辑并保存；保存只替换该段正文，保留章节结构。
- 首次保存前把原文件备份到 `notes/archive/<unit>-pre-compare.tex`。
- 可导出 `tex` / `md` / `txt`，默认写入项目内 `exports/`；拒绝绝对路径和 `..`。

对照数据由 `scripts/align.py` 生成，按需重建并写入 `notes/alignment/<unit>.json`。

### 本地 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/alignment?project=<slug>&unit=<unit>` | 段落/句级对齐数据 |
| POST | `/api/paragraph` | `{project, unit, id, target}`，保存单段 |
| POST | `/api/export` | `{project, unit, format, path}`，导出单元 |

写接口只在本地服务模式可用；静态导出模式仍是只读。

## 成本估算

前端按以下公式即时计算：

```text
剩余译文汉字 = 剩余原文词数 × cjk_per_word
输入 token   = 剩余原文词数 × tokens_per_word
输出 token   = 剩余译文汉字 × tokens_per_char
成本         = 输入 token / 1e6 × price_in + 输出 token / 1e6 × price_out

复核输入 token = 已译原文词数 × tokens_per_word + 已译汉字 × review_input_per_char
复核输出 token = 已译汉字 × review_output_ratio
复核成本       = 复核输入 token / 1e6 × review_price_in
               + 复核输出 token / 1e6 × review_price_out
```

单价由用户输入，不内置厂商价格；首译成本只含剩余首译，复核成本只含已译部分，均不含多轮返工、事实核查与人工时间。

## 可选依赖

`pymupdf` 或 `pypdf` 用于读取 PDF 页数。未安装时页数显示为 `—`，不影响其他功能。
