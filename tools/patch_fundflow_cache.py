from pathlib import Path

target = Path("ezquant/fundflow.py")
if not target.exists():
    raise SystemExit("请在项目根目录运行：未找到 ezquant/fundflow.py")

source = target.read_text(encoding="utf-8")
old = (
    "        cached = _read_cache(cache_path)\n"
    "        if cached is not None and not cached.empty:\n"
    "            frames.append(cached)\n"
    "            continue\n"
)
new = (
    "        # 已结束月份使用缓存；当前自然月强制刷新，避免月中缓存过期。\n"
    "        is_current_month = period == pd.Timestamp.today().to_period(\"M\")\n"
    "        cached = _read_cache(cache_path)\n"
    "        if not is_current_month and cached is not None and not cached.empty:\n"
    "            frames.append(cached)\n"
    "            continue\n"
)

if 'is_current_month = period == pd.Timestamp.today().to_period("M")' in source:
    print("当月缓存逻辑已经修复。")
elif old in source:
    target.write_text(source.replace(old, new, 1), encoding="utf-8")
    print("已修复：当前月份每次更新重新请求，历史月份继续使用缓存。")
else:
    raise SystemExit("未找到预期代码片段，为避免误改已停止。")

req = Path("requirements.txt")
if req.exists():
    lines = req.read_text(encoding="utf-8").splitlines()
    for package in ("streamlit>=1.30.0", "plotly>=5.18.0"):
        name = package.split(">=")[0]
        if not any(line.strip().lower().startswith(name) for line in lines):
            lines.append(package)
    req.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print("已检查并更新 requirements.txt。")
