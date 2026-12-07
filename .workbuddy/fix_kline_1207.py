# -*- coding: utf-8 -*-
"""修复 2026-12-07 当日 kline aux JSON 的 candles=null：重新拉取腾讯日K写回。"""
import json
import sys
from pathlib import Path

SITE = Path(r"C:\Users\Administrator\Desktop\project\tradingreport\site")
KLINE_DIR = SITE / "data" / "kline"
sys.path.insert(0, r"C:\Users\Administrator\Desktop\project\tradingreport")
from sync import fetch_kline  # noqa: E402

targets = sorted(KLINE_DIR.glob("*_20261207_*.json"))
fixed = 0
for f in targets:
    aux = json.loads(f.read_text(encoding="utf-8"))
    if aux.get("candles"):
        print(f"skip (ok) {f.name}")
        continue
    candles = fetch_kline(aux["ticker"])
    if candles:
        aux["candles"] = candles
        f.write_text(json.dumps(aux, ensure_ascii=False), encoding="utf-8")
        fixed += 1
        print(f"fixed {f.name}: {len(candles)} candles")
    else:
        print(f"STILL FAILED {f.name}")
print(f"done: {fixed}/{len(targets)} fixed")
