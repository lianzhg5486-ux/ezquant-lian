import sys
sys.path.insert(0, ".")

import pandas as pd

from ezquant.fundflow import ALL_FLOW_ETF_POOL, DEFAULT_CACHE_DIR

root = DEFAULT_CACHE_DIR / "nav"
rows = []
for name, code in ALL_FLOW_ETF_POOL.items():
    p = root / f"{code}.pkl"
    if not p.exists():
        rows.append({"code": code, "name": name, "rows": "MISSING"})
        continue
    s = pd.read_pickle(p)
    rows.append(
        {
            "code": code,
            "name": name,
            "rows": len(s),
            "first": s.index.min(),
            "last": s.index.max(),
        }
    )

df = pd.DataFrame(rows)
out = DEFAULT_CACHE_DIR.parent / "_nav_audit.txt"
with open(out, "w", encoding="utf-8") as fh:
    fh.write(df.to_string(index=False))
    fh.write("\n\n")
    fh.write("nav files: %d\n" % len(list(root.glob("*.pkl"))))
print(out)
