"""数据采集与本地缓存更新程序
============================
运行：
    python examples/observation/update_caches.py            # 全部
    python examples/observation/update_caches.py flow       # 仅资金流
    python examples/observation/update_caches.py valuation  # 宽基估值
    python examples/observation/update_caches.py industry   # 行业估值
    python examples/observation/update_caches.py macro      # 宏观收益率与融资融券
    python examples/observation/update_caches.py value      # 性价比看板（韭圈儿 + 蛋卷）

本程序是唯一会联网更新 output/ 缓存的入口，与看板彻底分离。
看板只读取缓存，不会调用本程序中的任何函数。
"""

import sys
from pathlib import Path#负责处理文件路径,从模块中导入指定功能

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ezquant.fundflow import DEFAULT_START, update_flow_cache#代码解释：去 ezquant 文件夹，找到 fundflow.py 文件，从里面拿出两个东西
from ezquant.index_valuation_GPT import INDEX_POOL, get_all_index_valuations
from ezquant.industry_valuation import get_industry_valuation_data
from ezquant.macrodata import get_macro_margin_data, get_macro_yield_data
from ezquant.jiucaishuo_live import (
    VALUE_BOARD_ADDITIONAL_INDEXES,
    get_jiucaishuo_index_valuations,
    get_jiucaishuo_performance,
)
from ezquant.valuation import update_valuation_cache


def update_flow():#更新资金流
    print(f"[采集] 资金流：{DEFAULT_START} 至今")
    detail, category = update_flow_cache(start=DEFAULT_START)
    print(f"[采集] 资金流完成：{detail.shape} / {category.shape}")


def update_index_valuation():# 更新宽基指数估值
    print("[采集] 宽基指数估值")
    summary = get_all_index_valuations(
        force_refresh=True,
        allow_stale=True,
        continue_on_error=True,
    )
    print(f"[采集] 宽基指数估值完成：{len(summary)} 个指数")


def update_industry_valuation():# 更新行业估值
    print("[采集] 行业指数估值")
    snapshot = get_industry_valuation_data(force_refresh=True)
    print(
        f"[采集] 行业指数估值完成："
        f"{len(snapshot.get('indices', []))} 个指数"
    )


def update_macro():# 更新宏观数据
    print("[采集] 宏观收益率")
    get_macro_yield_data(force_refresh=True)
    print("[采集] 融资融券")
    get_macro_margin_data(force_refresh=True)
    print("[采集] 宏观数据完成")


def update_value_board(): # 更新性价比数据
    print("[采集] 性价比看板：韭圈儿估值与回撤")
    index_pool = {**INDEX_POOL, **VALUE_BOARD_ADDITIONAL_INDEXES}
    codes = tuple(index_pool.values())
    get_jiucaishuo_index_valuations(codes)
    for code in codes:
        try:
            get_jiucaishuo_performance(code, period="y10")
        except Exception as exc:
            print(f"[采集] {code} 回撤获取失败：{exc}")

    print("[采集] 性价比看板：蛋卷估值快照")
    update_valuation_cache()
    print("[采集] 性价比看板完成")


TASKS = { # 将任务名称与函数对应起来，创建了一个 Python 字典
    "flow": update_flow,
    "valuation": update_index_valuation,
    "industry": update_industry_valuation,
    "macro": update_macro,
    "value": update_value_board,
}
DEFAULT_TASKS = tuple(TASKS)


def main(argv=None):# 判断运行哪些任务 # 执行对应任务
    args = list(argv if argv is not None else sys.argv[1:])
    if not args:
        args = list(DEFAULT_TASKS)

    unknown = [name for name in args if name not in TASKS]
    if unknown:
        print(f"未知任务：{', '.join(unknown)}")
        print(f"可用任务：{', '.join(TASKS)}")
        return 2

    for name in args:
        TASKS[name]()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
