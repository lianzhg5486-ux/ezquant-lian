# ezquant-lian

**A股 ETF 量化研究工具包**

GitHub：https://github.com/lianzhg5486-ux/ezquant-lian

本项目基于 Python 开发，Fork 自 [lancelin111/ezquant](https://github.com/lancelin111/ezquant)，主要用于 A 股 ETF 数据获取、量化策略研究、历史回测、投资组合分析、指数估值及 ETF 资金流分析。

目前以个人量化研究和持续完善功能为主。

---

## 1. 项目主要功能

| 模块 | 主要功能 | 核心文件 |
|---|---|---|
| 行情数据 | ETF、指数历史行情获取 | `ezquant/data.py` |
| 量化策略 | 均线、动量、RSI、低波轮动、网格等 | `ezquant/strategy.py` |
| 回测引擎 | 策略收益、回撤、夏普、胜率等指标 | `ezquant/backtest.py` |
| 投资组合 | 资产配置、相关性、年度收益、风险分析 | `ezquant/portfolio.py` |
| 每日信号 | ETF 技术分析及信号报告 | `ezquant/signal.py` |
| 数据可视化 | 收益曲线、回撤、资产配置图 | `ezquant/plot.py` |
| 指数估值（蛋卷） | PE、PB、历史百分位、ROE、股息率 | `ezquant/valuation.py` |
| 指数估值（历史序列） | 宽基指数 PE、PB 十年历史与缓存 | `ezquant/index_valuation_GPT.py` |
| 行业指数估值 | 13 个中证行业/主题指数 PE/PB、中位数与市值加权分位 | `ezquant/industry_valuation.py` |
| 宏观收益率 | 中国/美国 10 年期国债收益率、国债市盈率 | `ezquant/macrodata.py` |
| 融资融券 | 融资余额、融券余额、融资额占流通市值十年序列 | `ezquant/macrodata.py` |
| 韭圈儿实时估值 | 实时估值、历史分位、回撤与评分 | `ezquant/jiucaishuo_live.py` |
| ETF 资金流 | 宽基 ETF 份额变化及资金流估算 | `ezquant/fundflow.py` |
| 技术分析 | 均线、MACD、RSI、布林带、ATR 及形态标签 | `tech_analysis/` |
| 指数行情（技术分析） | 腾讯 `index_zh_daily_tx`，前复权日线，8 宽基 + 13 行业指数 | `tech_analysis/index_data.py` |

当前重点完善模块：**ETF 历史资金流看板（fundflow）**。

`ezquant/` 侧重基本面与资金面；技术分析独立放在 `tech_analysis/`，只依赖 pandas / numpy，行情由 `ezquant.data` 提供，避免与库代码耦合。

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
│   ├── valuation.py               # 指数估值快照（蛋卷）
│   ├── index_valuation_GPT.py     # 指数估值十年历史序列（当前使用）
│   ├── index_valuation.py         # 指数估值旧版（停止演进，仅保留）
│   ├── macrodata.py               # 宏观收益率与融资融券统一时序
│   ├── jiucaishuo_live.py         # 韭圈儿实时估值与回撤
│   ├── strategy.py                # 量化策略
│   ├── signal.py                  # 每日信号
│   ├── portfolio.py               # 投资组合
│   ├── backtest.py                # 回测引擎
│   └── plot.py                    # 图表绘制
│
├── tech_analysis/                 # 技术分析（与 ezquant 并列的独立包）
│   ├── __init__.py                # 对外接口
│   ├── index_data.py              # 指数行情数据源（腾讯 index_zh_daily_tx）
│   ├── indicators.py              # MA/EMA、MACD、RSI、布林带、TR/ATR
│   ├── signals.py                 # 金叉死叉、趋势、超买超卖等形态标签
│   └── __main__.py                # 自检入口：python -m tech_analysis
│
├── examples/                      # ② 示例与看板入口
│   ├── quickstart.py              # 快速体验
│   ├── etf_rotation.py            # ETF 轮动示例
│   ├── portfolio_optimization.py  # 组合分析示例
│   └── observation/               # 观察及分析程序
│       ├── etf_flow.py            # 历史资金流数据及图表导出
│       └── fundflow_dashboard.py  # Streamlit 交互式看板（唯一看板入口）
│
├── tests/                         # ③ 自动化单元测试
│   ├── conftest.py                # 测试路径引导，保证可导入 ezquant
│   ├── test_fundflow_recent_period.py
│   ├── test_jiucaishuo_live.py
│   ├── test_macrodata.py
│   ├── test_tech_analysis.py
│   └── test_tech_analysis_index_data.py
│
├── tools/                         # ④ 可复用工具脚本
│   ├── build_mobile_dashboard.py  # 生成手机版静态看板
│   ├── mobile_dashboard_template.html
│   ├── build_static_site.py       # 生成加密静态网站版看板（桌面+移动）
│   ├── static_site_template.html
│   ├── check_index_valuation_cache.py
│   ├── patch_fundflow_cache.py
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
│   ├── images/                    # README 配图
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
- **放 `tech_analysis/`**：技术分析专用代码（指标、形态、信号），与 `ezquant` 并列；只依赖 pandas / numpy，不直接联网，行情统一从 `ezquant.data` 取。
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

技术分析模块自带离线自检（不联网）与真实行情快照：

```powershell
python -m tech_analysis
python -m tech_analysis --etf 沪深300ETF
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
| 指数估值快照（公共模块） | 蛋卷基金 | `danjuanfunds.com` |
| 性价比看板估值与回撤 | 韭圈儿（蛋卷补缺） | 指数估值及表现 API |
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

## 静态网站版看板（可选）

`tools/build_static_site.py` 可以把同一套数据打包成一个可独立部署的网站（单文件 `index.html`），页面结构对齐 Streamlit 看板：

```powershell
python tools\build_static_site.py 你的口令
# 输出：output/static_site/index.html
```

页面内容：

- **指数看板**：宽基指数估值图、宽基指数估值表、行业指数估值图（小图/卡片/合并，全部或近10年，市盈率/市净率）、行业指数估值表（中位数/市值加权）。
- **市场环境**：国债收益率（十年期收益率、国债市盈率、中美国债收益率与利差三图平铺）、融资融券（融资额占流通市值、融券余额两图平铺）。
- **资金流**：区间累计资金流一览表（「全部合计」置顶，其余按区间累计降序）+ 指标卡 + 总览/分类走势图；支持分类切换和起止日期筛选。
- **性价比看板**：韭圈儿估值与评分表。

交互：Plotly 图表支持悬停、滚轮/框选缩放、双击重置，缩放后纵轴自动适配可见区间；口令解锁支持「在本机记住口令」，下次打开自动进入。

实现说明：

- 数据：构建时读取本地资金流 CSV、宽基与行业估值缓存、宏观接口和韭圈儿快照，导出为 JSON。
- 加密：JSON 先 gzip 压缩，再用 PBKDF2-HMAC-SHA256（20 万次迭代）+ AES-256-GCM 加密；浏览器用 Web Crypto + `DecompressionStream` 解密，口令不写入任何文件。
- 部署：把 `index.html` 放到任意静态托管（GitHub Pages、对象存储等）即可；页面从 CDN 加载 Plotly.js，需要联网，浏览器需支持 `DecompressionStream`（Chrome 80+ / Safari 16.4+）。
- 局限：数据是构建时快照，页面上的「更新数据」按钮没有后端可调用；需要新数据时重新运行构建脚本（后续可接 GitHub Actions 定时重建）。

## 指数估值历史模块（GPT版）

核心文件：

- `ezquant/index_valuation_GPT.py`
- `tools/check_index_valuation_cache.py`

旧版 `ezquant/index_valuation.py` 保持不变，新版独立开发。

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

## 行业指数估值模块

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


### ETF 范围

目前维护 8 个宽基指数分类，共 37 只 ETF：

- 沪深300
- 中证A500
- 创业板
- 创业板50
- 科创50
- 上证50
- 中证500
- 中证1000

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
合并 37 只 ETF 明细
      │
      ▼
生成 8 个指数分类及全部合计
      │
      ▼
输出 CSV、图表及看板数据
```

### 缓存机制

资金流缓存统一保存在：

```text
output/fundflow_cache/
```

目前采用以下缓存分类：

| 目录 | 内容 | 缓存方式 |
|---|---|---|
| `nav/` | ETF 单位净值 | 按 ETF 代码增量缓存，兼容历史区间缓存 |
| `sse_daily/` | 上交所份额 | 按交易日缓存 |
| `szse_monthly/` | 深交所份额 | 按自然月缓存 |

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

看板采用 Streamlit + Plotly，支持日期筛选、图表交互、数据更新及 CSV 下载。所有 Plotly 图表在横向缩放（滚轮或框选）或双击重置后，纵轴会自动适配当前可见区间的数据范围：页面底部通过 `components.html` 注入一段同源脚本，监听 `plotly_relayout` 事件后按可见区间重算 y 轴范围（留 6% 余量），多子图图表逐个纵轴处理。纵轴仍保持 `fixedrange` 锁定，只由该脚本按可见区间调整，鼠标缩放只影响横轴，图表像素高度不变。

新增的「性价比看板」通过 `ezquant/jiucaishuo_live.py` 获取韭圈儿官方估值和表现数据；韭圈儿没有有效估值时按代码尝试蛋卷快照。看板保留历史估值页面原有指数池之外的独立指数配置，不修改 `ezquant/index_valuation_GPT.py` 的本地缓存流程。PE/PB 分项分数按官方百分位线性映射到 0–10 分；回撤分数为当前回撤相对窗口历史最大回撤的比例，历史最大回撤对应 10 分。总分为三个分项相加（满分 30），按每 6 分分为五档并降序排列；任一分项缺失时总分留空并排在末尾。回撤实际统计区间在看板备注中说明。

「市场环境」页通过 `ezquant/macrodata.py` 统一取数，侧栏只保留「国债收益率」和「融资融券」两个入口，页面内把各自的子图按单列自上而下平铺：

- 国债收益率：十年期国债收益率、国债市盈率（100 ÷ 收益率）、中美国债收益率与利差，三张图同页展示。
- 融资融券：融资额占流通市值、融券余额，两张图同页展示。

宏观数据优先读取目标站公开聚合接口，收益率缺失时回退 AKShare 中美国债接口；融资余额和融券余额回退 AKShare 沪深交易所汇总接口（元换算为亿元，只取两市同日都有数据的交易日）。融资额占流通市值缺少已验证的公开分母，回退数据源不推算该比率，页面会给出提示。缓存文件为 `output/macro_cache/yield_history.json` 和 `output/macro_cache/margin_history.json`，有效期 12 小时。

---

## 6. 本地 Output 数据目录

`output/` 是本地运行数据目录，不上传 GitHub。

```text
output/
│
├── fundflow_cache/
│   ├── nav/                       # ETF 单位净值缓存
│   │   └── ...
│   │
│   ├── sse_daily/                 # 上交所每日份额缓存
│   │   └── ...
│   │
│   └── szse_monthly/              # 深交所每月份额缓存
│       └── ...
│
├── 宽基ETF_日度资金流.csv
├── 宽基ETF_指数分类日度资金流.csv
├── 宽基ETF_全部资金流.png
└── 宽基ETF_指数分类资金流.png
```

以上是资金流模块目前使用的主要输出结构。
output/
│
├── fundflow_cache/
│   ├── nav/
│   ├── sse_daily/
│   └── szse_monthly/
│
├── index_valuation_cache/
│   └── history/
│       ├── 000300.SH_PE.pkl
│       ├── 000300.SH_PB.pkl
│       ├── 000510.SH_PE.pkl
│       ├── 000510.SH_PB.pkl
│       └── ...                  # 其他指数 PE/PB 缓存
│
├── index_valuation_test/
│   ├── valuation_summary.csv
│   ├── cache_quality_detail.csv
│   └── cache_quality_pair_check.csv
│
└── 资金流及其他测试输出文件

其他模块如果后续需要保存数据、图表、报告或日志，也统一放在 `output/` 下，并按功能建立子目录。

Git 忽略规则：

```gitignore
/output/
```

README 只记录目录用途，不上传实际运行数据和缓存文件。

---

## 7. 其他模块使用入口

常用对外接口集中在 `ezquant/__init__.py`。

```python
from ezquant import (
    get_etf,
    get_etfs,
    get_index,
    backtest,
    Portfolio,
    generate_signals,
    get_etf_valuation,
    get_index_valuation,
    get_flow_board,
)
```

快速运行示例：

```powershell
python examples\quickstart.py
```

---

## 8. 开发协作约定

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

## 9. 当前开发重点

1. 持续完善 ETF 资金流看板。
2. 优化 NAV、上交所及深交所份额缓存。
3. 提升历史数据获取效率，减少重复请求。
4. 加强数据完整性检查，避免缺失数据影响资金流结果。
5. 优化资金流图表和交互式看板体验。
6. 持续完善量化策略、回测及组合分析功能。

---

## 10. 免责声明

本项目仅用于 Python 学习、量化研究和策略回测，不构成投资建议。

历史回测结果不代表未来收益，实际投资需要考虑交易成本、滑点、流动性、数据质量及策略失效等风险。

## License

MIT License。
