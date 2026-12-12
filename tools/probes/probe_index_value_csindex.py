
import akshare as ak
import pandas as pd
from datetime import datetime
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "debug"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

INDEX_POOL = {
    "沪深300": "000300",
    "中证A500": "000510",
    "创业板": "399006",
    "创业板50": "399673",
    "科创50": "000688",
    "上证50": "000016",
    "中证500": "000905",
    "中证1000": "000852",
}

START_DATE = "20160101"
END_DATE = datetime.now().strftime("%Y%m%d")

print("AKShare版本:", ak.__version__)
print("查询区间:", START_DATE, "-", END_DATE)

results = []

for name, code in INDEX_POOL.items():
    print(f"\n{'=' * 55}")
    print(f"测试: {name} ({code})")

    try:
        df = ak.index_hist_csindex(
            symbol=code,
            start_date=START_DATE,
            end_date=END_DATE
        )

        if df.empty:
            print("返回空数据")
            continue

        df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
        pe = pd.to_numeric(df["滚动市盈率"], errors="coerce")
        valid = pe.dropna()

        item = {
            "指数": name,
            "代码": code,
            "总记录": len(df),
            "PE有效记录": len(valid),
            "最早日期": df.loc[valid.index, "日期"].min(),
            "最新日期": df.loc[valid.index, "日期"].max(),
            "最早PE": valid.iloc[0] if len(valid) else None,
            "最新PE": valid.iloc[-1] if len(valid) else None,
            "状态": "成功",
        }

        print("总记录:", item["总记录"])
        print("PE有效记录:", item["PE有效记录"])
        print("最早有效日期:", item["最早日期"])
        print("最新有效日期:", item["最新日期"])

        results.append(item)

    except Exception as e:
        print("调用失败:", repr(e))
        results.append({
            "指数": name,
            "代码": code,
            "状态": f"失败: {e}",
        })

print("\n\n========== 汇总结果 ==========")
result_df = pd.DataFrame(results)
print(result_df.to_string(index=False))

result_df.to_csv(
    OUTPUT_DIR / "index_hist_test_results.csv",
    index=False,
    encoding="utf-8-sig"
)

print("\n结果已保存:", OUTPUT_DIR / "index_hist_test_results.csv")
