
import akshare as ak
import pandas as pd
import traceback
from datetime import datetime


# ==========================================
# 基本配置
# ==========================================

FUND_CODE = "510300"

print("=" * 70)
print("AKShare 基金数据接口综合测试")
print("=" * 70)
print("测试时间：", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
print("AKShare版本：", ak.__version__)


# ==========================================
# 通用测试函数
# ==========================================

def test_api(name, func):
    print("\n" + "=" * 70)
    print(f"开始测试：{name}")
    print("=" * 70)

    try:
        start_time = datetime.now()

        df = func()

        elapsed = (datetime.now() - start_time).total_seconds()

        if not isinstance(df, pd.DataFrame):
            print("❌ 返回结果不是 DataFrame")
            print("实际类型：", type(df))
            return

        print("\n【1. 请求结果】")
        print("状态：成功")
        print(f"耗时：{elapsed:.2f} 秒")
        print(f"数据行数：{len(df)}")
        print(f"数据列数：{len(df.columns)}")

        print("\n【2. 字段名称】")
        print(df.columns.tolist())

        print("\n【3. 数据类型】")
        print(df.dtypes)

        print("\n【4. 缺失值检查】")
        print(df.isnull().sum())

        print("\n【5. 前10行数据】")
        print(df.head(10).to_string(index=False))

        print("\n【6. 数值字段统计】")
        print(df.describe(include="all").to_string())

        if df.empty:
            print("\n⚠️ 接口正常返回，但数据为空")
        else:
            print("\n✅ 测试通过")

    except Exception as e:
        print("\n❌ 测试失败")
        print("异常类型：", type(e).__name__)
        print("异常信息：", str(e))
        traceback.print_exc()


# ==========================================
# 测试一：基金业绩
# ==========================================

test_api(
    "基金业绩 fund_individual_achievement_xq",
    lambda: ak.fund_individual_achievement_xq(
        symbol=FUND_CODE
    )
)


# ==========================================
# 测试二：基金规模变动
# ==========================================

test_api(
    "基金规模变动 fund_scale_change_em",
    lambda: ak.fund_scale_change_em()
)


# ==========================================
# 测试三：基金持有人结构
# ==========================================

test_api(
    "基金持有人结构 fund_hold_structure_em",
    lambda: ak.fund_hold_structure_em()
)


# ==========================================
# 测试结束
# ==========================================

print("\n" + "=" * 70)
print("全部接口测试结束")
print("=" * 70)
