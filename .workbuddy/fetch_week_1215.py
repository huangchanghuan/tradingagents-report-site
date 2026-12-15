# -*- coding: utf-8 -*-
"""Fetch weekly K lines for 4 ETFs via ifzq.gtimg.cn, print last 6 weeks."""
import json
import re
import sys
import urllib.request

CODES = ["sz159949", "sh510300", "sh588200", "sh513330"]

def fetch(code):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},week,,,320,qfq"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode("utf-8", "replace")
    data = json.loads(raw)
    d = data["data"][code]
    weeks = d.get("qfqweek") or d.get("week")
    return weeks

for code in CODES:
    try:
        weeks = fetch(code)
        print(f"=== {code} total={len(weeks)} ===")
        for row in weeks[-6:]:
            date, o, c, h, l, vol = row[0], row[1], row[2], row[3], row[4], row[5]
            print(f"{date} O={o} C={c} H={h} L={l} vol={float(vol)/1e8:.4f}亿手")
    except Exception as e:
        print(f"=== {code} FAIL: {e} ===")
