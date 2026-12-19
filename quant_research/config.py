"""研究模块统一配置。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "output" / "index_data_tech_analysis" / "sz399006.csv"
OUTPUT_DIR = ROOT / "output" / "quant_research"

SYMBOL = "sz399006"
INDEX_NAME = "创业板指数"
REQUIRED_COLUMNS = ("date", "open", "high", "low", "close", "volume", "amount")
PRICE_COLUMNS = ("open", "high", "low", "close", "volume", "amount", "turnover")

FEATURE_COLUMNS = ("X1", "X2", "X3", "X4", "X5", "X6", "X7", "X8")
TARGET_COLUMNS = ("Y1", "Y2", "Y3")
HORIZONS = {"Y1": 5, "Y2": 10, "Y3": 20}
EXEC_RETURNS = ("ExecRet5", "ExecRet10", "ExecRet20")
DIAGNOSTIC_COLUMNS = (
    "mom25_slope", "mom25_r2", "mom60_slope", "mom60_r2",
    *EXEC_RETURNS,
)
TRADING_DAYS = 252
RANDOM_STATE = 42
