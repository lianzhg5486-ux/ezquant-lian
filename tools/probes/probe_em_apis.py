"""东方财富（_em）接口连通性探测

参照 ezquant/fundflow.py 中实际使用的接口参数，逐项测试东财接口当前是否可用：
耗时、行数、字段、首行样例、失败原因。

运行：
    python tools/probes/probe_em_apis.py
"""

import os
import time
import traceback

import akshare as ak


def test_api(name, func, retries=1):
    print(f"\n{'=' * 60}")
    print(f"测试：{name}")
    for attempt in range(retries + 1):
        started = time.perf_counter()
        try:
            df = func()
            elapsed = time.perf_counter() - started
            if df is None:
                print(f"  返回 None（{elapsed:.2f}s）")
                return
            print(f"  成功  行数={len(df)}  耗时={elapsed:.2f}s")
            print(f"  字段：{list(df.columns)}")
            if not df.empty:
                print(df.head(3).to_string(index=False))
            else:
                print("  接口返回空数据")
            return
        except Exception as exc:
            elapsed = time.perf_counter() - started
            print(f"  失败({attempt + 1}/{retries + 1})  {elapsed:.2f}s "
                  f"{type(exc).__name__}: {exc}")
            if attempt >= retries:
                traceback.print_exc()
            else:
                time.sleep(2)


print("AkShare 版本：", getattr(ak, "__version__", "未知"))
print("代理环境变量：")
for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
    print(f"  {key}: {'已设置' if os.environ.get(key) else '未设置'}")


# 1. 项目在用：ETF 单位净值（fundflow.py: ak.fund_exchange_nav_hist_em）
test_api(
    "东财 基金净值历史 fund_exchange_nav_hist_em(510300)",
    lambda: ak.fund_exchange_nav_hist_em(
        fund="510300", start_date="20260101", end_date="20261231"
    ),
)

# 2. 项目在用：ETF 日线行情
test_api(
    "东财 ETF日线 fund_etf_hist_em(510300)",
    lambda: ak.fund_etf_hist_em(
        symbol="510300",
        period="daily",
        start_date="20260101",
        end_date="20261231",
        adjust="",
    ),
)

# 3. 全市场 ETF 实时快照（含资金流字段）
test_api("东财 全市场ETF快照 fund_etf_spot_em()", lambda: ak.fund_etf_spot_em())

# 4. 全市场基金净值快照
test_api("东财 全市场基金净值 fund_exchange_nav_em()", lambda: ak.fund_exchange_nav_em())

# 5. 基金规模变动（季度，可作为份额替代口径参考）
test_api("东财 基金规模变动 fund_scale_change_em()", lambda: ak.fund_scale_change_em())

# 6. 基金代码名称表
test_api("东财 基金代码表 fund_name_em()", lambda: ak.fund_name_em())

# 7. 场内基金排行
test_api("东财 场内基金排行 fund_exchange_rank_em()", lambda: ak.fund_exchange_rank_em())

# 8. 基金估值
test_api(
    "东财 基金估值 fund_value_estimation_em('全部')",
    lambda: ak.fund_value_estimation_em(symbol="全部"),
)

# 9. 基金基本信息
test_api(
    "东财 开放式基金历史 fund_open_fund_info_em(510300, 单位净值走势)",
    lambda: ak.fund_open_fund_info_em(
        symbol="510300", indicator="单位净值走势", period="成立来"
    ),
)

# 10. 基金持仓（510300 为 ETF，用 000001 场外验证接口通断）
test_api(
    "东财 基金持仓 fund_portfolio_hold_em(000001, 2025)",
    lambda: ak.fund_portfolio_hold_em(symbol="000001", date="2025"),
)

# 11. 分红送配
test_api(
    "东财 基金分红 fund_cf_em(2025)",
    lambda: ak.fund_cf_em(year="2025", fund_type="", rank="FSRQ", sort="desc", page=-1),
)

print("\n探测结束")
