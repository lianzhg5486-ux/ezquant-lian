
from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pandas as pd


# ============================================================
# 路径与指数配置
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

CACHE_DIR = PROJECT_ROOT / "output" / "index_valuation_cache" / "history"
REPORT_DIR = PROJECT_ROOT / "output" / "index_valuation_test"

INDEX_POOL = {
    "000300.SH": "沪深300",
    "000510.SH": "中证A500",
    "399006.SZ": "创业板指",
    "399673.SZ": "创业板50",
    "000688.SH": "科创50",
    "000016.SH": "上证50",
    "000905.SH": "中证500",
    "000852.SH": "中证1000",
}

METRICS = ("PE", "PB")


# ============================================================
# 基础工具
# ============================================================

def load_cache(code: str, metric: str) -> pd.DataFrame | None:
    """读取单个 PE/PB 缓存。"""
    path = CACHE_DIR / f"{code}_{metric}.pkl"

    if not path.exists():
        print(f"[缺失缓存] {path.name}")
        return None

    try:
        df = pd.read_pickle(path)
        if not isinstance(df, pd.DataFrame):
            print(f"[格式异常] {path.name}：缓存不是 DataFrame")
            return None

        return df.copy()

    except Exception as exc:
        print(f"[读取失败] {path.name}：{exc}")
        return None


def normalize_cache(df: pd.DataFrame) -> pd.DataFrame:
    """统一日期和数值类型，不修改原始缓存文件。"""
    result = df.copy()

    if "date" not in result.columns:
        raise ValueError("缺少 date 字段")

    if "value" not in result.columns:
        raise ValueError("缺少 value 字段")

    result["date"] = pd.to_datetime(
        result["date"], errors="coerce"
    ).dt.normalize()

    result["value"] = pd.to_numeric(
        result["value"], errors="coerce"
    )

    if "close" in result.columns:
        result["close"] = pd.to_numeric(
            result["close"], errors="coerce"
        )
    else:
        result["close"] = np.nan

    return result


def safe_quantile(series: pd.Series, q: float):
    values = series.dropna()
    if values.empty:
        return np.nan
    return float(values.quantile(q))


def format_number(value, digits=4):
    if pd.isna(value):
        return ""
    return round(float(value), digits)


# ============================================================
# 单份缓存检查
# ============================================================

def inspect_one_cache(
    code: str,
    name: str,
    metric: str,
    raw_df: pd.DataFrame | None,
):
    if raw_df is None:
        return None

    try:
        df = normalize_cache(raw_df)
    except Exception as exc:
        return {
            "code": code,
            "name": name,
            "metric": metric,
            "status": f"结构异常：{exc}",
        }

    values = df["value"]
    valid_values = values.dropna()

    valid_dates = df["date"].dropna()
    duplicated_dates = int(
        df.loc[df["date"].notna(), "date"].duplicated().sum()
    )

    invalid_dates = int(df["date"].isna().sum())
    null_values = int(values.isna().sum())
    non_positive_values = int((values.notna() & (values <= 0)).sum())

    close_values = df["close"].dropna()

    sorted_df = df.dropna(subset=["date"]).sort_values("date")
    latest_row = sorted_df.iloc[-1] if not sorted_df.empty else None

    fetched_at = raw_df.attrs.get("fetched_at", "")

    result = {
        "code": code,
        "name": name,
        "metric": metric,
        "records": len(df),
        "valid_values": len(valid_values),
        "start_date": (
            valid_dates.min().strftime("%Y-%m-%d")
            if not valid_dates.empty else ""
        ),
        "end_date": (
            valid_dates.max().strftime("%Y-%m-%d")
            if not valid_dates.empty else ""
        ),
        "duplicate_dates": duplicated_dates,
        "invalid_dates": invalid_dates,
        "null_values": null_values,
        "non_positive_values": non_positive_values,
        "close_records": len(close_values),
        "close_null_values": int(df["close"].isna().sum()),
        "latest_value": (
            format_number(latest_row["value"])
            if latest_row is not None else np.nan
        ),
        "latest_close": (
            format_number(latest_row["close"])
            if latest_row is not None else np.nan
        ),
        "mean": format_number(valid_values.mean()),
        "p25": format_number(safe_quantile(valid_values, 0.25)),
        "p50": format_number(safe_quantile(valid_values, 0.50)),
        "p75": format_number(safe_quantile(valid_values, 0.75)),
        "p90": format_number(safe_quantile(valid_values, 0.90)),
        "min": format_number(valid_values.min()) if not valid_values.empty else np.nan,
        "max": format_number(valid_values.max()) if not valid_values.empty else np.nan,
        "fetched_at": fetched_at,
    }

    problems = []

    if duplicated_dates:
        problems.append("日期重复")

    if invalid_dates:
        problems.append("日期为空")

    if null_values:
        problems.append("估值为空")

    if non_positive_values:
        problems.append("估值非正数")

    if len(close_values) == 0:
        problems.append("close全部为空")

    result["status"] = "正常" if not problems else "；".join(problems)

    return result


# ============================================================
# PE / PB 配对检查
# ============================================================

def inspect_pair(
    code: str,
    name: str,
    pe_raw: pd.DataFrame | None,
    pb_raw: pd.DataFrame | None,
):
    result = {
        "code": code,
        "name": name,
    }

    if pe_raw is None or pb_raw is None:
        result["status"] = "PE或PB缓存缺失"
        return result

    try:
        pe = normalize_cache(pe_raw)
        pb = normalize_cache(pb_raw)
    except Exception as exc:
        result["status"] = f"结构异常：{exc}"
        return result

    # 日期集合：只比较有效日期
    pe_dates = set(pe["date"].dropna())
    pb_dates = set(pb["date"].dropna())

    common_dates = pe_dates & pb_dates
    pe_only_dates = pe_dates - pb_dates
    pb_only_dates = pb_dates - pe_dates

    result["pe_records"] = len(pe)
    result["pb_records"] = len(pb)
    result["pe_unique_dates"] = len(pe_dates)
    result["pb_unique_dates"] = len(pb_dates)
    result["common_dates"] = len(common_dates)
    result["pe_only_dates"] = len(pe_only_dates)
    result["pb_only_dates"] = len(pb_only_dates)

    result["pe_start"] = (
        min(pe_dates).strftime("%Y-%m-%d") if pe_dates else ""
    )
    result["pe_end"] = (
        max(pe_dates).strftime("%Y-%m-%d") if pe_dates else ""
    )
    result["pb_start"] = (
        min(pb_dates).strftime("%Y-%m-%d") if pb_dates else ""
    )
    result["pb_end"] = (
        max(pb_dates).strftime("%Y-%m-%d") if pb_dates else ""
    )

    # 检查 PE/PB 的 close 是否一致
    pe_close = (
        pe.dropna(subset=["date"])
        .drop_duplicates("date", keep="last")
        .set_index("date")["close"]
    )

    pb_close = (
        pb.dropna(subset=["date"])
        .drop_duplicates("date", keep="last")
        .set_index("date")["close"]
    )

    close_compare = pd.concat(
        [
            pe_close.rename("pe_close"),
            pb_close.rename("pb_close"),
        ],
        axis=1,
        join="inner",
    ).dropna()

    if close_compare.empty:
        close_mismatch = 0
        close_match_rate = np.nan
        close_max_diff = np.nan
    else:
        close_diff = (
            close_compare["pe_close"] - close_compare["pb_close"]
        ).abs()

        close_match = np.isclose(
            close_compare["pe_close"],
            close_compare["pb_close"],
            rtol=1e-7,
            atol=1e-6,
        )

        close_mismatch = int((~close_match).sum())
        close_match_rate = float(close_match.mean() * 100)
        close_max_diff = float(close_diff.max())

    result["close_compared"] = len(close_compare)
    result["close_mismatch"] = close_mismatch
    result["close_match_rate_pct"] = format_number(close_match_rate, 2)
    result["close_max_diff"] = format_number(close_max_diff, 8)

    # PE/PB 最新日期是否一致
    pe_latest = max(pe_dates) if pe_dates else None
    pb_latest = max(pb_dates) if pb_dates else None

    result["pe_latest_date"] = (
        pe_latest.strftime("%Y-%m-%d") if pe_latest else ""
    )
    result["pb_latest_date"] = (
        pb_latest.strftime("%Y-%m-%d") if pb_latest else ""
    )
    result["latest_date_match"] = pe_latest == pb_latest

    # 实际 PE/PB 日期交集上的估值样本
    pe_values = (
        pe.dropna(subset=["date"])
        .drop_duplicates("date", keep="last")
        .set_index("date")["value"]
    )

    pb_values = (
        pb.dropna(subset=["date"])
        .drop_duplicates("date", keep="last")
        .set_index("date")["value"]
    )

    aligned = pd.concat(
        [
            pe_values.rename("PE"),
            pb_values.rename("PB"),
        ],
        axis=1,
        join="inner",
    ).dropna()

    result["aligned_valuation_samples"] = len(aligned)

    problems = []

    if pe_dates != pb_dates:
        problems.append("PE/PB日期集合不一致")

    if pe_latest != pb_latest:
        problems.append("最新日期不一致")

    if close_mismatch:
        problems.append("PE/PB收盘价不一致")

    if close_compare.empty:
        problems.append("没有可比较的close数据")

    result["status"] = "正常" if not problems else "；".join(problems)

    return result


# ============================================================
# 主程序
# ============================================================

def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not CACHE_DIR.exists():
        print(f"缓存目录不存在：{CACHE_DIR}")
        sys.exit(1)

    single_results = []
    pair_results = []

    print("=" * 70)
    print("指数估值缓存质量检查")
    print("=" * 70)
    print(f"缓存目录：{CACHE_DIR}")
    print()

    for code, name in INDEX_POOL.items():
        print(f"检查：{name}（{code}）")

        raw = {}

        for metric in METRICS:
            raw[metric] = load_cache(code, metric)

            result = inspect_one_cache(
                code=code,
                name=name,
                metric=metric,
                raw_df=raw[metric],
            )

            if result is not None:
                single_results.append(result)

        pair_results.append(
            inspect_pair(
                code=code,
                name=name,
                pe_raw=raw["PE"],
                pb_raw=raw["PB"],
            )
        )

    single_df = pd.DataFrame(single_results)
    pair_df = pd.DataFrame(pair_results)

    single_path = REPORT_DIR / "cache_quality_detail.csv"
    pair_path = REPORT_DIR / "cache_quality_pair_check.csv"

    single_df.to_csv(
        single_path,
        index=False,
        encoding="utf-8-sig",
    )

    pair_df.to_csv(
        pair_path,
        index=False,
        encoding="utf-8-sig",
    )

    # 控制台输出重点结果
    print("\n" + "=" * 70)
    print("一、单份缓存检查")
    print("=" * 70)

    if not single_df.empty:
        columns = [
            "name",
            "metric",
            "records",
            "start_date",
            "end_date",
            "duplicate_dates",
            "null_values",
            "non_positive_values",
            "latest_value",
            "p25",
            "p50",
            "p75",
            "status",
        ]

        print(single_df[columns].to_string(index=False))

    print("\n" + "=" * 70)
    print("二、PE / PB 配对检查")
    print("=" * 70)

    if not pair_df.empty:
        columns = [
            "name",
            "pe_records",
            "pb_records",
            "common_dates",
            "pe_only_dates",
            "pb_only_dates",
            "latest_date_match",
            "close_compared",
            "close_mismatch",
            "close_match_rate_pct",
            "aligned_valuation_samples",
            "status",
        ]

        available_columns = [
            col for col in columns if col in pair_df.columns
        ]

        print(pair_df[available_columns].to_string(index=False))

    print("\n" + "=" * 70)
    print("检查完成")
    print(f"单份缓存报告：{single_path}")
    print(f"PE/PB配对报告：{pair_path}")
    print("=" * 70)


if __name__ == "__main__":
    main()
