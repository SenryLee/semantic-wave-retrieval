# 语义执行核心 · v3.1

一次请求只判断一条已解释的命题。上游给出规则、主体、适用范围、有限值域及可引用的事实。执行器检查结构、时间和数值，再报告所有可行证据分支以及能改变答案的缺项。检索模块继续通过 `search_wave` 返回候选条文。排名、相位标签、向量分数均不参与真值运算。

## 跑通五个样例

使用 Python 3.10+。在仓库根目录、已激活的虚拟环境中执行。

```bash
python -m pip install -r requirements-execution.txt
python cli.py verify examples/claims/room.json
python cli.py verify examples/claims/conflict.json
python cli.py verify examples/claims/partial.json
python cli.py verify examples/claims/bundles.json
python cli.py verify - < examples/claims/amount.json
```

| 输入 | 所问命题 | 预期输出 |
|---|---|---|
| [room](../examples/claims/room.json) | 第 10 日起，甲室非检修日读数达到 26℃ 时，规则对甲室值班员是否触发 | `SUPPORT`，临界值包含等号 |
| [conflict](../examples/claims/conflict.json) | 同一采样点有 25℃ 和 26℃ 两份同级记录，已知非检修 | `CONFLICT`，有正反两条充分路径 |
| [partial](../examples/claims/partial.json) | 只删除上一题的检修记录 | `UNKNOWN`，低温分支仍为假，另一支缺少检修状态 |
| [bundles](../examples/claims/bundles.json) | 一份记录为 25℃ 非检修，另一份为 27℃ 检修 | `REFUTE`，禁止跨记录拼成 27℃ 非检修 |
| [amount](../examples/claims/amount.json) | 标的额 100 万元，实交 200000.01 元，是否超过 20% | `SUPPORT`，超限 1 分 |

### 从 Python 运行

```python
from pathlib import Path
from semwave.execution import loads, verify_claim
from semwave.execution.literals import amount, exceeds_limit

data = loads(Path("examples/claims/amount.json").read_text(encoding="utf-8"))
rule = data["rules"][0]
assert rule["expr"] == exceeds_limit("百分之二十")
paid = next(f for f in data["facts"] if "D" in f["values"])
for text in ("199999.99元", "200000元", "200000.01元"):
    paid["values"]["D"]["value"] = amount(text)
    report = verify_claim(data)
    print(text, report["status"])  # REFUTE, REFUTE, SUPPORT
```

金额样例只验证比例比较。使用仓库版本 `c205f34` 的[民法典第五百八十六条](../sample-laws/法律/中华人民共和国民法典.md#L2552)，按 UTF-8 解码和 LF 换行取码点区间 `[62176,62192)`。条文为“不得超过主合同标的额的百分之二十”。实交金额、合同、角色和日期均为模拟值。上例仅用于改变观测做边界测试，实际录入新记录应提供与新值匹配的出处和时间。

采用整数分，正分母金额 M 和实交额 D 必须同币种、同合同。将比例约分为 p/q 后计算 `qD - pM > 0`。本例即 `5D - M > 0`。合同效力、违约后果和付款凭证核实需要另外的事实与规则。字面量函数只支持完整的限定短语，详见[实现](../semwave/execution/literals.py)和[边界测试](../tests/test_literals.py)。

### 从 HTTP 运行

完整工程的 `requirements.txt` 包含 Web 依赖。仅试用核验 HTTP 接口时，可在轻量环境中再安装以下依赖。

```bash
python -m pip install 'fastapi>=0.110' 'uvicorn>=0.29' 'python-multipart>=0.0.9'
python -m uvicorn web.server:app --host 127.0.0.1 --port 8088
```

```bash
curl -sS http://127.0.0.1:8088/api/verify \
  -H 'Content-Type: application/json' \
  --data-binary @examples/claims/partial.json
```

请求体为一个 UTF-8 JSON 对象。HTTP、CLI 和 Python 的返回字段相同。HTTP 保留原始字节以检测重复键。核验不会从 `source.doc` 指定的路径读文件，不写入索引。缺少检索索引时，健康检查返回 `verification_only`，核验可用，需要索引的接口返回 503。

## 数据约定

[请求协议](../semwave/execution/schemas/request.schema.json)和[响应协议](../semwave/execution/schemas/result.schema.json)使用 JSON Schema Draft 2020-12。另有[跨字段约束](../semwave/execution/contracts.py)。输入含 `spec` 字符串 `"3.1"` 和以下四项。

- `query` 指定规则族 `rule`、范围 `scope`、主体 `actor`、事件时点 `valid` 和可知截止时点 `asof`。布尔值 `complete` 必须由调用者声明。仅有 Top-k 检索结果时应填 `false`。
- `fields` 为每个单值字段声明单位和非空整数域。单位包括 `dC`（0.1℃）、`fen`（分）、`bool`（0 与 1）、`person`（人）。有限域应覆盖所有可能值或经过证明的等价代表。不可用已召回的记录推断完整值域。当前假设各字段可以独立补全。
- `rules` 中的 `expr` 支持主体匹配、同单位非零整数系数线性比较，以及非空 `all`、`any` 或一元 `not`。比较符为 `>`、`>=`、`<`、`<=`、`==`。所有数值都使用精确整数，不接收浮点字面量。
- `facts` 中每条记录的 `values` 必须整体选用。同一字段值不同即互斥。没有重叠字段的两条记录会被视作可相容。若来源陈述其实互斥，须先用共用情境字段显式编码这一约束。不同采样点应有不同的范围或字段标识。

规则与事实共用请求内唯一的 `id`。两者都带有实际有效区间 `valid`、系统可见区间 `known` 和原文出处 `source`。区间使用统一整数刻度并左闭右开，右端为 `null` 表示无上界。更正资料时关闭旧记录的可见区间，保留历史。出处的 `doc` 和 `rev` 标识原文版本，`start`、`end` 是零基 Unicode 码点半开区间。模拟原文见 [sources.json](../examples/claims/sources.json)。来源真实性、优先级、重复来源和文本解释由上游核实。

## 读懂结果

1. 按范围与双时间筛选。匹配的规则版本必须唯一。否则返回 `UNKNOWN`，原因为 `NO_VERSION` 或 `MULTI_VERSION`。输出 `rules` 和 `active` 保留筛中的标识。
2. [执行器](../semwave/execution/core.py)用极大团枚举找出所有无法再添加相容事实的分支。空记录集也有一个空分支。每个分支只补全规则实际使用的未知字段。同一字段在整棵树中共享一个值。
3. 全部补全为真记作 `T`，全假记作 `F`，其他记作 `?`。分支的 `needs` 只列出单独改变它就可能翻转结果的字段。优先检查同时存在 T、F 的 `CONFLICT`。其余含问号的情形为 `UNKNOWN`。仅含 T 或仅含 F 分别为 `SUPPORT` 和 `REFUTE`。
4. `positive` 与 `negative` 各列出所有按包含关系最小的充分证据集。路径首项为规则版本，后续事实缺少任何一项都无法单独证明该方向。每次从确定分支逐项删证得到一条最小路径，任何其他最小路径必然遗漏当前路径的至少一项，据此继续搜索。分支和路径按事实数、再按标识字典序排列。
5. 只有单一确定结论且 `complete=true` 才得到 `eligible=true`。此标志仅满足内层必要条件。不同合理读法应分别执行，上游还要检查读法覆盖、结论一致性和证据来源。输入不足时保留不确定性。

## 失败与预算

| 情况 | CLI 退出码 | HTTP | Python |
|---|---:|---:|---|
| 四态之一，包括冲突和未知 | 0 | 200 | 结果字典 |
| 非法 JSON、结构或单位 | 2 | 422 | `Invalid` |
| 资源超限 | 3 | 413 | `Limit` |
| Content-Type 错误 | 不适用 | 415 | 不适用 |

CLI 的错误写入标准错误。单次 JSON 输入最多 1 MiB，深度上限 40，节点上限 100000。单个可执行请求最多 64 条有效事实、2048 个极大分支，每次补全最多 200000 个情境。另有 50000 个搜索子集与 50000 个缓存赋值上限，累计 500 万工作量预算，计算合并字段数和求值的树节点及项数。CLI 和 HTTP 对紧凑 JSON 结果再设 4 MiB 上限。最坏情形具有组合复杂度，超限整次失败，避免截断反证。不能把执行失败转为缺证或允许发布。

## 验收

```bash
python -m compileall -q cli.py semwave web/server.py tests
python -m unittest discover -v
```

仅安装核验依赖时跳过 HTTP 测试。安装 Web 依赖和 `httpx` 后可运行全部测试。[27 条开发样例](../tests/fixtures/claims.jsonl)的 `expected` 是预设状态，`result` 是 v3.1 独立穷举程序的完整快照。测试还覆盖逐项删证、顺序变化和整数边界。开发样例用于复核执行语义，无法衡量中文解析准确率或实际检索效果。
