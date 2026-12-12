
"""
ezquant - A股 ETF 资金流研究平台
================================

项目定位：围绕 A 股 ETF 资金流开展研究，指数估值与性价比分析为主要研究
功能，宏观市场环境为辅助功能。

主要模块：
- data: ETF、指数历史行情（AkShare）
- fundflow: ETF 资金流看板（份额变化 × 净值估算净流入）
- valuation: 指数估值快照（蛋卷），性价比看板的回退数据源
- index_valuation_GPT: 宽基指数 PE/PB 十年历史与分位
- industry_valuation: 行业指数 PE/PB 历史与市值加权汇总
- jiucaishuo_live: 韭圈儿实时估值、回撤与性价比评分
- macrodata: 国债收益率、中美利差、融资融券
"""

__version__ = "0.2.0"
__author__ = ""

# ============================================================
# ETF、指数历史行情：AkShare
# ============================================================

from ezquant.data import (
    get_etf,
    get_etfs,
    get_index,
    list_etfs,
    list_indices,
    ETF_POOL,
    INDEX_POOL,
    ETF_INDEX_MAP,
)

# ============================================================
# ETF 资金流看板：交易所份额 × 单位净值
# ============================================================

from ezquant.fundflow import (
    get_flow_board,
    get_flow_report,
    get_flow_integrity,
    calc_etf_flow,
    get_etf_share,
    get_share_history,
    migrate_share_cache,
    get_etf_nav,
    format_flow_board,
    list_flow_etfs,
    HS300_FLOW_ETF_POOL,
)

# ============================================================
# 指数估值快照：蛋卷基金（性价比看板回退数据源）
# ============================================================

from ezquant.valuation import (
    get_all_index_valuations,
    get_index_valuation,
    list_valuation_indices,
    get_etf_valuation,
)

# ============================================================
# 宽基指数估值历史：韭圈儿 PE/PB 序列
# ============================================================

from ezquant.index_valuation_GPT import (
    get_index_valuation_history,
    get_all_index_valuation_histories,
)

# ============================================================
# 行业指数估值：目标站日频 PE/PB 与市值加权汇总
# ============================================================

from ezquant.industry_valuation import (
    INDUSTRY_INDEX_POOL,
    get_industry_history,
    get_industry_summary,
    get_industry_valuation_data,
)

# ============================================================
# 性价比看板：韭圈儿实时估值、回撤与评分
# ============================================================

from ezquant.jiucaishuo_live import (
    build_jiucaishuo_valuation_board,
    get_jiucaishuo_index_valuations,
    get_jiucaishuo_performance,
    merge_valuation_sources,
)

# ============================================================
# 宏观收益率与融资融券统一时序：目标站优先，AKShare 回退
# ============================================================

from ezquant.macrodata import (
    get_macro_margin_data,
    get_macro_yield_data,
    get_margin_frame,
    get_ten_year_yield_frame,
    margin_frame_to_series,
    points_to_series,
    series_percentile,
    treasury_pe_from_yield,
)
