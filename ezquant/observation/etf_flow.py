
"""
ETF 资金观测模块
使用 AKShare 获取 ETF 份额和单位净值，估算每日净申购金额。

计算公式：
净申购金额（亿元）=
(当日份额 - 前一交易日份额) × 当日单位净值 / 1e8

注意：
1. 这是净申购金额估算，不是二级市场主力资金流入。
2. 不使用 ETF 收盘价代替单位净值。
3. 不对缺失数据进行前向填充。
4. 疑似份额折算的数据暂时跳过，避免误算。
"""

from datetime import timedelta
import time

import pandas as pd


INDEX_CONFIG = {
    "000300": {
        "name": "沪深300指数",
        "keyword": "沪深300",
    }
}


def _get_akshare():
    try:
        import akshare as ak
        return ak
    except ImportError as exc:
        raise ImportError("请先安装 AKShare：pip install -U akshare") from exc


def _normalize_code(value):
    if pd.isna(value):
        return None
    code = str(value).strip()
    if code.endswith(".0"):
        code = code[:-2]
    digits = "".join(x for x in code if x.isdigit())
    return digits.zfill(6) if digits else None


def _get_column(df, candidates):
    for col in candidates:
        if col in df.columns:
            return col
    return None


def get_index_etf_members(index_code="000300"):
    """
    获取跟踪沪深300指数的 ETF 名单。

    通过同花顺 ETF 基金列表获取候选项，
    再读取基金基本信息中的业绩比较基准进行核验。
    """
    if index_code not in INDEX_CONFIG:
        raise ValueError(f"暂不支持指数：{index_code}")

    ak = _get_akshare()
    keyword = INDEX_CONFIG[index_code]["keyword"]

    universe = ak.fund_etf_category_ths(symbol="ETF")

    if universe is None or universe.empty:
        raise RuntimeError("ETF 基金列表为空")

    code_col = _get_column(universe, ["基金代码"])
    name_col = _get_column(universe, ["基金名称", "基金简称"])

    if not code_col or not name_col:
        raise RuntimeError(f"ETF 列表字段异常：{list(universe.columns)}")

    # 先筛选名称中包含 300 的候选基金
    candidates = universe[
        universe[name_col].astype(str).str.contains("300", na=False)
    ][[code_col, name_col]].drop_duplicates()

    members = []
    failures = []

    for _, row in candidates.iterrows():
        code = _normalize_code(row[code_col])
        name = str(row[name_col])

        if not code:
            continue

        try:
            info = ak.fund_info_ths(symbol=code)

            if info is None or info.empty:
                continue

            if not {"字段", "值"}.issubset(info.columns):
                continue

            fields = dict(
                zip(info["字段"].astype(str), info["值"].astype(str))
            )

            benchmark = fields.get("业绩比较基准", "")

            # 排除沪港深、红利等名称相似但跟踪指数不同的产品
            if keyword in benchmark and not any(
                word in benchmark
                for word in ["沪港深", "红利", "增强", "全收益"]
            ):
                members.append({
                    "基金代码": code,
                    "基金名称": fields.get("基金简称", name),
                    "业绩比较基准": benchmark,
                })

        except Exception as exc:
            failures.append((code, str(exc)))

        time.sleep(0.15)

    result = pd.DataFrame(members)

    if result.empty:
        raise RuntimeError(
            f"没有成功识别 {keyword} ETF，请检查基金列表和基本信息接口。"
            f"候选数量：{len(candidates)}，失败数量：{len(failures)}"
        )

    result = result.drop_duplicates("基金代码").sort_values("基金代码")
    result.attrs["failures"] = failures

    return result.reset_index(drop=True)


def _get_trading_dates(index_code, days, end_date=None):
    """使用项目现有指数行情获取交易日。"""
    from ..data import get_index

    end = pd.Timestamp(end_date) if end_date else pd.Timestamp.today()
    start = end - timedelta(days=max(70, days * 3))

    index_df = get_index(index_code, start=start, end=end)

    if index_df.empty:
        raise RuntimeError("无法获取指数交易日")

    dates = (
        pd.DatetimeIndex(index_df.index)
        .normalize()
        .drop_duplicates()
        .sort_values()
    )

    if len(dates) < days + 1:
        raise RuntimeError("交易日数量不足，无法计算首日份额变化")

    return [x.strftime("%Y%m%d") for x in dates[-(days + 1):]]


def _get_share_history(ak, dates):
    """获取沪深交易所 ETF 份额，统一为份。"""

    # 深交所历史份额
    sz = ak.fund_scale_daily_szse(
        start_date=dates[0],
        end_date=dates[-1],
        symbol="ETF",
    )

    if sz is None or sz.empty:
        sz = pd.DataFrame(
            columns=["日期", "基金代码", "基金简称", "基金份额", "交易所"]
        )
    else:
        sz = sz.copy()
        sz["日期"] = pd.to_datetime(
            sz["日期"], errors="coerce"
        ).dt.strftime("%Y%m%d")
        sz["基金代码"] = sz["基金代码"].map(_normalize_code)
        sz["基金份额"] = pd.to_numeric(
            sz["基金份额"], errors="coerce"
        )
        sz["交易所"] = "SZSE"

    # 上交所份额：逐日获取
    sh_rows = []

    for date in dates:
        sh = ak.fund_etf_scale_sse(date=date)

        if sh is not None and not sh.empty:
            sh = sh.copy()
            sh["日期"] = date
            sh["基金代码"] = sh["基金代码"].map(_normalize_code)
            sh["基金份额"] = pd.to_numeric(
                sh["基金份额"], errors="coerce"
            )
            sh["交易所"] = "SSE"

            sh_rows.append(
                sh[["日期", "基金代码", "基金简称", "基金份额", "交易所"]]
            )

        time.sleep(0.15)

    sh = (
        pd.concat(sh_rows, ignore_index=True)
        if sh_rows
        else pd.DataFrame(
            columns=["日期", "基金代码", "基金简称", "基金份额", "交易所"]
        )
    )

    sz = sz[["日期", "基金代码", "基金简称", "基金份额", "交易所"]]

    result = pd.concat([sh, sz], ignore_index=True)
    result = result[result["日期"].isin(dates)]

    if result.duplicated(["日期", "基金代码"]).any():
        raise RuntimeError("沪深交易所 ETF 份额数据出现重复记录")

    return result.dropna(
        subset=["日期", "基金代码", "基金份额"]
    )



def _get_nav_history(ak, dates):
    """直接请求同花顺接口，按历史日期获取 ETF 原始单位净值。"""
    import requests
    import json

    rows = []

    url_template = (
        "https://fund.10jqka.com.cn/data/Net/info/"
        "ETF_rate_desc_{}_0_1_9999_0_0_0_jsonp_g.html"
    )

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://fund.10jqka.com.cn/",
    }

    session = requests.Session()

    for date in dates:
        # 统一转换成 YYYYMMDD
        if hasattr(date, "strftime"):
            date_key = date.strftime("%Y%m%d")
        else:
            date_key = str(date).replace("-", "")[:8]

        if len(date_key) != 8 or not date_key.isdigit():
            raise ValueError(f"无效的净值查询日期：{date}")

        # 同花顺接口要求 YYYY-MM-DD
        query_date = (
            f"{date_key[:4]}-{date_key[4:6]}-{date_key[6:8]}"
        )

        url = url_template.format(query_date)

        try:
            response = session.get(
                url,
                headers=headers,
                timeout=20,
            )
            response.raise_for_status()

            text = response.text.strip()

            # 提取 JSONP 中的 JSON 内容
            left = text.find("(")
            right = text.rfind(")")

            if left == -1 or right <= left:
                raise RuntimeError(
                    f"未识别到 JSONP 格式，响应开头：{text[:100]}"
                )

            data_json = json.loads(text[left + 1:right])

            fund_data = (
                data_json.get("data", {})
                .get("data", {})
            )

            if not isinstance(fund_data, dict):
                raise RuntimeError(
                    f"{date_key} 返回的 ETF 数据结构异常"
                )

            daily_rows = []

            for fund in fund_data.values():
                code = _normalize_code(fund.get("code"))

                nav_date = pd.to_datetime(
                    fund.get("newdate"),
                    errors="coerce",
                )

                nav_value = pd.to_numeric(
                    fund.get("newnet"),
                    errors="coerce",
                )

                if pd.isna(nav_date) or pd.isna(nav_value):
                    continue

                # 严格要求净值日期等于查询日期
                actual_date = nav_date.strftime("%Y%m%d")

                if actual_date != date_key:
                    continue

                daily_rows.append({
                    "日期": date_key,
                    "基金代码": code,
                    "单位净值": nav_value,
                })

            rows.extend(daily_rows)

            print(
                f"净值获取：{date_key}，"
                f"有效ETF数量：{len(daily_rows)}"
            )

        except Exception as e:
            raise RuntimeError(
                f"获取 {date_key} ETF单位净值失败：{e}"
            ) from e

        time.sleep(0.15)

    session.close()

    if not rows:
        return pd.DataFrame(
            columns=["日期", "基金代码", "单位净值"]
        )

    result = pd.DataFrame(rows)

    return result.dropna(
        subset=["日期", "基金代码", "单位净值"]
    )



def calculate_etf_net_subscription(shares, nav, members, trading_dates):
    """计算 ETF 每日净申购金额。"""

    member_info = members[
        ["基金代码", "基金名称"]
    ].drop_duplicates()

    data = shares.merge(
        nav,
        on=["日期", "基金代码"],
        how="left",
    )

    data = data.merge(
        member_info,
        on="基金代码",
        how="inner",
    )

    data = data.sort_values(
        ["基金代码", "日期"]
    ).reset_index(drop=True)

    grouped = data.groupby("基金代码")

    data["前一交易日"] = grouped["日期"].shift(1)
    data["前一日份额"] = grouped["基金份额"].shift(1)
    data["前一日净值"] = grouped["单位净值"].shift(1)

    previous_dates = {
        trading_dates[i]: trading_dates[i - 1]
        for i in range(1, len(trading_dates))
    }

    data["日期连续"] = data.apply(
        lambda row: (
            row["前一交易日"] == previous_dates.get(row["日期"])
        ),
        axis=1,
    )

    data["份额变化"] = (
        data["基金份额"] - data["前一日份额"]
    )

    data["份额比率"] = (
        data["基金份额"] / data["前一日份额"]
    )

    data["净值比率"] = (
        data["单位净值"] / data["前一日净值"]
    )

    ratio_product = data["份额比率"] * data["净值比率"]

    data["疑似折算"] = (
        data["日期连续"]
        & (
            (data["份额比率"] > 1.2)
            | (data["份额比率"] < 0.8)
        )
        & ratio_product.between(0.97, 1.03)
    )

    valid = (
        data["日期连续"]
        & data["单位净值"].notna()
        & data["前一日份额"].notna()
        & data["前一日净值"].notna()
        & (~data["疑似折算"])
    )

    data["净申购金额_亿元"] = pd.NA

    data.loc[valid, "净申购金额_亿元"] = (
        data.loc[valid, "份额变化"]
        * data.loc[valid, "单位净值"]
        / 1e8
    )

    data["数据状态"] = "正常"
    data.loc[
        ~data["日期连续"], "数据状态"
    ] = "缺少连续前一交易日份额"

    data.loc[
        data["单位净值"].isna(), "数据状态"
    ] = "缺少当日单位净值"

    data.loc[
        data["疑似折算"], "数据状态"
    ] = "疑似份额折算/拆分，已跳过"

    summary = (
        data[data["净申购金额_亿元"].notna()]
        .groupby("日期", as_index=False)
        .agg(
            净申购金额_亿元=("净申购金额_亿元", "sum"),
            有效ETF数量=("基金代码", "nunique"),
        )
    )

    all_dates = pd.DataFrame({
        "日期": trading_dates[1:]
    })

    summary = all_dates.merge(
        summary,
        on="日期",
        how="left",
    )

    summary["日期"] = pd.to_datetime(
        summary["日期"], format="%Y%m%d"
    )

    summary["净申购金额_亿元"] = pd.to_numeric(
        summary["净申购金额_亿元"],
        errors="coerce",
    )

    details = data.copy()

    details["日期"] = pd.to_datetime(
        details["日期"], format="%Y%m%d"
    )

    details = details.rename(columns={
        "基金代码": "ETF代码",
        "基金名称": "ETF名称",
        "基金份额": "当日份额",
        "单位净值": "当日单位净值",
    })

    return summary, details


def get_etf_flow(index_code="000300", days=22, end_date=None):
    """
    获取沪深300 ETF 近 N 个交易日净申购金额估算。

    返回：
        members：ETF 成员名单
        summary：每日净申购金额汇总
        details：ETF 每日明细及异常状态
    """
    if days < 1:
        raise ValueError("days 必须大于 0")

    ak = _get_akshare()

    members = get_index_etf_members(index_code)
    trading_dates = _get_trading_dates(
        index_code, days, end_date=end_date
    )

    shares = _get_share_history(ak, trading_dates)
    nav = _get_nav_history(ak, trading_dates)

    summary, details = calculate_etf_net_subscription(
        shares=shares,
        nav=nav,
        members=members,
        trading_dates=trading_dates,
    )

    visible_dates = set(trading_dates[1:])
    details = details[
        details["日期"].isin(
            pd.to_datetime(
                list(visible_dates),
                format="%Y%m%d",
            )
        )
    ]

    return {
        "index_code": index_code,
        "index_name": INDEX_CONFIG[index_code]["name"],
        "members": members,
        "summary": summary,
        "details": details.reset_index(drop=True),
    }
