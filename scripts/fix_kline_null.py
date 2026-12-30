# -*- coding: utf-8 -*-
"""临时修复：为 candles=null 的当日 kline JSON 重新拉取日K数据"""
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

SITE = Path(r"C:\Users\Administrator\Desktop\project\tradingreport\site")
KLINE_DIR = SITE / "data" / "kline"

spec = importlib.util.spec_from_file_location("syncmod", r"C:\Users\Administrator\Desktop\project\tradingreport\sync.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

today = datetime.now().strftime("%Y%m%d")
targets = [p for p in KLINE_DIR.glob(f"*_{today}_*.json")]
print(f"targets: {[p.name for p in targets]}")
fixed = 0
for p in targets:
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("candles"):
        print(f"[跳过] {p.name}: 已有 {len(data['candles'])} 根")
        continue
    k = m.fetch_kline(data["ticker"])
    if k:
        data["candles"] = k
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        fixed += 1
        print(f"[修复] {p.name}: {len(k)} 根, 末根={k[-1][0]}")
    else:
        print(f"[仍失败] {p.name}: fetch_kline 返回 None")
print(f"fixed={fixed}/{len(targets)}")
