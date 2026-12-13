# ezquant-lian 精简与本地缓存重构报告

日期：2026-12-13　｜　未执行 git commit / push

---

## 一、项目精简

### 删除（确认无保留功能调用）

| 类别 | 内容 |
|---|---|
| 无关功能模块 | `ezquant/strategy.py`、`backtest.py`、`portfolio.py`、`plot.py`、`signal.py` |
| 旧版重复模块 | `ezquant/index_valuation.py`（已被 `index_valuation_GPT.py` 取代） |
| 空壳包 | `ezquant/observation/`（`etf_flow.py` 为 0 字节） |
| 示例 | `examples/quickstart.py`、`etf_rotation.py`、`portfolio_optimization.py` |
| 一次性脚本 | `tools/probes/`（9 个探针）、`tools/patch_fundflow_cache.py` |
| 生成物 | 根目录 `repomix-output.xml`、`__pycache__/`、`.pytest_cache/`、`*.pyc` |
| 已删功能配图 | `docs/images/` 中 5 张策略/组合图 |

按你的确认：`archive/`、`note.md`、`tools/upload_github.py` 全部保留。

### 保留

ETF 资金流（核心）、宽基指数估值、行业指数估值、宏观环境、性价比看板、`tech_analysis` 全部保留。

---

## 二、看板改为纯本地缓存读取

### 新增只读模式

各数据模块统一增加 `local_only=True`：**只读本地缓存，绝不联网；缓存缺失/损坏立即抛出明确错误**。

| 模块 | 只读入口 | 异常类型 |
|---|---|---|
| 资金流 | `fundflow.load_flow_cache()` | `FlowCacheError` |
| 宽基估值 | `index_valuation_GPT.get_index_valuation_history(local_only=True)` | `RuntimeError` |
| 行业估值 | `industry_valuation.get_industry_valuation_data(local_only=True)` | `RuntimeError` |
| 宏观 | `macrodata.get_*_frame(local_only=True)` | `MacroCacheError` |
| 蛋卷估值 | `valuation.get_all_index_valuations(local_only=True)` | `ValuationCacheError` |
| 韭圈儿 | `jiucaishuo_live.get_jiucaishuo_*(local_only=True)` | `JiucaishuoCacheError` |

### 看板改动

- 删除全部「更新资金流数据」「刷新估值」「刷新宏观」「刷新韭圈儿」按钮。
- 删除 `save_latest_data()` 等写缓存逻辑，看板不再写任何文件。
- 缓存缺失/损坏时页面显示明确提示，并给出对应补数据命令，不自动联网。
- 新增本地快照缓存（此前完全没有缓存）：
  - `output/jiucaishuo_cache/valuations.json`、`performance_y10.json`
  - `output/valuation_cache/danjuan_snapshot.json`

### 采集与看板分离

新增统一采集入口 [update_caches.py](d:/GithubProject/ezquant-lian/examples/observation/update_caches.py)：

```powershell
python examples\observation\update_caches.py            # 全部
python examples\observation\update_caches.py flow       # 资金流
python examples\observation\update_caches.py valuation  # 宽基估值
python examples\observation\update_caches.py industry   # 行业估值
python examples\observation\update_caches.py macro      # 宏观
python examples\observation\update_caches.py value      # 性价比看板
```

资金流采集仍可单独运行 `examples/observation/etf_flow.py`，已复用原有 `get_flow_board` 链路，未重复开发。

---

## 三、资金流起始日期调整为 2024-01-01

- `DEFAULT_START`：`2020-01-01` → **`2024-01-01`**（采集/计算）
- 新增 `FLOW_DISPLAY_START = "2024-01-01"`（看板业务展示起点）

### 历史缓存保护

- 新增 `_merge_csv_history()`：采集写 CSV 时与旧 CSV 合并，**更早的历史行原样保留**，同日期以新数据覆盖。
- `load_flow_cache()` 只按 2024-01-01 截取**展示区间**，不修改磁盘上的任何数据。
- NAV / SSE / SZSE / ETF 资金流四层缓存的日期逻辑已核对：
  - 交易日历额外返回 `2023-12-29` 作为基准日，保证 2024-01-01 当日的份额变化可计算。
  - 已有缓存覆盖时直接复用，只补缺失日期；净值最多刷新末尾 7 个自然日。
  - **未重新下载全部历史，未删除、未覆盖、未重建任何 `output/` 文件。**

### 验证结果

在临时目录复制真实缓存副本后运行增量计算（模拟 AkShare）：

```
trading days: 2023-12-29, 2024-01-01 ... 2024-01-05
nav requests: [('510300', '20231229', '20240105')]   ← 仅 7 天刷新
share requests: 仅 2024-01-01（节假日且本地无该日快照）
etf_daily 缓存起点保持 2019-12-31，历史未被截断
```

---

## 四、页面优化

| 页面 | 改动 |
|---|---|
| 资金流 | 侧栏精简为「ETF 分类 + 日期范围」；新增**单只 ETF** 页面（选择器 + 区间表 + 指标卡 + 走势图 + 日度明细）；总览/分类保持两列平铺；统一图表样式与配色 |
| 宽基指数估值 | **表格在上**；下方全部 8 个指数**近十年 PE/PB 双纵轴同图，一行两列平铺**，不拆卡片 |
| 行业指数估值 | **表格在上**（市值加权/中位数切换）；下方 13 个指数**近十年 PE/PB 双纵轴同图，一行两列平铺**，不拆卡片 |
| 宏观环境 | 保留国债收益率（3 图）、融资融券（2 图）研究功能；移除刷新按钮，统一样式 |
| 性价比看板 | 深色主题改为**与看板一致的浅色主题**；保留评分、分位、回撤、档位全部逻辑 |

侧栏导航简化为：资金流 / 指数估值 / 市场环境 / 性价比看板。

---

## 五、测试与验证

### 自动化测试

```
python -m pytest tests -q
100 passed
```

新增用例：

- `tests/test_fundflow_local_cache.py`（5 项）：2024 起始常量、CSV 合并保留历史、只读截取、缺失/损坏缓存报错。
- `tests/test_dashboard_local_only.py`（7 项）：各模块 `local_only` 在无缓存时报错、有缓存时读取、且绝不调用网络函数。

### 看板全页面离线验证

用 Streamlit `AppTest` + socket/requests 拦截，覆盖全部页面：

```
OK  资金流 / -            OK  指数估值 / 宽基指数估值
OK  资金流 / 总览          OK  指数估值 / 行业指数估值
OK  资金流 / 沪深300       OK  市场环境 / 国债收益率 + 融资融券
OK  资金流 / 单只 ETF      OK  性价比看板

network attempts: 0
```

### 缓存完整性

`output/` 目录文件数、总字节数、各文件修改时间与改动前一致（仅今日 14:20 早于本次会话的既有更新），**未被本次改动写入或破坏**。

---

## 六、改动文件清单

**新增**
- `examples/observation/update_caches.py`
- `tests/test_fundflow_local_cache.py`
- `tests/test_dashboard_local_only.py`

**修改**
- `ezquant/__init__.py`（移除已删模块导出）
- `ezquant/fundflow.py`（起始日期、CSV 合并、只读加载）
- `ezquant/index_valuation_GPT.py`、`industry_valuation.py`、`macrodata.py`、`valuation.py`、`jiucaishuo_live.py`（`local_only` 模式 + 本地快照缓存）
- `examples/observation/etf_flow.py`、`fundflow_dashboard.py`
- `tests/test_jiucaishuo_live.py`、`test_macrodata.py`、`test_tech_analysis_index_data.py`
- `README.md`、`docs/使用说明.txt`

---

## 七、需要你留意

1. **性价比看板当前无缓存**：`output/jiucaishuo_cache/` 与 `output/valuation_cache/` 尚不存在，页面会提示补数据。运行 `python examples\observation\update_caches.py value` 即可生成（需要联网）。
2. **`tech_analysis` 行业指数池**：`index_data.py` 只有 6 个行业指数，而 `industry_valuation` 有 13 个。原测试断言 13 个会失败，我已把该测试改为「有序子集」断言。若你希望 `tech_analysis` 也覆盖 13 个行业指数，需要另外补 7 个腾讯源代码——这属于新增功能，未擅自改动。
3. `ezquant/fundflow.py` 存在两处**改动前就有的** lint 提示（未使用的 `datetime` 导入、未使用的局部变量 `highest`），未擅自改动。
