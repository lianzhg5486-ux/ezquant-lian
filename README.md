# ezquant-lian

**A股 ETF 资金流研究平台**

GitHub：https://github.com/lianzhg5486-ux/ezquant-lian

本项目基于 Python 开发，Fork 自 [lancelin111/ezquant](https://github.com/lancelin111/ezquant)，专注于 A 股 ETF 资金流研究，并保留指数估值与性价比分析、宏观市场环境作为研究辅助。

项目只围绕三条主线开展：

1. **ETF 资金流研究**（主体）：ETF 份额变化、每日资金流、分类与市场汇总、区间累计资金流。
2. **指数估值与性价比分析**：宽基与行业指数 PE/PB 历史、历史分位、实时估值与性价比评分。
3. **宏观市场环境**（辅助）：国债收益率、中美利差、融资融券余额。

本项目不是通用量化策略工具箱，不提供策略回测、组合优化与技术分析功能。

---

## 1. 项目主要功能

| 模块 | 主要功能 | 核心文件 |
|---|---|---|
| 行情数据 | ETF、指数历史行情获取 | `ezquant/data.py` |
| ETF 资金流 | 宽基 ETF 份额变化及资金流估算、分类汇总、区间统计 | `ezquant/fundflow.py` |
| 宽基指数估值 | 8 个宽基指数 PE/PB 十年历史、历史分位与缓存 | `ezquant/index_valuation_GPT.py` |
| 行业指数估值 | 13 个中证行业/主题指数 PE/PB、中位数与市值加权分位 | `ezquant/industry_valuation.py` |
| 指数估值快照（蛋卷） | PE、PB、历史百分位、ROE、股息率；性价比看板的回退数据源 | `ezquant/valuation.py` |
| 性价比看板 | 实时估值、历史分位、回撤与评分 | `ezquant/jiucaishuo_live.py` |
| 宏观收益率 | 中国/美国 10 年期国债收益率、中美利差、国债市盈率 | `ezquant/macrodata.py` |
| 融资融券 | 融资余额、融券余额、融资额占流通市值十年序列 | `ezquant/macrodata.py` |

当前重点模块：**ETF 历史资金流看板（fundflow）**。

---

## 2. 项目目录结构

目录按五类职责划分：**库代码 / 示例入口 / 自动化测试 / 工具脚本 / 文档与归档**。

```text
ezquant-lian/
│
├── ezquant/                       # ① 核心 Python 包（库代码）
│   ├── __init__.py                # 对外接口
│   ├── data.py                    # ETF、指数行情
│   ├── fundflow.py                # ETF 资金流核心模块
│   ├── index_valuation_GPT.py     # 宽基指数估值十年历史序列
│   ├── industry_valuation.py      # 行业指数估值
│   ├── valuation.py               # 指数估值快照（蛋卷）
│   ├── jiucaishuo_live.py         # 韭圈儿实时估值、回撤与评分
│   └── macrodata.py               # 宏观收益率与融资融券统一时序
│
├── examples/                      # ② 示例与看板入口
│   └── observation/               # 观察及分析程序
│       ├── etf_flow.py            # 历史资金流数据及图表导出
│       └── fundflow_dashboard.py  # Streamlit 交互式看板（唯一看板入口）
│
├── tests/                         # ③ 自动化单元测试
│   ├── conftest.py                # 测试路径引导，保证可导入 ezquant
│   ├── test_fundflow_flow_cache.py
│   ├── test_fundflow_nav_probe.py
│   ├── test_fundflow_recent_period.py
│   ├── test_fundflow_share_tolerance.py
│   ├── test_industry_valuation.py
│   ├── test_jiucaishuo_live.py
│   └── test_macrodata.py
│
├── tools/                         # ④ 可复用工具脚本
│   ├── check_index_valuation_cache.py
│   ├── upload_github.py           # GitHub 一键上传
│   └── probes/                    # 一次性接口探针（手工运行，非自动化测试）
│       ├── probe_danjuan_detail.py
│       ├── probe_index_hist_all.py
│       ├── probe_index_valuation.py
│       ├── probe_index_value_csindex.py
│       ├── probe_valuation_incremental_api.py
│       ├── probe_fundflow_api.py
│       └── probe_fund_achievement_xq.py
│
├── docs/                          # ⑤ 文档
│   ├── 使用说明.txt                # 上手步骤
│   ├── etf-whatsid-reverse-engineering-report.md
│   ├── changelog/                 # 历史更新日志
│   └── reference/                 # 数据字典与清单
│
├── archive/                       # 归档（不参与新增版本管理，见 .gitignore）
│   ├── snapshots/                 # 浏览器保存的看板 HTML 快照
│   └── scratch/                   # 本地临时产物与调试输出
│
├── output/                        # 运行时数据，不上传 GitHub
│
├── requirements.txt               # Python 依赖
├── setup.py                       # 项目安装配置
├── LICENSE
└── README.md
```

各目录的归属规则：

- **放 `ezquant/`**：可以被 `from ezquant.xxx import ...` 复用、且有稳定接口的代码，一律扁平存放，不拆子包。
- **放 `examples/`**：面向人直接运行的入口脚本；Streamlit 看板只保留 `examples/observation/fundflow_dashboard.py` 一个入口。
- **放 `tests/`**：可重复执行、断言明确、不需要人工判读的自动化用例。
- **放 `tools/`**：一次性执行即产出结果的工具；`tools/probes/` 下是探测接口返回结构的脚本，需要人工看输出，因此不算测试。
- **放 `docs/`**：说明文档、研究报告、更新日志、数据字典。
- **放 `archive/`**：不删除但也不再维护的快照与临时产物。
- **放 `output/`**：脚本运行时写出的 CSV、PNG、缓存，随时可重建。

运行自动化测试（在项目根目录执行）：

```powershell
# 需要 pytest（未列入 requirements.txt，按需安装）
pip install pytest
python -m pytest tests

# 环境里没有 pytest 时，unittest 风格的用例可直接运行
python -m unittest discover -s tests -t . -p "test_*.py"
```

`tools/probes/` 下的脚本不是自动化测试：它们需要联网、人工判读输出，请按需单独执行，例如：

```powershell
python tools/probes/probe_index_valuation.py
```

---

## 3. 开发环境

- 操作系统：Windows
- 开发方式：本地开发，GitHub 作为代码仓库
- Python：3.8 及以上
- 主要依赖：AkShare、Pandas、NumPy、Matplotlib、Streamlit、Plotly

安装依赖：

```powershell
pip install -r requirements.txt
```

项目本地目录示例：

```text
D:\GithubProject\ezquant-lian
```

运行程序前，建议在项目根目录打开 PowerShell 或 VS Code 终端。

---

## 4. 数据源

项目采用多数据源方式获取数据。

| 数据类型 | 数据来源 | 主要接口或方式 |
|---|---|---|
| ETF 历史行情 | 新浪财经 | AkShare 新浪 ETF 接口 |
| 普通指数行情 | 新浪财经 | AkShare 指数接口 |
| 部分中证指数行情 | 中证指数 | AkShare 中证指数接口 |
| 宽基指数估值历史 | 韭圈儿 | `ai2.jiucaishuo.com/api/index-valuation/history` |
| 行业指数估值 | 目标站 | `etf.whatsid.me/api/valuation/history` |
| 指数估值快照（公共模块） | 蛋卷基金 | `danjuanfunds.com` |
| 性价比看板估值与回撤 | 韭圈儿（蛋卷补缺） | 指数估值及表现 API |
| 宏观收益率与融资融券 | 目标站（AKShare 回退） | `etf.whatsid.me/api/macro/history` |
| 上交所 ETF 份额 | 上海证券交易所 | `fund_etf_scale_sse` |
| 深交所 ETF 份额 | 深圳证券交易所 | `fund_scale_daily_szse` |
| ETF 单位净值 | 东方财富 | `fund_exchange_nav_hist_em` |
| 交易日历 | 新浪财经 | `fund_etf_hist_sina` |

数据处理原则：

1. 优先使用稳定、可用的数据接口。
2. 优先考虑非东方财富行情接口。
3. 不同数据源统一转换成项目内部的数据格式。
4. 缺失数据保留缺失值，不随意补零或编造。
5. 数据源发生变化时，优先评估 AkShare 内是否有合适的替代接口。
6. 不将当前估值快照错误地回填到历史数据中。

---

## 5. ETF 资金流看板（重点模块）

核心文件：

- `ezquant/fundflow.py`
- `examples/observation/etf_flow.py`
- `examples/observation/fundflow_dashboard.py`

资金流看板的区间累计值与净流入/流出交易日按当前累计资金流曲线的最近高点或低点统计；曲线创新高/新低时，区间从此前的相反极值开始。筛选日期范围会同步影响该区间。

资金流页面顶部提供「区间累计资金流一览」表格：总览页覆盖全部合计和 8 个指数分类，其中「全部合计」固定在首行，其余指数按区间累计资金流从大到小排列；分类页覆盖该分类合计和分类内全部 ETF。表格逐项列出区间起点、区间交易日数、区间累计资金流、最新日资金流和当前状态（回升/回撤），数据由 `ezquant/fundflow.py` 的 `summarize_recent_flow()` 计算、`sort_interval_summary()` 排序，口径与图表上的区间统计一致。

### 数据完整性标记

`get_flow_board()` 会在返回的 DataFrame 上写入 `attrs["flow_integrity"]`，包含：总 ETF 数量、成功数量、失败数量、失败清单（名称/代码/原因）与 `complete` 标记；可用 `get_flow_integrity(board)` 读取。

- 该信息只作为诊断附加，**不新增列、不改变资金流公式、不改变 CSV 结构**，也不把失败 ETF 填成 0。
- `build_flow_category_board()` 会把明细的完整性转换为分类级完整性（`categories` / `incomplete_categories`）。
- 看板会把完整性写入 `output/fundflow_integrity.json`（独立文件，不影响 `output/fundflow_cache/`），并在页面顶部明确提示当前合计是**完整数据**还是**部分数据**；分类页同样按分类判断。
- 只要存在失败 ETF，「合计」与分类合计仅为已成功 ETF 的部分数据，不能当作全市场总额。

### ETF 范围

目前维护 8 个宽基指数分类，共 38 只 ETF：

- 沪深300（6 只）
- 中证A500（8 只）
- 创业板（6 只）
- 创业板50（2 只）
- 科创50（5 只）
- 上证50（2 只）
- 中证500（4 只）
- 中证1000（5 只）

ETF 名单统一维护在 `ezquant/fundflow.py` 中。

### 资金流计算口径

使用 ETF 每日基金份额变化和单位净值估算资金流：

```text
每日资金流（亿元）
=（当日基金份额 - 上一交易日基金份额）
 × 当日单位净值 / 100000000
```

计算结果：

- 正数：份额增加，估算资金净流入。
- 负数：份额减少，估算资金净流出。
- 单位：亿元。

注意：该指标是基于基金份额和单位净值计算的估算值，不等于交易所公布的官方净申赎金额，也不等于二级市场成交资金流。

### 数据获取流程

```text
获取交易日历
      │
      ▼
获取上交所 ETF 份额
      │
      ▼
获取深交所 ETF 份额
      │
      ▼
获取 ETF 单位净值
      │
      ▼
计算单只 ETF 每日资金流
      │
      ▼
合并 38 只 ETF 明细
      │
      ▼
生成 8 个指数分类及全部合计
      │
      ▼
输出 CSV、图表及看板数据
```

### 资金流缓存

资金流缓存统一保存在 `output/fundflow_cache/`：

| 目录 | 内容 | 缓存方式 |
|---|---|---|
| `nav/` | ETF 单位净值 | 按 ETF 代码增量缓存，兼容历史区间缓存 |
| `sse_etf/` | 上交所份额（**当前写入目录**） | 按 ETF 代码缓存（`{code}.pkl`），每交易日一条 `Share` |
| `szse_etf/` | 深交所份额（**当前写入目录**） | 按 ETF 代码缓存（`{code}.pkl`），保留接口日频数据点 |
| `sse_daily/` | 上交所份额（**旧目录，只读**） | 迁移来源，读取后复制/合并到 `sse_etf/`，永不删除 |
| `szse_monthly/` | 深交所份额（**旧目录，只读**） | 迁移来源，读取后复制/合并到 `szse_etf/`，永不删除 |
| `etf_daily/` | 单只 ETF 的 Share / NAV / Flow 计算结果 | 按 ETF 代码增量缓存，公式版本变化时整体重算 |
| `sse_update_status.json` | 上交所本轮更新状态 | status / 完成·失败·待补日期 / 请求·快照·提取·写入统计 / 确认无数据边界 |
| `sse_snapshot_coverage.json` | **逐日快照完成证据**（与份额缓存独立） | 每个交易日是否已成功获取完整快照、当天哪些目标 ETF 有记录 / 无记录 |

份额缓存文件结构（新旧 ETF 完全一致）：

```text
DataFrame(index=Date["YYYY-MM-DD"], columns=["Share"])
attrs: share_cache_version / exchange / code / origin
```

**两套独立数据：份额缓存 vs 逐日快照证据**

| | `sse_etf/{code}.pkl`（份额缓存） | `sse_snapshot_coverage.json`（快照证据） |
|---|---|---|
| 记录内容 | 接口**实际返回**的有效份额 | 「某日完整快照已成功获取并检查」这一事实 |
| 缺某只 ETF | —— | 记入该日的 `no_record`，**不代表未上市**，也不写 0 份额 |
| 写入条件 | 份额有效（正数、可解析） | 请求成功 + 结构/字段/解析正常 + 全部目标 ETF 处理完成 |
| 失败时 | 不写 | 不写证据，下次重新请求 |

证据条目结构（`dates[YYYY-MM-DD]`）：

```json
{
  "status": "complete",
  "request_ok": true, "fields_ok": true,
  "code_parse_ok": true, "share_parse_ok": true,
  "rows": 941,
  "present":   ["510300", "510500"],          // 当天提取到有效份额
  "no_record": ["560610"],                     // 已检查、当天快照中没有该 ETF
  "invalid":   ["515380"],                     // 当天有记录但份额为 0/负/无法解析
  "checked":   ["510300", "510500", "560610", "515380"],  // 当天检查过的全部目标 ETF
  "completed_at": "2026-12-12T23:20:00"
}
```

**三种状态互斥**（同一 ETF 在同一日只能属于一种）：

| 状态 | 含义 | 份额缓存 | 该日是否需要重新请求 |
|---|---|---|---|
| `present` | 快照中有该 ETF，份额为有效正数 | 写入新增值，不覆盖已有有效值 | 否（但缓存必须仍能查到该日数据，否则重新核实） |
| `no_record` | 完整快照中**没有**该 ETF | 不写、不写 0 | 否 |
| `invalid` | 快照中**有**该 ETF，但份额为 0 / 负数 / 无法解析 | 不写、不覆盖已有值 | 默认否；`SSE_RECHECK_INVALID_DATES=True` 时为是 |

- `invalid` 是**独立的数据质量异常状态**，不会被记成 `no_record`，也不会计入「当天没有该 ETF」。
- 统计中分别给出 `present_count` / `no_record_count` / `invalid_count`，并保留 `invalid_share_events` 明细（代码/日期/原因/原始值）。
- 证据条目若出现状态重叠、或状态代码不在 `checked` 内，则整条作废（按未记录处理）。
- 证据文件版本不兼容时全部按未记录处理（安全降级，不推断完成）。

**请求失败与「快照成功但缺少某只 ETF」的区别（关键）**：

- 接口返回一张**完整**但没有某只 ETF 的快照 → 可作为「该 ETF 当天没有记录」的有效证据，该日**不再重复请求**。
- 请求失败 / 超时 / 返回结构异常 / 字段缺失 / 解析异常 → **绝不**作为「没有记录」的证据，该日下次必须重新请求。
- 快照缺失记录**不会**被转换成 0 份额，也**不会**被写成上市日期。

**日期覆盖判断（新逻辑）**：一个交易日只要满足以下任一条件即跳过请求：

1. 本次全部目标 ETF 在该日都有有效份额缓存（旧机制，`_sse_date_covered()`）；或
2. 该日存在 `complete` 快照证据，且证据的 `checked` 覆盖全部目标 ETF；其中
   - 记为 `no_record` 的 ETF → 视为当天确实没有该记录；
   - 记为 `invalid` 的 ETF → 视为当天已检查但份额异常（数据质量问题，独立保留）；
   - 记为 `present` 的 ETF → 必须仍能在 `sse_etf/{code}.pkl` 中找到该日数据，否则判定不一致并重新核实；
   - 之后新增、未被该日证据检查过的 ETF → 该日重新请求。

**中断后如何恢复**：快照证据增量保存（每批结束 + 最长 30 秒 + 正常结束 + `KeyboardInterrupt`/异常退出），写入使用临时文件 + `flush` + `fsync` + `os.replace`。中断后已完成的日期保留进度，下次只请求缺少证据的日期。证据文件缺失或损坏时按「全部未记录」处理（不推断已完成），份额缓存不受影响。

**安全查看当前进度**（只读，不会修改缓存）：

```powershell
python -c "import json,pathlib;p=pathlib.Path('output/fundflow_cache/sse_snapshot_coverage.json');d=json.loads(p.read_text('utf-8'))['dates'] if p.exists() else {};print('已完成快照证据:',len(d))"
```

**新旧缓存兼容（按日期差集合并）**：`sse_daily/`、`szse_monthly/` 中的文件永不删除、移动或重命名。更新前 [ezquant/fundflow.py](./ezquant/fundflow.py) 的 `_prepare_share_cache()` 会逐只 ETF 比较旧缓存与新缓存：

1. 只把**新缓存缺失（或为 NaN）的日期**补入新缓存（`_merge_share_cache_dates()`）。
2. 同一天两边都有有效值且不同时，**保留新缓存值**，并打印冲突日志（代码/日期/新旧值），不静默覆盖。
3. 旧文件只读，合并失败时新缓存保持原样；写入使用临时文件 + `os.replace` 原子替换。

**缓存完整性按 ETF 逐只判断**（`_sse_date_covered()` / `covers_dates(codes=...)`）：

- 一个交易日只有**本次请求的全部目标 ETF** 都有该日数据，才算「已覆盖」。
- 覆盖判断按以下顺序，逐只 ETF 分类：
  1. 该日已有有效数据 → 已覆盖。
  2. 上市日期已核实（`SSE_ETF_LISTING_DATES`）且该日早于上市日 → 上市前，无需数据。
  3. 状态文件中有「确认无数据」证据，且该日落在该证据的请求窗口
     `[from, before)` 内 → 无需数据。证据只在**一次完整且全部成功**的采集后写入，
     语义是「在这个请求窗口内，接口确实没有返回该 ETF」，窗口之外的日期不做结论。
  4. 其余情况（**包括上市日期未知**）→ 判定缺失，必须请求。
- 不再用「缓存第一条记录」推断上市日：缺少上市日期与「确认无数据」证据时一律按缺失处理，避免把接口早期缺数据永久当成「未上市」而跳过。
- 因此「老 ETF 有完整历史 + 新增 ETF 无历史」时，不会因为老 ETF 的日期齐全而把整日/整月误判为完整。

**ETF 上市日期识别规则**：`SSE_ETF_LISTING_DATES`（`fundflow.py` 顶部）只登记**已核实**的上市日期，格式 `YYYY-MM-DD`；它只用于决定「哪些日期不需要份额」，不写入份额缓存、不参与资金流计算、也不会把上市前日期填成 0。未核实的代码留空，按上面的保守规则处理并在日志中列为「待核实」。

**增量更新规则**：

- 上交所：接口一次返回当天全市场 ETF 份额快照，因此按**交易日**请求，只请求未覆盖的日期；请求次数只取决于缺失日期数，与 ETF 数量无关。
- 深交所：接口按**自然月**返回区间数据，历史月份缓存完整时直接复用；不完整时只重取该月。当前月每次运行都尝试刷新。
- 份额、NAV、资金流缓存均先写临时文件再 `os.replace` 原子替换，重复运行不产生重复行。

**并发与重试参数**统一在 [ezquant/fundflow.py](./ezquant/fundflow.py) 顶部集中配置：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `SSE_MAX_WORKERS` | `3` | 上交所并发线程数（`get_flow_board(sh_max_workers=...)` 传 `None` 时即用此值） |
| `SSE_CONNECT_TIMEOUT` / `SSE_READ_TIMEOUT` | `5` / `15` 秒 | 连接/读取超时；采集期间通过 AkShare 全局超时配置真正作用于 HTTP 请求，当前 AkShare 版本不支持时日志会明确提示「仅用于日志」 |
| `SSE_MAX_RETRIES` | `2` | 首次失败后的重试次数（按错误类型区分，4xx 不重试） |
| `SSE_RETRY_BASE_DELAY` | `1.0` 秒 | 重试等待基础值，按 1x/2x 递增 |
| `SSE_RATE_LIMIT_DELAY` | `10.0` 秒 | 触发限流（429）后的额外等待 |
| `SSE_BREAKER_THRESHOLD` | `10` | 连续失败达到该次数后熔断本轮，剩余日期下次续跑 |
| `SSE_STATUS_INTERVAL` | `30` 秒 | 状态文件与快照证据的最长写入间隔（每批日期结束也会写一次） |
| `SSE_KEEP_ZERO_SHARE` | `False` | 份额为 0 是否写入缓存（默认不写，见下方异常份额规则） |
| `SSE_RECHECK_INVALID_DATES` | `False` | 出现过 `invalid` 份额异常的日期是否在下次运行重新请求（默认只记录、不重复请求） |

批大小 = `max_workers * 2`（`fetch_share_snapshots_sh()` 内），用于缩小中断时的浪费窗口。

**全局请求间隔（`sh_request_interval`）**：自上交所份额改造第二阶段起，它表示**全部 SSE 工作线程共享的最小请求启动间隔**，由 `_sse_throttle()` 实现：

- 锁（`_SSE_REQUEST_LOCK`）内只分配「下一次允许启动的时刻」，随后在锁外 `sleep`，**网络请求期间不持锁**，因此并发仍然生效。
- 任意两次请求的**启动时间**间隔不小于该值；`0` 表示不节流。
- **重试同样经过节流**：重试在 `fetch_one()` 的循环内重新进入 `_sse_throttle()`，不存在「首次节流、重试绕过」。
- 只作用于上交所接口；深交所（`fund_scale_daily_szse`）与其他数据源不受影响。

| 取值 | 语义 | 适用场景 |
|---|---|---|
| `1.0` | 全局最多 1 次/秒 | 保守配置，1684 个日期约 28 分钟 |
| `0.5` | 全局最多 2 次/秒 | 折中，约 14 分钟 |
| `0.2` | 全局最多 5 次/秒 | 已验证无 429 时的快速回填，约 6 分钟 |
| `0` | 不节流 | 仅用于测试或已确认无风控的场景 |

默认值仍由调用方决定（`tools/update_local_cache.py` 为 `1.0`），未擅自调整。

**中断后取消未开始的任务**：批次通过 `_sse_executor()` 管理线程池。

- 收到 `KeyboardInterrupt` 时：置位 `cancel_event`（已开始的任务在下一次尝试前直接返回，不再发起新请求），并调用 `shutdown(wait=False, cancel_futures=True)` 取消**尚未开始**的任务。
- Python 版本要求：`cancel_futures` 需 **Python ≥ 3.9**；更低版本自动回退为 `shutdown(wait=False)`（此时仍靠 `cancel_event` 抑制后续请求）。
- 正常结束走 `shutdown(wait=True)`，等待全部任务完成。
- 已进入 socket 的请求**无法中止**，其数据因主循环退出而不落盘、不生成完成证据。
- 批大小调整为 `max_workers * 2`，进一步缩小中断浪费窗口；已完成日期的证据与缓存不会丢失。

**证据审计（只读）**：`audit_sse_coverage()` 可检查证据版本、`checked` 完整性、三态互斥、`invalid` 明细，以及「`invalid` 日期早于 `no_data_before` 边界」等可疑情况；它只读取文件，不修改任何缓存或证据。

**统计口径**：`fetch_share_snapshots_sh()` 的状态文件与日志分开统计，避免把「请求成功」当成「ETF 数据齐全」：

| 字段 | 含义 |
|---|---|
| `request_success` / `request_failed` | 接口请求成功 / 失败的交易日数量 |
| `snapshot_success` | 返回有效快照（非空且字段齐全）的交易日数量 |
| `extracted_codes` | 成功提取到份额的 ETF 代码（按代码去重） |
| `saved_codes` | 成功写入缓存的 ETF 代码（按代码去重） |
| `rows_written` | 实际写入的缓存记录数（按「代码 × 日期」计，只统计新增） |
| `rows_skipped` | 已有有效值、按规则跳过重写的记录数 |
| `evidence_dates` | 本轮新增「逐日快照完成证据」的日期数 |
| `present_count` / `no_record_count` / `invalid_count` | 本轮出现过的「有有效份额 / 快照无此 ETF / 份额异常」ETF 数量（分开统计） |
| `empty_target_dates` | 有效快照中没有任何目标 ETF 数据的日期数量 |
| `success` / `failed` / `pending` | 兼容字段：落盘成功的日期 / 失败日期及原因 / 待补日期 |

`success` 表示「该日请求成功且落盘未抛异常」，**不代表**当天所有目标 ETF 都已有数据；判断数据完整性应看 `extracted_codes` / `saved_codes` / `rows_written` 或直接检查缓存文件。

**每个交易日立即落盘**：上交所每个交易日请求成功后，立即把该日**新增**的有效份额原子写入对应的 `sse_etf/{code}.pkl`（内存镜像 + 单次原子写）。优化规则：

- 若该 ETF 在该日期**已有有效值** → 跳过写入（`rows_skipped`），不覆盖已有数据。
- 若该 ETF 在该日期**没有有效份额**（快照中无记录、或份额为 0/负数/无法解析）→ 不写文件、不写 0。
- 落盘失败的日期不计为成功，也不写完成证据，下次自动重试（`persist`）。

**异常份额处理**：

- `NaN`、`--` 等无法转换的值、负份额 → 视为无效，不写入缓存，日志记录代码/日期/原始值。
- 份额为 0：现有数据与数据源定义均无法确认真实语义，因此默认**不写入缓存**，只记录在 `zero_share_events` 日志字段中（标记为待核实）；核实后可把 `SSE_KEEP_ZERO_SHARE` 改为 `True` 保留真实 0。
- 异常数据不会覆盖缓存中已有的有效值，也不改变资金流公式。

**中断后断点续跑**：状态文件与逐日快照证据在每批日期结束、距上次写入超过 `SSE_STATUS_INTERVAL`、整轮结束、以及中断/异常退出时都会写入（临时文件 + `flush` + `fsync` + `os.replace` 原子替换，失败保留上一份）。`sse_update_status.json` 记录本轮 `status`（running / finished / partial / interrupted / error）与各项统计；`sse_snapshot_coverage.json` 记录每个已完成日期及其检查结果。恢复时以「快照证据 + 份额缓存」共同判断：已完成日期不会重复请求，失败或证据缺失的日期会自动重试。深交所份额也在每个月请求成功后立即落盘。

**新增 ETF 自动进入原有机制**：只要把 ETF 代码加入 `FLOW_ETF_POOLS` 中的分类，就会走与老 ETF 完全相同的份额缓存、NAV 缓存与资金流链路，无需额外配置或特殊目录。

缓存设计原则：

1. 已有有效数据尽量复用，避免重复请求。
2. 缺失数据应能够自动补抓。
3. 当前交易月份的数据需要考虑刷新。
4. 缓存不完整时不能直接当作完整数据使用。
5. 接口请求失败的数据不能作为有效数据写入缓存。
6. 接口或交易所尚未提供某日数据时，该日按缺失值（NaN）处理，其余日期照常计算，不中断整轮采集。
7. 单位净值接口返回 0 或负数时按缺失值（NaN）写入缓存；资金流缺失日期同样保持 NaN，绘图时直接跳过，不能补 0。
8. 缓存文件不上传 GitHub。

缓存策略以 `ezquant/fundflow.py` 的实际实现为准。

### 运行原始资金流程序

```powershell
python examples\observation\etf_flow.py
```

默认从 `2020-01-01` 开始获取历史数据。

### 启动交互式看板

```powershell
python -m streamlit run examples\observation\fundflow_dashboard.py
```

浏览器访问：

```text
http://localhost:8501
```

看板采用 Streamlit + Plotly，侧栏四个模块入口：**资金流 / 指数看板 / 市场环境 / 性价比看板**。

- 资金流：区间累计资金流一览表 + 指标卡 + 总览与分类走势图，支持分类切换与起止日期筛选。
- 指数看板：宽基指数估值图/表、行业指数估值图/表。
- 市场环境：国债收益率、融资融券。
- 性价比看板：韭圈儿估值与评分表。

所有 Plotly 图表在横向缩放（滚轮或框选）或双击重置后，纵轴会自动适配当前可见区间的数据范围：页面底部通过 `components.html` 注入一段同源脚本，监听 `plotly_relayout` 事件后按可见区间重算 y 轴范围（留 6% 余量），多子图图表逐个纵轴处理。纵轴仍保持 `fixedrange` 锁定，只由该脚本按可见区间调整，鼠标缩放只影响横轴，图表像素高度不变。

---

## 6. 指数估值与性价比

包含三个子模块：宽基指数估值历史、行业指数估值、性价比看板。

### 6.1 宽基指数估值历史

核心文件：

- `ezquant/index_valuation_GPT.py`
- `tools/check_index_valuation_cache.py`

估值历史统一由 `ezquant/index_valuation_GPT.py` 提供，旧版 `index_valuation.py` 已移除。

### 数据源

历史估值数据使用韭圈儿公开接口：

`https://ai2.jiucaishuo.com/api/index-valuation/history`

请求指标：

- PE：历史市盈率
- PB：历史市净率

数据字段：

- date：估值日期
- value：PE 或 PB
- close：指数收盘价

目前支持八个宽基指数：

| 指数 | 代码 |
|---|---|
| 沪深300 | 000300.SH |
| 中证A500 | 000510.SH |
| 创业板指 | 399006.SZ |
| 创业板50 | 399673.SZ |
| 科创50 | 000688.SH |
| 上证50 | 000016.SH |
| 中证500 | 000905.SH |
| 中证1000 | 000852.SH |

### 估值统计口径

完整历史统计：

- 当前 PE、PB
- P25、P50、P75
- 历史均值
- 当前估值百分位
- 历史样本数及日期范围

百分位计算：

当前估值百分位 = 历史估值中小于等于当前值的样本数 / 有效历史样本数 × 100%

中证A500特殊处理：

- 正式发布日期：2024-09-23
- 发布日前数据标记为历史回溯数据
- 完整历史统计保留全部回溯数据
- 额外计算正式发布后的 PE、PB、分位数及均值

注意：完整历史和正式发布后历史是两种不同统计口径，不应混用。

目前接口传入的 `years2` 参数经测试没有改变实际返回序列，因此不能将返回数据简单解释为严格的近10年数据。

### 缓存机制

缓存目录：

`output/index_valuation_cache/history/`

缓存方式：

- 每个指数单独缓存
- PE、PB 分开缓存
- 已有缓存优先读取
- 过期或缺失数据按模块缓存策略更新
- PE、PB 日期独立检查
- 新数据优先覆盖相同日期的旧数据

目前已有八个指数、16份 PE/PB 历史缓存。

### 数据质量检查

执行：

```powershell
python tools/check_index_valuation_cache.py
```

检查内容：

1. 日期重复及缺失
2. 估值空值和非正值
3. PE/PB 日期集合是否一致
4. PE/PB 收盘价是否一致
5. 最新估值日期是否一致
6. 历史估值分布及分位数

### 运行估值模块

```powershell
python -m ezquant.index_valuation_GPT
```

输出目录：

`output/index_valuation_test/`

目前包括：

- `valuation_summary.csv`
- `cache_quality_detail.csv`
- `cache_quality_pair_check.csv`

所有缓存和测试输出均保存在本地，不上传 GitHub。

### 6.2 行业指数估值

核心文件：

- `ezquant/industry_valuation.py`
- `tests/test_industry_valuation.py`

覆盖目标站“行业指数估值”页面的 13 个指数：

- 全指医药、中证医疗、消费50、全指消费、全指信息
- 中证消费、食品饮料、中证环保、中证传媒、全指金融
- 证券公司、中证军工、养老产业

页面能力：

- 估值图：小图、卡片、合并三种视图
- 时间范围：全部历史、近10年
- 估值指标：市盈率、市净率
- 估值表：中位数、市值加权切换，包含 3/5/10 年分位和历史起点

数据策略：

- 首次运行读取 `https://etf.whatsid.me/api/valuation/history` 并解析估值页的服务端汇总数据
- 合并后写入 `output/industry_valuation_cache/snapshot.json`
- 默认缓存有效期 20 小时，打开页面时优先读取本地文件
- 缓存过期后才联网；联网失败时自动回退旧的本地快照
- 市值加权取目标站按各指数成分股聚合的 `mcw` 值，不与全市场 `mcw_all` 混用

### 6.3 性价比看板

通过 `ezquant/jiucaishuo_live.py` 获取韭圈儿官方估值和表现数据；韭圈儿没有有效估值时，按代码用 `ezquant/valuation.py` 的蛋卷快照补缺。

- 看板保留历史估值页面原有指数池之外的独立指数配置（`VALUE_BOARD_ADDITIONAL_INDEXES`）。
- 不修改 `ezquant/index_valuation_GPT.py` 的本地缓存流程。
- PE/PB 分项分数按官方百分位线性映射到 0–10 分。
- 回撤分数为当前回撤相对窗口历史最大回撤的比例，历史最大回撤对应 10 分。
- 总分为三个分项相加（满分 30），按每 6 分分为五档并降序排列；任一分项缺失时总分留空并排在末尾。
- 回撤实际统计区间在看板备注中说明。

---

## 7. 宏观市场环境

核心文件：`ezquant/macrodata.py`。

「市场环境」页侧栏只保留「国债收益率」和「融资融券」两个入口，页面内把各自的子图按单列自上而下平铺：

- 国债收益率：十年期国债收益率、国债市盈率（100 ÷ 收益率）、中美国债收益率与利差，三张图同页展示。
- 融资融券：融资额占流通市值、融券余额，两张图同页展示。

数据策略：

- 优先读取目标站公开聚合接口。
- 收益率缺失时回退 AKShare 中美国债接口。
- 融资余额和融券余额回退 AKShare 沪深交易所汇总接口（元换算为亿元，只取两市同日都有数据的交易日）。
- 融资额占流通市值缺少已验证的公开分母，回退数据源不推算该比率，页面会给出提示。
- 缓存文件为 `output/macro_cache/yield_history.json` 和 `output/macro_cache/margin_history.json`，有效期 12 小时。

---

## 8. 本地 Output 数据目录

`output/` 是本地运行数据目录，不上传 GitHub。

```text
output/
│
├── fundflow_cache/
│   ├── nav/                       # ETF 单位净值缓存（按代码）
│   ├── sse_etf/                   # 上交所份额缓存（按代码，当前写入目录）
│   ├── szse_etf/                  # 深交所份额缓存（按代码，当前写入目录）
│   ├── sse_daily/                 # 上交所旧份额缓存（只读迁移来源）
│   ├── szse_monthly/              # 深交所旧份额缓存（只读迁移来源）
│   ├── etf_daily/                 # 单只 ETF 的 Share / NAV / Flow 计算结果
│   ├── sse_update_status.json     # 上交所本轮更新状态（续跑诊断）
│   └── sse_snapshot_coverage.json # 逐日快照完成证据（与份额缓存独立）
│
├── index_valuation_cache/
│   └── history/                   # 宽基指数 PE/PB 历史缓存（按指数×指标）
│       ├── 000300.SH_PE.pkl
│       ├── 000300.SH_PB.pkl
│       ├── 000510.SH_PE.pkl
│       ├── 000510.SH_PB.pkl
│       └── ...                    # 其余指数 PE/PB 缓存
│
├── industry_valuation_cache/
│   └── snapshot.json              # 行业指数估值快照（默认 20 小时有效）
│
├── macro_cache/
│   ├── yield_history.json         # 国债收益率历史（12 小时有效）
│   └── margin_history.json        # 融资融券历史（12 小时有效）
│
├── index_valuation_test/          # 估值缓存质量检查报告
│   ├── valuation_summary.csv
│   ├── cache_quality_detail.csv
│   └── cache_quality_pair_check.csv
│
├── fundflow_integrity.json        # 最近一次资金流采集的完整性信息
├── 宽基ETF_日度资金流.csv
├── 宽基ETF_指数分类日度资金流.csv
├── 宽基ETF_全部资金流.png
└── 宽基ETF_指数分类资金流.png
```

其他模块如果后续需要保存数据、图表、报告或日志，也统一放在 `output/` 下，并按功能建立子目录。

缓存保护约定：

1. `output/` 只作为本地运行数据目录，任何代码精简、重构都不得删除或移动已有缓存。
2. 不改变已有缓存文件命名规则、字段结构与格式。
3. 不重建、不重置缓存，不为测试覆盖真实缓存。
4. 测试一律使用 pytest 的 `tmp_path` 与模拟数据。

Git 忽略规则：

```gitignore
/output/
```

README 只记录目录用途，不上传实际运行数据和缓存文件。

---

## 9. 对外接口

常用对外接口集中在 `ezquant/__init__.py`。

```python
from ezquant import (
    # 行情
    get_etf, get_etfs, get_index,
    # 资金流
    get_flow_board, get_flow_integrity, get_etf_nav, get_etf_share,
    # 指数估值
    get_index_valuation_history, get_all_index_valuation_histories,
    get_industry_history, get_industry_summary, get_industry_valuation_data,
    get_all_index_valuations, get_index_valuation,
    # 性价比
    build_jiucaishuo_valuation_board, merge_valuation_sources,
    # 宏观
    get_ten_year_yield_frame, get_margin_frame, series_percentile,
)
```

策略、回测、投资组合、每日信号、图表绘制与技术分析已退出项目，不再从 `ezquant` 导出。

---

## 10. 开发协作约定

本项目采用以下开发方式：

1. 在 Windows 本地进行代码开发和测试。
2. 开发完成后由项目维护者自行提交并上传 GitHub。
3. 不默认本地代码与 GitHub 代码完全一致。
4. 每次修改前，先检查相关模块的实际代码和调用关系。
5. 修改时明确文件路径、函数名称和替换范围。
6. 尽量提供完整函数或可直接执行的代码，不只提供零散修改片段。
7. 不随意改变已有公开接口、参数名称和返回数据结构。
8. 修改缓存机制时，优先考虑历史缓存兼容和增量更新。
9. 修改数据计算逻辑时，检查缺失值、日期对齐、数据来源和计算口径。
10. 涉及多个模块时，先梳理依赖关系，再分步骤修改。

### 代码修改后的基本检查

```powershell
python -m compileall ezquant
```

资金流模块专项运行：

```powershell
python examples\observation\etf_flow.py
```

交互式看板：

```powershell
python -m streamlit run examples\observation\fundflow_dashboard.py
```

---

## 11. 当前开发重点

1. 持续完善 ETF 资金流看板。
2. 优化 NAV、上交所及深交所份额缓存。
3. 提升历史数据获取效率，减少重复请求。
4. 加强数据完整性检查，明确标记部分失败的资金流结果。
5. 优化资金流图表和交互式看板体验。
6. 完善宽基与行业指数估值、性价比评分的数据质量与展示。

---

## 12. 免责声明

本项目仅用于 Python 学习、量化研究与市场观察，不构成投资建议。

资金流为基于基金份额变化与单位净值的估算值，不等同于交易所官方净申赎金额；估值、宏观数据均以第三方公开接口为准，可能存在延迟、缺失或口径差异。实际投资需自行考虑数据质量与市场风险。

## License

MIT License。
