# 语义波弦精准检索引擎（Semantic Wave-Chord Retrieval Engine）

面向中文法律条文与规范性文本的**本地离线、可解释多轨检索引擎**（Phase 1 核心引擎 v1.1 + Phase 2 可视化 Web 演示界面）。系统在单机纯 CPU 环境下运行，通过「四轨波弦表征 + 高维 Box 峰谷包络 + 五态命题相位软融合 + L3 交叉编码器验证」三级流水线，在保持低延迟与高召回的同时，将否定/例外条款误判率压降至同款重排基线的一半。

---

## 用鼠标上传资料测试

启动 Web 服务后打开 [资料测试台](http://127.0.0.1:8088/lab)，也可从首页点击 **上传资料测试**。测试台可单独运行，无需建库或下载向量模型。在仓库根目录、已激活的虚拟环境中运行以下命令。

```bash
python -m pip install -r requirements-execution.txt 'fastapi>=0.110' 'uvicorn>=0.29' 'python-multipart>=0.0.9'
python web/build_lab_libs.py
python -m uvicorn web.server:app --host 127.0.0.1 --port 8088
```

- **原文检索** 支持选择或拖入 PDF、DOCX、TXT 和 Markdown，也可以粘贴文字。输入问题或关键词，点选段落回到提取的原文。可在多份文档中检索或选定一份。此处使用本地词语、数字和短语匹配，未调用 BGE 或大模型。测试资料不写入长期语料库。
- **规则核验** 接受 [v3.1 请求 JSON](examples/claims)，展示分支、最小证据路径和待补查字段。可点“调整事实”切换已声明的取值或去掉记录，模拟结果可下载，原始请求可还原。普通文档需要先整理成结构化请求才能作规则判断。
- **快速体验** 可直接点“定金比例核验”，将实交额从 200000.01 元改为 200000 元，查看结论翻转。也可以试试“冲突证据识别”，取消非检修记录 M，观察结论从冲突变成未知。

文档只在浏览器内提取和检索，刷新后清空。服务版核验时将选中的 JSON 发给同一服务的 `/api/verify`。每份普通文档最多 10 MiB，JSON 最多 1 MiB，最多 20 份、合计 600 万字符。PDF 上限 200 页，仅提取文字层，扫描件需要先 OCR。DOCX 仅读取正文。支持 UTF-8 纯文本及 GB18030 回退，JSON 要求 UTF-8。

### 打包单文件离线版

```bash
python web/build_lab_libs.py
python web/build_lab.py dist/semwave-lab.html
node --test tests/lab-*.test.cjs
```

第一条命令从 npm 下载固定版本的 PDF.js 并校验 SHA-512，资源及许可保存在本地。只在服务上使用 TXT、MD、DOCX 或 JSON 时可以跳过它。第二条命令把页面、解析器、示例和许可打包在一起。将 HTML 下载后用新版 Chrome 或 Edge 打开，运行时无需联网。第三条命令可选，使用 Node.js 20+ 检查浏览器计算逻辑。

离线版使用浏览器内的 BigInt 核验器，最多支持 10 条有效事实、64 个字段和有限的补全规模。超限请使用项目内的 Python 核验器。单文件模式不发送文档或 JSON。协议示例及开发指南见下文。

## 快速试用结构化规则核验

给定一条已解释的规则和带时间的记录，`verify` 会返回支持、反驳、未知或冲突，并列出依据和缺项。使用 Python 3.10 及以上版本，在仓库根目录运行以下命令即可。此路径无需下载模型或构建索引。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-execution.txt
python cli.py verify examples/claims/conflict.json
python cli.py verify examples/claims/partial.json
```

第一条请求中，25℃ 和 26℃ 两条记录在非检修日导出相反结论，返回 `CONFLICT`。第二条只移除检修记录，结果为 `UNKNOWN`，其中 26℃ 分支需要补查 `m`。检索分数不会被转换为事实。

[核验接口、数据格式与开发指南](docs/execution.md) · [五个输入样例](examples/claims) · [v3.1 请求与结果协议](semwave/execution/schemas)

---

## 一、核心原理简介

1. **L1 多通道共振粗排（四轨波弦）**
   - **轨道 1 · 句轴 DCT 谐波**：沿条文内部句子序列做 16 点重采样与正交 Type-II 离散余弦变换，分离低频主旨（0–2 阶）与高频细节（3–8 阶）。
   - **轨道 2 · 命题级相位（v1.1 软融合）**：前置脱敏「不得少于/不得超过」等数量期限边界词，细化至子句级识别「应当……，不得……」复合极性，并输出五态诊断标签（`极性一致` / `极性反转警告` / `但书例外命中` / `主体方向提示` / `条件前置提示`）。
   - **轨道 3 · 高维 Box 峰谷包络**：利用句向量、关键短语向量与块向量构建上下文点云，计算 10%–90% 分位数轴对齐包围盒，衡量查询对条文的非对称覆盖完整性（`Comp Q→D`）、纯度（`Pur D→Q`）及要件点覆盖率（`ReqCov`）。
   - **轨道 4 · 精准锚点与词汇共振**：联合 SQLite FTS5 BM25（`jieba` 分词）与法规全简称、条文号、比例、期限、金额等规范化锚点倒排索引，同时在存在同法多版本时通用优先最新生效版本。
2. **L2 包络覆盖与相位软融合**：综合 L1 共振能量、Box 完整性/纯度/要件覆盖与温和相位软权重筛选 Top-20 候选。
3. **L3 本地验证器精排**：采用 `BAAI/bge-reranker-base` 进行细粒度交叉验证，结合相位护栏与五态证据标签输出最终排序。

---

## 二、目录结构

```text
semantic-wave-demo/
├── semwave/                   # Phase 1 核心波弦检索引擎
│   ├── anchors.py             # 轨道 4：法规/条文/期限/比例/金额锚点抽取
│   ├── config.py              # 超参数与消融开关配置
│   ├── encoder.py             # 轨道 1（DCT 谐波）与轨道 3（Box 包络）计算
│   ├── execution/            # v3.1 结构化规则核验、有限域求值和最小证据路径
│   ├── engine.py              # L1/L2/L3 三级波弦检索与四组基线接口
│   ├── parser.py              # 中文法规 Markdown/TXT 结构化切分器
│   ├── phase.py               # 轨道 2：量界豁免 + 子句复合极性 + 五态相位检测
│   └── store.py               # SQLite FTS5 + NumPy 持久化与增量入库
├── web/                       # Phase 2 本地可解释 Web 演示界面
│   ├── server.py              # FastAPI REST 服务（检索/对照/语料导入/评测看板）
│   └── static/                # 纯原生离线单页应用（index.html / styles.css / app.js）
├── eval/                      # 评测集、盲测脚本与可视化图表
│   ├── queries.json           # 30 条高难度中文法律查询（10 Dev / 20 Test）
│   ├── run_benchmark.py       # 四组基线 + 六项逐轨道消融评测脚本
│   ├── plot_benchmark.py      # 中文对比图表生成脚本
│   ├── benchmark_results.json # 最新 v1.1 实测结果数据
│   └── benchmark_comparison.png
├── examples/claims/           # 可直接运行的核验请求与来源
├── tests/                     # 核验回归样例与接口测试
├── docs/                      # 核验指南与 Web 演示截图
│   ├── ui_search_compare.png
│   └── ui_benchmark.png
├── sample-laws/               # 90 份现行重点法规评测样本（Markdown）
├── cli.py                     # 规则核验、建库、单次检索与四组基线命令行工具
├── requirements.txt
└── README.md
```

---

## 三、快速安装与使用

### 1. 完整检索与 Web 环境安装

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 构建本地波弦索引

首次建库会自动拉取 `BAAI/bge-small-zh-v1.5` 并完成 90 份法规（6,374 条文块）全量编码（纯 CPU 约 113 秒，索引总占 96.9 MB；二次运行支持 SHA-256 哈希增量跳过，耗时 < 1 秒）：

```bash
python cli.py build --corpus sample-laws --index index
```

### 3. CLI 检索与四组基线对比

```bash
# 单次波弦检索（展示四轨分数、Box 覆盖率与五态相位诊断）
python cli.py query "企业破产法中债权人申报债权的期限最短和最长分别是多久" --top-k 5

# 并排对比 B1（BM25）/ B2（单点余弦）/ B3（余弦+Rerank）/ Ours（语义波弦）
python cli.py compare "民法典中什么情形下格式条款无效" --top-k 5

# 复现完整四组基线与六项逐轨道消融评测
python eval/run_benchmark.py
python eval/plot_benchmark.py
```

### 4. 启动 Phase 2 可视化 Web 演示界面

```bash
uvicorn web.server:app --host 127.0.0.1 --port 8088
```

结构化核验可直接调用 `POST /api/verify`。未建库时 `/api/health` 返回 `verification_only`。建库后首次访问需要检索引擎的接口时加载模型。

启动后在浏览器访问 `http://127.0.0.1:8088`，包含三个视图：
- **波弦精准检索与对比**：支持单视图证据分解与 **Ours vs B3 左右对照**，内置 6 条一键演示查询、四轨能量条、Box 峰谷包络仪表与五态相位徽章；
- **语料库管理与一键导入**：支持按法规名/效力类别检索清单，支持网页多选上传 `.md/.txt` 文件并秒级增量入库；
- **四组基线与消融评测看板**：直接可视化 `eval/benchmark_results.json` 的盲测指标、消融归因与典型案例对照。

---

## 四、最新盲测评测结果（v1.1，Test 集 20 条）

严格执行 **10 条 Dev 校准、20 条 Test 盲测**隔离协议（未在 Test 集做任何调参或特判）：

### 4.1 四组基线对比

| 系统 | Recall@5 | Recall@10 | MRR@10 | NDCG@5 | 否定/例外误判率 ↓ | P50 延迟 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| B1：纯 BM25（FTS5 + jieba） | 0.8000 | 0.9500 | 0.9056 | 0.8555 | 0.1500 | 2.3 |
| B2：单点余弦（`bge-small-zh-v1.5`） | 0.8750 | 0.9500 | 0.7875 | 0.7901 | 0.1500 | 124.0 |
| B3：单点余弦 + `bge-reranker-base` | **0.9500** | **0.9750** | **0.9750** | **0.9577** | 0.1000 | 1,300.1 |
| **Ours：完整语义波弦（v1.1）** | 0.8750 | 0.9250 | 0.9000 | 0.8799 | **0.0500** | 1,324.6 |
| *参考：Ours（w/o L3，纯 L1+L2）* | *0.8750* | ***0.9750*** | *0.8938* | *0.8677* | *0.1000* | *136.5* |

### 4.2 六项逐轨道消融归因（Test 集）

| 消融配置 | Recall@5 | Recall@10 | MRR@10 | NDCG@5 | 否定/例外误判率 ↓ |
|---|---:|---:|---:|---:|---:|
| **Ours（完整语义波弦 v1.1）** | 0.8750 | 0.9250 | 0.9000 | 0.8799 | **0.0500** |
| w/o BM25 | 0.8750 | 0.9000 | 0.8167 | 0.8248 | 0.0500 |
| w/o DCT 谐波 | 0.8750 | 0.9000 | 0.8750 | 0.8664 | 0.0500 |
| w/o 锚点轨 | 0.8750 | 0.9250 | 0.9000 | 0.8781 | 0.0500 |
| w/o Box 峰谷包络 | 0.8500 | 0.8750 | 0.9250 | 0.8848 | 0.0500 |
| w/o L3 验证器 | 0.8750 | 0.9750 | 0.8938 | 0.8677 | 0.1000 |
| w/o 命题相位 | 0.9500 | 0.9750 | 0.9250 | 0.9172 | 0.1000 |

---

## 五、Web 演示界面预览

### 主界面：Ours vs B3 左右对照与波弦证据卡片
![主界面左右对照与波弦证据卡片](docs/ui_search_compare.png)

### 评测看板：四组基线与逐轨道消融可视化
![四组基线与消融评测看板](docs/ui_benchmark.png)
