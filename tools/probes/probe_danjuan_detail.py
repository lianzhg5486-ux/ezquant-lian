
import requests
import json
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "debug"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

url = "https://danjuanfunds.com/djapi/index_eva/detail/SZ399975"

headers = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://danjuanfunds.com/",
    "Accept": "application/json, text/plain, */*",
}

def inspect(label, params=None):
    print(f"\n{'=' * 60}")
    print(label)

    try:
        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=20
        )

        print("HTTP状态:", response.status_code)
        print("请求地址:", response.url)

        data = response.json()

        print("顶层字段:", list(data.keys()))

        # 完整保存原始响应
        filename = OUTPUT_DIR / (
            "danjuan_detail.json"
            if not params
            else f"danjuan_detail_{list(params.keys())[0]}.json"
        )

        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        print("已保存:", filename)

        def walk(obj, path="root", depth=0):
            if depth > 4:
                return

            if isinstance(obj, dict):
                print(f"{path} 字段:", list(obj.keys()))

                for key, value in obj.items():
                    if isinstance(value, (dict, list)):
                        walk(value, f"{path}.{key}", depth + 1)
                    else:
                        print(f"{path}.{key} =", value)

            elif isinstance(obj, list):
                print(f"{path} 数量:", len(obj))

                if obj:
                    walk(obj[0], f"{path}[0]", depth + 1)

        walk(data)

    except Exception as e:
        print("请求失败:", repr(e))


# 1. 原始详情接口
inspect("原始详情接口")

# 2. 测试日期参数
inspect("date参数测试", {"date": "2020-01-01"})

# 3. 测试day参数
inspect("day参数测试", {"day": "2020-01-01"})
