#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全市场融资融券余额历史 → site/data/margin_market.json
数据源：东财 datacenter RPTA_RZRQ_LSHJ（沪深合计，融资余额/融券余额/融资净流入，单位→亿元）。
每次全量重拉（9 页 × 500 行，约 15 秒），东财 datacenter 走串行节流（本机不受 push2 风控影响）。
产出：{"updated": "YYYY-MM-DD", "generatedAt": "...", "series": [[date, rzye亿, rqye亿, rzjme亿], ...]}
用法：python3 sync_margin.py   （挂在 sync.py 脚本链，国家队复盘页生成前）
"""
import json
import random
import time
from datetime import date, datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "margin_market.json"
URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORT = "RPTA_RZRQ_LSHJ"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
S = requests.Session()
S.headers.update({"User-Agent": UA})


def fetch_all():
    rows, page, pages = [], 1, 99
    while page <= pages:
        for attempt in range(3):
            try:
                r = S.get(URL, params={
                    "reportName": REPORT, "columns": "ALL", "pageNumber": str(page),
                    "pageSize": "500", "sortColumns": "DIM_DATE", "sortTypes": "-1",
                    "source": "WEB", "client": "WEB"}, timeout=20)
                d = r.json()
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        if d.get("code") != 0 or not d.get("result"):
            raise RuntimeError(f"东财两融接口异常: {d.get('message')}")
        res = d["result"]
        pages = res.get("pages", 1)
        rows.extend(res["data"])
        if page >= pages:
            break
        page += 1
        time.sleep(1.2 + random.uniform(0.1, 0.3))
    rows.sort(key=lambda x: x["DIM_DATE"])
    series = [[str(x["DIM_DATE"])[:10],
               round((x.get("RZYE") or 0) / 1e8, 1),
               round((x.get("RQYE") or 0) / 1e8, 1),
               round((x.get("RZJME") or 0) / 1e8, 1)] for x in rows]
    return series


def main() -> int:
    series = fetch_all()
    OUT.write_text(json.dumps({
        "updated": series[-1][0],
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "series": series,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[两融余额] 全市场融资余额入库: {series[0][0]} ~ {series[-1][0]} 共 {len(series)} 日 | "
          f"最新 {series[-1][1]:,.0f} 亿 | 融券 {series[-1][2]:,.0f} 亿")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
