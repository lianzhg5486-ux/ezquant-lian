# ezquant-lian 📊

**轻量级 A 股 ETF 量化研究工具包**

本项目 Fork 自 [lancelin111/ezquant](https://github.com/lancelin111/ezquant)，在原项目基础上持续开发和完善。

项目使用 Python 开发，基于 AkShare 获取 ETF 和指数行情，提供量化策略、历史回测、投资组合分析、指数估值、ETF 资金流分析及可视化等功能。

项目目前以个人量化研究和学习为主要目标，持续完善数据接口与核心功能。

---

## ✨ 主要功能

| 功能模块 | 功能说明 |
|---|---|
| 行情数据 | ETF、指数历史行情获取，支持单只及批量获取 |
| 交易策略 | 均线交叉、动量、低波轮动、RSI、网格交易 |
| 回测引擎 | 历史策略回测，计算收益率、最大回撤、夏普比率等 |
| 组合管理 | 多 ETF 资产配置、相关性分析、年度收益、再平衡建议 |
| 每日信号 | ETF 技术面分析、低波轮动信号及异常提醒 |
| 数据可视化 | 收益曲线、回撤曲线、资产配置及相关性图表 |
| 指数估值 | 蛋卷基金指数估值数据获取、PE/PB 历史百分位、ROE 及股息率分析 |
| ETF 资金流看板 | 37 只宽基 ETF 历史资金流估算、8 个指数分类汇总 |
| 交互式资金流界面 | Streamlit + Plotly，支持数据更新、图表缩放、日期筛选及 CSV 下载 |

## 📦 安装与环境

### 环境要求

- Python >= 3.8
- AkShare
- pandas
- numpy
- matplotlib
- requests
- Streamlit
- Plotly

### 1. 克隆项目

```bash
git clone https://github.com/lianzhg5486-ux/ezquant-lian.git
cd ezquant-lian
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

如果只需要运行交互式资金流看板，也可以单独安装：

```bash
pip install streamlit plotly
```

---

## 📊 当前 ETF 池

项目在 `ezquant/data.py` 中维护常规行情及策略使用的 ETF 池 `ETF_POOL`。

目前包含以下 5 只 ETF：

| ETF 名称 | 代码 | 类型 |
|---|---|---|
| 证券ETF | 512880 | 券商行业 |
| 中概互联网ETF | 513050 | 跨境互联网 |
| 沪深300ETF | 510300 | 宽基指数 |
| 创业板ETF | 159915 | 宽基指数 |
| 国债ETF | 511010 | 债券资产 |

```python
ETF_POOL = {
    "证券ETF": "512880",
    "中概互联网ETF": "513050",
    "沪深300ETF": "510300",
    "创业板ETF": "159915",
    "国债ETF": "511010",
}
```

注意：常规行情 ETF 池与资金流看板使用的宽基 ETF 池相互独立。资金流看板的 37 只 ETF 及 8 个指数分类统一维护在 `ezquant/fundflow.py` 中。

---

## 🌐 数据源说明

项目采用多数据源架构，根据不同数据类型选择合适的数据源。

| 数据类型 | 数据源 | 用途 |
|---|---|---|
| ETF 历史行情 | AkShare（新浪财经） | ETF 历史价格及成交数据 |
| 普通指数行情 | AkShare（新浪财经） | 指数历史行情 |
| 中证指数行情 | AkShare（中证指数） | 部分指数历史行情 |
| 指数当前估值 | 蛋卷基金 | PE、PB、历史百分位、ROE、股息率 |
| ETF 份额数据 | AkShare（上交所、深交所） | ETF 份额变化及资金流估算 |
| ETF 单位净值 | AkShare（东方财富） | 资金流估算所需的单位净值 |

### 指数估值数据说明

指数估值数据通过蛋卷基金公开接口获取：

https://danjuanfunds.com/djapi/index_eva/dj

当前支持：

- PE、PB
- PE 历史百分位、PB 历史百分位
- ROE
- 股息率
- 估值状态
- 估值日期

目前已获取 63 个指数的估值数据。

注意：

1. 蛋卷估值接口提供的是当前估值快照。
2. 当前估值数据与历史行情数据独立存储和使用。
3. 不将当前估值回填至历史行情，避免回测未来数据泄漏。
4. 指数是否有估值数据，以蛋卷接口实际覆盖情况为准。

### 数据处理原则

1. 统一通过 AkShare 获取行情，不在业务代码中直接编写网站请求。
2. 优先选择非东方财富的数据接口。
3. 不同数据源返回的数据统一转换为项目内部标准字段。
4. 对于数据源未提供的字段，保留缺失值，不人为补造。
5. 数据接口不可用时，可在 AkShare 内寻找其他合适的数据接口进行替换。

### 当前数据限制

- ETF 使用新浪历史行情接口，目前获取的是不复权数据。
- 当前 ETF 接口不支持前复权和后复权，`adjust` 仅支持默认空字符串。
- 新浪普通指数接口不提供成交金额和 PE 等部分字段，缺失值保留为 NaN。
- 部分中证指数数据可能缺少 OHLC 字段，按实际返回情况处理。
- ETF 资金流属于基于份额和单位净值的估算数据，并非交易所公布的官方净申赎金额。

---

## 🚀 核心功能使用

### 1. 获取单只 ETF 行情

```python
from ezquant import get_etf

df = get_etf("沪深300ETF", start="2024-01-01")
print(df.tail())
```

返回字段：

`Open`、`High`、`Low`、`Close`、`Volume`、`Amount`。

### 2. 批量获取 ETF 行情

```python
from ezquant import get_etfs, ETF_POOL

prices = get_etfs(
    list(ETF_POOL.keys()),
    start="2024-01-01"
)

print(prices.tail())
```

### 3. 获取指数行情

```python
from ezquant import get_index

df = get_index(
    "沪深300指数",
    start="2024-01-01"
)

print(df.tail())
```

### 4. 使用交易策略

```python
from ezquant import get_etf
from ezquant.strategy import ma_crossover, momentum, rsi_signal

close = get_etf(
    "沪深300ETF",
    start="2022-01-01"
)["Close"]

signal_ma = ma_crossover(close, fast=10, slow=30)
signal_mom = momentum(close, lookback=20, hold_days=5)
signal_rsi = rsi_signal(close, period=14)
```

信号约定：

- 1：持有
- 0：空仓

### 5. 策略回测

```python
from ezquant import get_etf, backtest
from ezquant.strategy import ma_crossover
from ezquant.backtest import print_result

close = get_etf(
    "沪深300ETF",
    start="2022-01-01"
)["Close"]

signal = ma_crossover(close, fast=10, slow=30)
result = backtest(close, signal)

print_result(result, "均线交叉策略")
```

回测指标包括总收益率、年化收益率、最大回撤、夏普比率、Calmar 比率、年化波动率、胜率及盈亏比等。

### 6. ETF 低波轮动策略

```python
from ezquant import get_etfs, ETF_POOL
from ezquant.strategy import low_volatility_rotation

prices = get_etfs(
    list(ETF_POOL.keys()),
    start="2022-01-01"
)

weights = low_volatility_rotation(
    prices,
    lookback_months=3,
    top_n=3
)

print(weights.tail())
```

### 7. 每日 ETF 信号报告

```python
from ezquant import generate_signals

report = generate_signals()
print(report)
```

### 8. 投资组合管理

```python
from ezquant import Portfolio

portfolio = Portfolio({
    "国债ETF": 0.5,
    "沪深300ETF": 0.3,
    "证券ETF": 0.2
})

portfolio.load_data(start="2022-01-01")

portfolio.summary()
print(portfolio.correlation())
print(portfolio.annual_returns())
print(portfolio.rebalance_suggestion())
```

### 9. ETF 指数估值查询

```python
from ezquant import get_etf_valuation

result = get_etf_valuation("159915")
print(result)
```

也可以直接查询指数估值：

```python
from ezquant import get_index_valuation

result = get_index_valuation("沪深300指数")
print(result)
```

获取全部指数估值：

```python
from ezquant import get_all_index_valuations

df = get_all_index_valuations()
print(df)
```

---

## 📈 宽基 ETF 历史资金流看板

项目提供宽基 ETF 历史资金流分析功能，覆盖 **37 只 ETF、8 个指数分类**。

历史数据默认从 `2020-01-01` 开始回补。

### 资金流计算口径

采用 ETF 份额变化估算每日资金净流入：

```text
某 ETF 某日资金流（亿元）
    = (当日基金份额 - 上一交易日基金份额)
      × 当日单位净值 / 1e8
```

说明：

- 份额增加对应资金净流入。
- 份额减少对应资金净流出。
- 单位净值采用资金归属日对应的 ETF 单位净值。
- 计算结果单位为亿元。

该指标是基于基金份额变化和单位净值估算的资金流，不等同于交易所公布的官方净申赎金额，也不代表二级市场全部成交资金流向。

### 数据来源

| 数据类型 | AkShare 接口 | 用途 |
|---|---|---|
| ETF 交易日历 | `fund_etf_hist_em` | 获取 ETF 历史交易日期 |
| 上交所 ETF 份额 | `fund_etf_scale_sse` | 获取上交所每日 ETF 份额快照 |
| 深交所 ETF 份额 | `fund_scale_daily_szse` | 获取深交所 ETF 历史份额 |
| ETF 单位净值 | `fund_exchange_nav_hist_em` | 获取资金流计算所需单位净值 |

### 交互式看板

采用 **Streamlit + Plotly** 构建本地交互式网页看板，不再需要通过 PNG 图片查看资金流变化。

主要功能：

- 全部宽基 ETF 合计资金流总览。
- 8 个指数分类及全部合计的资金流对比。
- 单只 ETF 资金流查看。
- 累计资金流曲线与每日资金流柱状图。
- 日期范围筛选。
- 鼠标悬停查看具体交易日数据。
- 图表放大、缩小、拖动和时间轴选择。
- 日度数据表格查看。
- 筛选后的数据 CSV 下载。
- 点击更新数据后重新获取数据并刷新看板。

### 启动交互式看板

在项目根目录打开终端：

```bash
pip install streamlit plotly
```

启动：

```bash
python -m streamlit run examples/observation/fundflow_dashboard.py
```

启动成功后，在浏览器打开：

```text
http://localhost:8501
```

Windows 用户也可以在 VS Code 集成终端中执行以上命令。

注意：

1. 看板运行期间需要保持启动服务的终端窗口开启。
2. 关闭终端会停止本地看板服务。
3. 点击看板中的「更新数据」按钮，可以触发数据更新并刷新图表。
4. 首次运行需要获取历史数据，耗时取决于数据源响应速度及网络状况。

### 原始资金流数据程序

如果不使用交互式界面，也可以直接运行：

```bash
python examples/observation/etf_flow.py
```

### 输出文件

程序运行后，在 `output/` 目录生成：

| 文件名 | 内容 |
|---|---|
| `宽基ETF_日度资金流.csv` | 37 只 ETF 的日度资金流明细及合计 |
| `宽基ETF_指数分类日度资金流.csv` | 8 个指数分类及全部合计的日度资金流 |
| `宽基ETF_全部资金流.png` | 37 只 ETF 合计资金流图 |
| `宽基ETF_指数分类资金流.png` | 8 个指数分类及全部合计的资金流图 |

### 缓存机制

历史数据缓存在：

```text
output/fundflow_cache/
```

缓存内容包括：

- 上交所每日 ETF 份额快照。
- 深交所 ETF 按月份额数据。
- ETF 单位净值历史数据。

缓存设计原则：

1. 已结束月份的数据优先读取本地缓存。
2. 当前自然月的数据强制刷新，避免月中缓存过期。
3. 成功获取的数据写入缓存，减少重复请求。
4. 请求失败的数据不作为成功结果写入缓存，后续可以重新获取。
5. 缓存文件属于本地数据，不建议提交到 GitHub。

### 数据处理原则

1. 不对缺失的 ETF 资金流数据直接补零。
2. ETF 成立前没有历史份额或净值数据时保留缺失值。
3. 分类汇总按照实际可用 ETF 数据计算。
4. 分类汇总使用有效数据求和，避免全部缺失时被错误处理为零。
5. 累计资金流曲线由日度资金流逐日累加，不进行平滑处理。

核心计算模块：

`ezquant/fundflow.py`

原始示例：

`examples/observation/etf_flow.py`

交互式看板：

`examples/observation/fundflow_dashboard.py`

---

## 📂 项目结构

```text
ezquant-lian/
│
├── ezquant/
│   ├── __init__.py
│   ├── data.py
│   ├── strategy.py
│   ├── backtest.py
│   ├── portfolio.py
│   ├── signal.py
│   ├── plot.py
│   ├── fundflow.py
│   └── valuation.py
│
├── examples/
│   ├── quickstart.py
│   ├── etf_rotation.py
│   ├── portfolio_optimization.py
│   └── observation/
│       ├── etf_flow.py
│       └── fundflow_dashboard.py
│
├── tools/
│   └── patch_fundflow_cache.py
│
├── docs/
├── renew-report/
├── requirements.txt
├── setup.py
└── README.md
```

---

## 🛠️ 项目开发计划

1. 完成 AkShare 行情数据接口适配。
2. 验证 `ezquant` 核心模块的运行情况。
3. 完善策略与回测功能。
4. 持续完善宽基 ETF 历史资金流看板及数据质量检查。
5. 优化资金流数据增量更新和缓存机制。
6. 逐步开展 ETF 策略研究和实盘前验证。
7. 后续根据实际需求扩展数据分析及可视化功能。

---

## ⚠️ 免责声明

本项目仅用于 Python 学习、量化研究及策略回测，不构成任何投资建议。

历史回测表现不代表未来收益。实际投资还需要考虑交易成本、滑点、流动性、数据质量以及策略失效等风险。

## 📄 License

本项目采用 MIT License，具体以仓库中的 LICENSE 文件为准。

---

**项目地址：**

https://github.com/lianzhg5486-ux/ezquant-lian

**上游项目：**

https://github.com/lancelin111/ezquant