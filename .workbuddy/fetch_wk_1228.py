# -*- coding: utf-8 -*-
import json, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# 1) realtime snapshot
r = requests.get("https://qt.gtimg.cn/q=sz399006", headers=UA, timeout=20)
r.encoding = 'gbk'
line = r.text.strip()
if line:
    f = line.split('~')
    print("CYB idx:", f[3], "chg%", f[32], "high", f[33], "low", f[34], "date", f[30][:8])

# 2) weekly klines
for code in ["sz159949", "sh510300", "sh588200", "sh513330"]:
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},week,,,320,qfq"
    try:
        r = requests.get(url, headers=UA, timeout=25)
        d = r.json()
        data = d['data'][code]
        wk = data.get('qfqweek') or data.get('week')
        print(f"\n== {code} total {len(wk)} bars, last 4:")
        for b in wk[-4:]:
            # date, open, close, high, low, volume(手)
            print(b[0], "O", b[1], "C", b[2], "H", b[3], "L", b[4], "V", b[5])
    except Exception as e:
        print(f"\n== {code} FAIL: {e}")
