
import os
import akshare as ak


def test_api(name, func):
    print(f"\n{'=' * 55}")
    print(f"测试：{name}")

    try:
        df = func()

        if df is None:
            print("返回结果：None")
            return

        print(f"获取成功，数据行数：{len(df)}")
        print(f"字段：{list(df.columns)}")

        if not df.empty:
            print(df.head(3).to_string(index=False))
        else:
            print("接口返回空数据")

    except Exception as e:
        print(f"获取失败：{type(e).__name__}: {e}")


print("AkShare 版本：")
print(getattr(ak, "__version__", "未知"))

print("\n代理环境变量：")
for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
    print(f"{key}: {'已设置' if os.environ.get(key) else '未设置'}")


# 1. 上交所：单日全市场ETF份额快照
test_api(
    "上交所ETF份额",
    lambda: ak.fund_etf_scale_sse(date="20200301")
)

# 2. 深交所：只请求10天
test_api(
    "深交所ETF份额",
    lambda: ak.fund_scale_daily_szse(
        start_date="20200301",
        end_date="20200310",
        symbol="ETF",
    )
)

# 3. 东方财富：510300单位净值
test_api(
    "ETF单位净值",
    lambda: ak.fund_exchange_nav_hist_em(
        fund="510300",
        start_date="20200301",
        end_date="20200310",
    )
)

# 4. 东方财富：510300交易日线
test_api(
    "ETF交易日历",
    lambda: ak.fund_etf_hist_em(
        symbol="510300",
        period="daily",
        start_date="20200301",
        end_date="20200310",
        adjust="",
    )
)

print("\n接口测试结束")
