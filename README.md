# ezquant-lian

**A股 ETF 量化研究工具包（ETF 资金流为核心）**

GitHub：https://github.com/lianzhg5486-ux/ezquant-lian

本项目基于 Python 开发，Fork 自 [lancelin111/ezquant](https://github.com/lancelin111/ezquant)，当前专注于 **ETF 资金流分析**，并保留宽基指数估值、行业指数估值、宏观环境、性价比看板与技术分析。

---

## 1. 功能范围

| 模块 | 主要功能 | 核心文件 |
|---|---|---|
| ETF 资金流（核心） | 交易所份额 × 单位净值，估算每日净流入并生成看板 | `ezquant/fundflow.py` |
| 宽基指数估值 | 8 个宽基指数 PE/PB 十年历史与缓存 | `ezquant/index_valuation_GPT.py` |
| 行业指数估值 | 13 个中证行业/主题指数 PE/PB 与分位 | `ezquant/industry_valuation.py` |
| 宏观环境 | 中美国债收益率、国债市盈率、融资融券 | `ezquant/macrodata.py` |
| 性价比看板 | 韭圈儿估值/回撤评分，蛋卷补缺 | `ezquant/jiucaishuo_live.py`、`ezquant/valuation.py` |
| 技术分析 | 均线、MACD、RSI、布林带、ATR 及形态标签 | `tech_analysis/` |
| 行情数据 | ETF、指数历史行情（AkShare） | `ezquant/data.py` |

`ezquant/` 侧重基本面与资金面；技术分析独立放在 `tech_analysis/`，只依赖 pandas / numpy。

---

## 2. 目录结构

```text
ezquant-lian/
│
├── ezquant/                       # ① 核心 Python 包（数据层 + 缓存层）
│   ├── __init__.py                # 对外接口
│   ├── data.py                    # ETF、指数行情
│   ├── fundflow.py                # ETF 资金流核心模块（采集 + 只读缓存）
│   ├── index_valuation_GPT.py     # 宽基指数估值十年历史序列
│   ├── industry_valuation.py      # 行业指数估值
│   ├── macrodata.py               # 宏观收益率与融资融券
│   ├── jiucaishuo_live.py         # 韭圈儿估值与回撤
│   └── valuation.py               # 蛋卷估值快照
│
├── tech_analysis/                 # 技术分析（与 ezquant 并列的独立包）
│   ├── __init__.py
│   ├── index_data.py              # 指数行情数据源（腾讯 index_zh_daily_tx）
│   ├── indicators.py              # MA/EMA、MACD、RSI、布林带、TR/ATR
│   ├── signals.py                 # 金叉死叉、趋势、超买超卖等形态标签
│   ├── generate_data.py           # 增量生成指数行情缓存 CSV
│   ├── index_board.py             # 创业板指技术指标看板（Streamlit）
│   └── __main__.py                # 自检入口：python -m tech_analysis
│
├── examples/observation/          # ② 采集程序与看板入口
│   ├── etf_flow.py                # 资金流采集 + CSV/PNG 导出
│   ├── update_caches.py           # 统一缓存更新入口（全部数据源）
│   └── fundflow_dashboard.py      # Streamlit 看板（唯一看板入口，纯本地缓存）
│
├── tests/                         # ③ 自动化单元测试
├── tools/                         # ④ 可复用工具脚本
│   ├── update_all.py                   # 一键更新全部本地缓存（技术分析支持 --start/--end）
│   ├── check_index_valuation_cache.py  # 宽基估值缓存质量检查
│   └── upload_github.py                # GitHub 一键上传
│
├── docs/                          # ⑤ 文档与归档说明
│   ├── 使用说明.txt
│   ├── changelog/
│   └── reference/
│
├── archive/                       # 归档快照（不参与版本管理，见 .gitignore）
│
├── output/                        # 运行时数据，不上传 GitHub
│
├── requirements.txt
├── setup.py
├── LICENSE
└── README.md
```

运行自动化测试（在项目根目录执行）：

```powershell
pip install pytest
python -m pytest tests
```

---

## 3. 开发环境

- 操作系统：Windows
- Python：3.8 及以上
- 主要依赖：AkShare、Pandas、NumPy、Matplotlib、Streamlit、Plotly

```powershell
pip install -r requirements.txt
```

---

## 4. 数据源

| 数据类型 | 数据来源 | 主要接口或方式 |
|---|---|---|
| ETF 历史行情 | 新浪财经 | AkShare 新浪 ETF 接口 |
| 普通指数行情 | 新浪财经 | AkShare 指数接口 |
| 指数行情（技术分析） | 腾讯 | `index_zh_daily_tx`，前复权 |
| 宽基估值历史 | 韭圈儿 | `index-valuation/history` |
| 行业指数估值 | 目标站 | `etf.whatsid.me/api/valuation/history` |
| 性价比看板估值与回撤 | 韭圈儿（蛋卷补缺） | 指数估值及表现 API |
| 上交所 ETF 份额 | 上海证券交易所 | `fund_etf_scale_sse` |
| 深交所 ETF 份额 | 深圳证券交易所 | `fund_scale_daily_szse` |
| ETF 单位净值 | 东方财富 | `fund_exchange_nav_hist_em` |
| 交易日历 | 新浪财经 | `fund_etf_hist_sina` |
| 宏观收益率/融资融券 | 目标站（AKShare 回退） | `etf.whatsid.me/api/macro/history` |

数据处理原则：

1. 优先使用稳定、可用的数据接口。
2. 不同数据源统一转换成项目内部的数据格式。
3. 缺失数据保留缺失值，不随意补零或编造。
4. 不将当前估值快照回填到历史数据中。

---

## 5. 看板只读本地缓存（重要）

**看板与数据采集彻底分离。**

- 看板（`examples/observation/fundflow_dashboard.py`）只读取 `output/` 中已有的 CSV、PKL、JSON 缓存。
- 看板运行时**不联网、不采集数据、不更新缓存、不自动补齐历史数据**。
- 所有联网操作集中在独立采集程序中，通过 `local_only=True` 参数强制各数据模块只读缓存。
- 缓存缺失、损坏或过期时，页面会明确提示并给出补数据命令，**不会自动联网**。

### 采集 / 更新缓存

```powershell
# 全部数据源
python examples\observation\update_caches.py

# 单项
python examples\observation\update_caches.py flow       # 资金流
python examples\observation\update_caches.py valuation  # 宽基估值
python examples\observation\update_caches.py industry   # 行业估值
python examples\observation\update_caches.py macro      # 宏观收益率与融资融券
python examples\observation\update_caches.py value      # 性价比看板
```

资金流也可以单独运行：

```powershell
python examples\observation\etf_flow.py
```

### 启动看板

```powershell
python -m streamlit run examples\observation\fundflow_dashboard.py
```

浏览器访问 `http://localhost:8501`。

看板页面：

- **资金流**：总览 / 8 个指数分类 / **单只 ETF**（新增）；顶部为区间累计资金流一览，下方为累计资金流曲线 + 每日资金流柱状图。
- **指数估值**：宽基指数估值、行业指数估值。两者均为**表格在上、下方每个指数独占一行、左右两列（左 PE 蓝色 / 右 PB 红色）**，每张图各自独立纵轴，并显示数据层给出的 P25/P75 分位虚线；不使用卡片或折叠面板。
- **市场环境**：国债收益率、融资融券。
- **性价比看板**：韭圈儿估值与回撤评分表。

Plotly 图表支持悬停、滚轮/框选缩放、双击重置；横轴缩放后纵轴自动适配可见区间（`components.html` 注入同源脚本，监听 `plotly_relayout` 重算 y 轴，留 6% 余量）。

---

## 6. ETF 资金流（核心模块）

核心文件：

- `ezquant/fundflow.py`
- `examples/observation/etf_flow.py`（采集）
- `examples/observation/fundflow_dashboard.py`（看板）

### ETF 范围

维护 8 个宽基指数分类，共 59 只 ETF：沪深300、中证A500、创业板、创业板50、科创50、上证50、中证500、中证1000。名单统一维护在 `ezquant/fundflow.py` 的 `FLOW_ETF_POOLS`。

各分类数量：

| 分类 | 数量 | 说明 |
|---|---|---|
| 沪深300 | 14 | 原 6 只 + 8 只扩展 |
| 中证A500 | 8 | — |
| 创业板 | 8 | 原 6 只 + 2 只扩展 |
| 创业板50 | 3 | 原 2 只 + 1 只扩展 |
| 科创50 | 11 | 原 5 只 + 6 只扩展 |
| 上证50 | 2 | 本次无新增 |
| 中证500 | 7 | 原 4 只 + 3 只扩展 |
| 中证1000 | 6 | 原 5 只 + 1 只扩展 |

扩展 ETF 统一使用 `*_EXTENDED_FLOW_ETF_POOL` 常量定义，并在原池之后 `update()` 合并：

```python
CHINEXT_EXTENDED_FLOW_ETF_POOL = {"创业板-159971": "159971", ...}
CHINEXT_FLOW_ETF_POOL.update(CHINEXT_EXTENDED_FLOW_ETF_POOL)
```

与沪深300扩容完全一致：不核实实际跟踪指数、不按跟踪指数再分类、不去重，
沿用同一套份额采集、NAV 获取、资金流计算与按代码分文件的缓存机制。

其中「沪深300」分类在原 6 只基础上，另并入 8 只 ETF（`HS300_EXTENDED_FLOW_ETF_POOL`）：

| 代码 | 池内名称 | 交易所 |
|---|---|---|
| 515380 | 沪深300-515380 | SH |
| 515390 | 沪深300-515390 | SH |
| 510350 | 沪深300-510350 | SH |
| 159925 | 沪深300-159925 | SZ |
| 515660 | 沪深300-515660 | SH |
| 159673 | 沪深300-159673 | SZ |
| 159300 | 沪深300-159300 | SZ |
| 510380 | 沪深300-510380 | SH |

- 这 8 只按业务要求全部归入沪深300分类，不核实、不按实际跟踪指数再分类或去重。
- 完全沿用原有 ETF 的份额采集、NAV 获取、资金流计算、缓存与增量更新机制，没有单独实现数据链路。
- 资金流缓存按 ETF 代码分文件（`nav/{code}.pkl`、`etf_daily/{code}.pkl`），新增代码只会创建自己的新文件，不触碰原有 ETF 的 PKL。
- 上交所日快照与深交所月份额为共享缓存，只补充缺失日期。
- 某只 ETF 采集失败时该列保持 NaN，不会补 0；看板会提示该分类/合计成分不完整，避免把部分数据当成完整市场总额。

### 计算口径

```text
每日资金流（亿元）
=（当日基金份额 - 上一交易日基金份额）
 × 当日单位净值 / 100000000
```

正数为估算净流入，负数为估算净流出。该指标是基于份额和净值的估算值，不等同于交易所官方净申赎金额。

### 起始日期

- 统一计算与采集起始日期：**2024-01-01**（`DEFAULT_START`）。
- 看板业务展示起始日期：**2024-01-01**（`FLOW_DISPLAY_START`）。
- 已有缓存中更早的历史数据**原样保留，不删除、不覆盖、不重建**；采集程序写 CSV 时会与旧 CSV 合并，不会截断历史行。
- 增量更新机制保持不变：已有缓存优先复用，只补缺失日期。

### 缓存结构

```text
output/fundflow_cache/
├── nav/               # ETF 单位净值，按 ETF 代码增量缓存
├── sse_daily/         # 上交所份额，按交易日缓存
├── szse_monthly/      # 深交所份额，按自然月缓存
└── etf_daily/         # 单只 ETF 资金流计算结果（Share/NAV/Flow）★ 看板唯一数据源

output/宽基ETF_日度资金流.csv            # 历史导出（59 只 ETF + 合计），看板不再读取
output/宽基ETF_指数分类日度资金流.csv    # 历史导出（8 个分类 + 全部合计），看板不再读取
output/宽基ETF_全部资金流.png
output/宽基ETF_指数分类资金流.png
```

### 看板数据源（只读 PKL）

看板**只读取** `etf_daily/{code}.pkl`，不再依赖 CSV：

- `load_flow_board_pkl()`：按分类池逐只读取 PKL，提取 `Share`/`NAV`/`Flow`，按日期对齐并生成「合计」。
- `load_flow_category_pkl()`：按 `FLOW_ETF_POOLS` 动态生成分类汇总。
- `load_flow_dashboard_data()`：看板唯一入口，返回 `(detail, category, status)`。
- 新增 ETF 只要加入分类池且存在有效 PKL，就会自动出现在看板，无需维护 CSV 列。
- PKL 缺失或损坏时只报告原因，**不删除文件、不回退 CSV、不联网**。
- `load_flow_cache()`（CSV 版）保留给采集导出与人工检查，看板不调用。

### `.pkl.bak` 备份策略

`_write_cache()` 采用安全写入：**临时文件 → 校验 → 备份 → 原子替换**。

- 每个缓存最多保留 **1 个** `{name}.pkl.bak`（上一个版本，用于人工回滚），单槽覆盖不累积。
- 写入校验失败时**不产生**新的 `.bak`，原 `.pkl` 保持不变。
- 成功写入后不自动删除备份。
- 看板遍历目录使用 `glob("*.pkl")`，不会匹配 `.pkl.bak`，因此不会重复加载或读到旧版本。

缓存设计原则：

1. 已有有效数据尽量复用，避免重复请求。
2. 缺失数据能够自动补抓（仅采集程序）。
3. 当前交易月份的数据每次刷新。
4. 缓存不完整时不直接当作完整数据使用。
5. 接口失败的数据不作为有效数据写入缓存。
6. 接口或交易所尚未提供某日数据时，该日按 NaN 处理，不中断整轮采集。
7. 单位净值返回 0 或负数时按 NaN 写入；资金流缺失日期同样保持 NaN，绘图直接跳过，不补 0。
8. 缓存文件不上传 GitHub。

### 区间统计口径

区间累计值与净流入/流出交易日按当前累计资金流曲线的最近高点或低点统计；曲线创新高/新低时，区间从此前的相反极值开始。筛选日期范围会同步影响该区间。由 `recent_flow_window()` / `summarize_recent_flow()` / `sort_interval_summary()` 实现。

---

## 7. 指数估值模块

### 宽基指数（`ezquant/index_valuation_GPT.py`）

8 个指数：沪深300、中证A500、创业板、创业板50、科创50、上证50、中证500、中证1000。

- 缓存目录：`output/index_valuation_cache/history/`，每个指数 PE/PB 独立 `.pkl`。
- 统计口径：当前 PE/PB、P25/P50/P75、历史均值、当前百分位、样本数与日期范围。
- 百分位 = 历史估值中小于等于当前值的样本数 / 有效样本数 × 100%。
- 中证A500 额外区分正式发布日期（2024-09-23）前后的两种统计口径，不可混用。
- 新增 `local_only=True`：只读缓存、绝不联网，看板固定使用。
- 历史序列字段：`date`、`value`、`p25`、`p75`（分位由数据层计算，看板只读取、不重算）。

数据质量检查：

```powershell
python tools\check_index_valuation_cache.py
```

### 行业指数（`ezquant/industry_valuation.py`）

覆盖 13 个指数：全指医药、中证医疗、消费50、全指消费、全指信息、中证消费、食品饮料、中证环保、中证传媒、全指金融、证券公司、中证军工、养老产业。

- 缓存：`output/industry_valuation_cache/snapshot.json`。
- 市值加权取目标站按成分股聚合的 `mcw`，不与全市场 `mcw_all` 混用。
- 新增 `local_only=True`：只读快照、绝不联网。
- 历史序列字段：`date`、`value`、`p25`、`p50`、`p75`（分位由快照计算，看板只读取、不重算）。

---

## 8. 宏观环境与性价比看板

### 宏观（`ezquant/macrodata.py`）

- 国债收益率：十年期国债收益率、国债市盈率（100 ÷ 收益率）、中美国债收益率与利差。
- 融资融券：融资额占流通市值、融券余额。
- 缓存：`output/macro_cache/yield_history.json`、`output/macro_cache/margin_history.json`。
- 新增 `local_only=True`：忽略 TTL 只读缓存、绝不联网。

### 性价比看板（`ezquant/jiucaishuo_live.py` + `ezquant/valuation.py`）

- 韭圈儿优先，缺少有效指标时按代码用蛋卷快照补齐。
- PE/PB 分项分数按官方百分位线性映射到 0–10；回撤分数为当前回撤相对窗口历史最大回撤的比例。
- **估值评分 = (PE评分 + PB评分) / 2**，满分 10 分。PE、PB 各自算法不变，仅取平均。
- **总评分 = 估值评分 + 回撤评分**，满分 20 分，按 0–4、4–8、8–12、12–16、16–20 分五档并降序排列。
- 缺失处理：PE 或 PB 任一项缺失时估值评分留空（不把缺失当 0 分参与平均）；回撤缺失时总评分留空。空值排末尾，不参与排序。
- 缓存：`output/jiucaishuo_cache/valuations.json`、`output/jiucaishuo_cache/performance_y10.json`、`output/valuation_cache/danjuan_snapshot.json`。
- 新增 `local_only=True`：只读快照、绝不联网。

---

## 9. 技术分析模块

```powershell
python -m tech_analysis                      # 离线自检（合成行情）
python -m tech_analysis --etf 沪深300ETF      # 真实行情快照
python tech_analysis\generate_data.py        # 增量更新指数与 ETF 行情缓存（默认最近 20 天）
python -m streamlit run tech_analysis\index_board.py   # 创业板指技术指标看板
```

指数行情缓存：`output/index_data_tech_analysis/*.csv`；ETF 前复权行情缓存：`output/index_data_tech_analysis_qfq/*.csv`。

### 一键更新与技术分析日期范围

`tools/update_all.py` 是本地缓存统一更新入口，依次执行：五类缓存采集 → 技术分析行情增量更新 → 前端只读快照导出。
其中技术分析步骤支持 `--start` / `--end` 指定更新区间，参数会透传给 `tech_analysis.generate_data.py`：

```powershell
python tools\update_all.py                                  # 默认只更新最近 20 天技术分析数据
python tools\update_all.py --start 2026-11-01 --end 2026-12-18  # 指定日期区间
python -m tech_analysis.generate_data --start 2026-11-01 --end 2026-12-18  # 单独运行技术分析更新
```

- **默认区间**：不传日期时只更新最近 20 个自然日（含当天），不再扫描更早历史。
- **自定义区间**：只检查、获取并写入 `[开始日期, 结束日期]` 内缺失的交易日，区间之外的历史缓存原样保留，不删除、不覆盖、不重建。
- 行情获取、缓存写入、增量补齐与 60 日 CCI 指标算法完全沿用原有逻辑；有界更新不再重复输出多年前的「当日无行情数据」日志。

---

## 10. 本地 output 数据目录

`output/` 是本地运行数据目录，不上传 GitHub（`.gitignore` 已忽略）。

```text
output/
├── fundflow_cache/                # nav / sse_daily / szse_monthly / etf_daily
├── index_valuation_cache/history/ # 宽基 PE/PB .pkl
├── index_valuation_test/          # 宽基估值检查报告
├── industry_valuation_cache/      # 行业估值 snapshot.json
├── macro_cache/                   # yield_history.json / margin_history.json
├── jiucaishuo_cache/              # 性价比看板快照
├── valuation_cache/               # 蛋卷估值快照
├── index_data_tech_analysis/      # 技术分析指数行情 CSV
└── 宽基ETF_*.csv / *.png          # 资金流输出
```

**严禁删除、移动、覆盖、重建或上传现有 `output/` 缓存数据。** 测试只使用临时目录和模拟数据。

---

## 11. 开发协作约定

1. 在 Windows 本地进行代码开发和测试。
2. 每次修改前，先检查相关模块的实际代码和调用关系。
3. 不随意改变已有公开接口、参数名称和返回数据结构。
4. 修改缓存机制时，优先考虑历史缓存兼容和增量更新。
5. 修改计算逻辑时，检查缺失值、日期对齐、数据来源和计算口径。
6. 看板相关改动必须保证运行时无网络请求。

### 代码修改后的基本检查

```powershell
python -m compileall ezquant tech_analysis examples tools
python -m pytest tests
```

---

## 12. 免责声明

本项目仅用于 Python 学习、量化研究和数据分析，不构成投资建议。

历史数据与模型结果不代表未来收益，实际投资需要考虑交易成本、滑点、流动性、数据质量及模型失效等风险。

## License

MIT License。