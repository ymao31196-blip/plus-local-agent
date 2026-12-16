# PLA Discovery Benchmark v1 — Installed Runtime Baseline

- Captured: 2026-11-26
- Runtime: installed PLA Desktop through PLA_TEST MCP
- Dataset: 100 curated relevance-labelled queries
- Search mode: read-only; top 10 component results and Skill metadata captured
- No tools were executed; no source code, configuration, or provider state was changed by the benchmark.

## Component retrieval

- Positive queries: 98; negative queries: 2
- Precision@1 on positive queries: 76.5%; Recall@1: 65.8%
- Precision@3 on positive queries: 31.6%; Recall@3: 81.6%
- Micro Recall@5: 81.6%; Macro Recall@5: 82.7%
- Precision@5 on positive queries: 19.0%; MRR@5: 0.810
- Multi-intent exact coverage@5: 56.3% (16 multi-label queries)
- Negative-query false-positive rate: 50.0% (1/2)

## Skill retrieval

- Positive queries: 23; negative queries: 77
- Precision@1 on positive queries: 69.6%; Recall@1: 61.5%
- Precision@3 on positive queries: 27.5%; Recall@3: 73.1%
- Micro Recall@5: 73.1%; Macro Recall@5: 73.9%
- Precision@5 on positive queries: 16.5%; MRR@5: 0.717
- Negative-query false-positive rate: 15.6% (12/77)

## Top-K observation

For this benchmark's current relevance labels, top-3 already captures all relevant component and Skill results found in top-5 and top-10. Expanding from 3 to 5 or 10 increases the candidate list without improving measured recall. This should be rechecked after label adjudication; it is not yet a reason to change the public default.

## Lowest-recall categories

- excel-analysis: 0.0% (1 positive queries)
- data-visualization: 0.0% (1 positive queries)
- browser-search: 0.0% (1 positive queries)
- skill-github: 0.0% (1 positive queries)
- word-writing: 50.0% (4 positive queries)
- ppt-creation: 50.0% (1 positive queries)
- ppt-design: 50.0% (2 positive queries)
- ppt-export: 50.0% (1 positive queries)
- excel-chart: 50.0% (2 positive queries)
- pdf-extraction: 50.0% (1 positive queries)
- process-execution: 50.0% (2 positive queries)
- transaction-write: 50.0% (1 positive queries)

## Component misses

- #6: Rewrite this thesis chapter in concise academic English | missed: office.word | top-5: (none)
- #8: 润色文献综述，保留原有论点和引文证据 | missed: office.word | top-5: (none)
- #12: 根据项目材料创建一份阶段汇报PPT | missed: office.word | top-5: office.ppt, office.ppt-content
- #19: Make slide titles and subtitles consistent across the whole presentation | missed: office.ppt-content | top-5: office.ppt
- #21: 将PPT演示文稿导出为PDF文件 | missed: office.shared | top-5: office.ppt, pdf.documents, office.ppt-content, core.files, office.pdf-assets
- #25: 根据风电功率时间序列计算月度统计指标 | missed: office.excel | top-5: runtime.process
- #32: 制作储能SOC变化的柱状图并标注上下限 | missed: office.excel | top-5: (none)
- #36: 提取PDF报告第3页的正文文本 | missed: markitdown.conversion | top-5: core.files, office.pdf-assets, pdf.documents
- #41: Extract figures and experimental setup images from research paper PDFs | missed: office.pdf-assets | top-5: (none)
- #49: 将CSV中的风速时间序列绘制为折线图并保存PNG | missed: runtime.process | top-5: (none)
- #60: 从之前生成的报告中定位图表对应的源文件 | missed: core.workspace | top-5: core.files, office.ppt-content
- #64: 在指定Conda环境中运行pytest并检查测试结果 | missed: runtime.process | top-5: (none)
- #66: 找出当前占用指定TCP端口的进程 | missed: windows-management.system | top-5: core.network, runtime.process
- #73: 搜索最新的BGE-M3多语言Embedding模型资料 | missed: browser.web | top-5: (none)
- #86: 准备一组带SHA256校验的多文件原子修改 | missed: core.transactions | top-5: core.files
- #89: 把本地生成的文件导出为MCP ResourceLink | missed: core.artifacts | top-5: core.files
- #91: 卸载旧版本软件并安装替代版本，同时迁移配置 | missed: software-migration.migration | top-5: (none)
- #92: 把GitHub README中的行内公式和块公式改成兼容格式 | missed: core.files | top-5: office.excel
- #96: Find figures and charts in documents that can support a presentation slide | missed: office.pdf-assets, office.ppt-content | top-5: office.ppt, qmd-pilot.other
- #100: Write a Python script that calculates RRF scores and run its unit tests | missed: core.files | top-5: runtime.process

## Skill misses

- #1: 优化这篇论文的中文表达，去掉重复和空洞套话 | missed: academic-writing, humanize-writing | top-5: (none)
- #5: 在论文中插入参考文献并统一格式 | missed: academic-writing | top-5: (none)
- #8: 润色文献综述，保留原有论点和引文证据 | missed: academic-writing | top-5: humanize-writing
- #38: 从PDF中截取指定图表区域并保存为图片 | missed: document-asset-retrieval | top-5: (none)
- #94: 检查现有Skill的描述、适用范围和触发条件是否准确 | missed: skill-authoring | top-5: (none)
- #95: 从PDF和Word资料中找出可复用的实验装置图片 | missed: document-asset-retrieval | top-5: (none)

## Interpretation and caveats

- Labels are curated relevance judgments, not exclusive tool-selection instructions. Review borderline labels before using the dataset as a permanent release gate.
- Empty expected labels are intentional negative cases; any returned component or Skill is counted as a false positive.
- Precision@5 uses a fixed denominator of five. Both positive-only and all-query precision are reported.
- Recall is measured on the top five, while the full top-ten result is retained for later reranking experiments.
- This first run is a single-pass baseline. Latency P50/P95, repeated-run stability, and result determinism are not yet measured.
- The development checkout already contained 51 pre-existing modified/untracked files before this work. This benchmark adds new documentation artifacts only and does not claim that the installed runtime equals the current source checkout.

## Artifacts

- `discovery_benchmark_v1.json`: 100 cases and relevance labels.
- `discovery_baseline_20261126.json`: merged raw results and computed metrics.
- `discovery_baseline_20261126_batch_01.json` through `_batch_10.json`: immutable per-batch captures.
- `discovery_benchmark_report_20261126.md`: this report.