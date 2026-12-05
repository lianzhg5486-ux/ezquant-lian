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
| 指数估值 | PE、PB、历史百分位、ROE、股息率 | `ezquant/valuation.py` |
| ETF 资金流 | 宽基 ETF 份额变化及资金流估算 | `ezquant/fundflow.py` |

当前重点完善模块：**ETF 历史资金流看板（fundflow）**。

---

## 2. 项目目录结构

```text
ezquant-lian/
│
├── ezquant/                       # 核心 Python 包
│   ├── __init__.py                # 对外接口
│   ├── data.py                    # ETF、指数行情
│   ├── strategy.py                # 量化策略
│   ├── backtest.py                # 回测引擎
│   ├── portfolio.py               # 投资组合
│   ├── signal.py                  # 每日信号
│   ├── plot.py                    # 图表绘制
│   ├── valuation.py               # 指数估值
│   └── fundflow.py                # ETF 资金流核心模块
│
├── examples/                      # 使用示例
│   ├── quickstart.py              # 快速体验
│   ├── etf_rotation.py            # ETF 轮动示例
│   ├── portfolio_optimization.py  # 组合分析示例
│   └── observation/               # 观察及分析程序
│       ├── etf_flow.py            # 历史资金流数据及图表导出
│       └── fundflow_dashboard.py  # Streamlit 交互式看板
│
├── tools/                         # 辅助工具脚本
├── docs/                          # 项目文档
├── renew-report/                  # 研究及报告相关文件
│
├── output/                        # 本地运行数据，不上传 GitHub
│
├── requirements.txt               # Python 依赖
├── setup.py                       # 项目安装配置
├── LICENSE
└── README.md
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
| 指数估值 | 蛋卷基金 | `danjuanfunds.com` |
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
6. 缓存文件不上传 GitHub。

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

看板采用 Streamlit + Plotly，支持日期筛选、图表交互、数据更新及 CSV 下载。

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
