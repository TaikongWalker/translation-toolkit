# 翻译工作台看板

本地翻译工作台看板：扫描 `<workspace>/projects/`，展示项目进度、工作量与首译/复核成本预估；同时提供双栏词句联动对照编辑器（`compare.js`：划词查术语与平行语料、双向词级高亮、行内 `〔译注〕` 徽章与段落下方展开式注释编辑、单段实时质检、章节状态推进、备份快照对比还原与键盘流导航）、新项目导入以及 Pandoc 多格式成书导出。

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
