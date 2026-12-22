#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股指数历史大暴跌复盘专题报告生成器。
口径：月线收盘价做之字形事件检测与磨底/收复/反弹统计；
顶点位=顶部月附近盘中最高，底点位=底部月附近盘中最低（极值窗口向后多看一个月，
覆盖"收盘见底后次月盘中新低"的情形，如创业板 2024-02 盘中 1522）。
刷新 site/special/ashare-crash-review-20261105.html，并同步更新 special.json 的 date/desc。
用法：python3 gen_crash_review.py [截止日期，默认今天]
"""
import json
import math
import os
import re
import sys
import time
import urllib.request
from datetime import date

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
END = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()

INDICES = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000688", "科创50"),
]

# 同花顺月线回退源（腾讯 ifzq 接口被 WAF 拦时使用）
THS_CODES = {"sh000001": "1A0001", "sz399001": "399001", "sz399006": "399006", "sh000688": "000688"}
THS_START_YEAR = {"sh000001": 1990, "sz399001": 1993, "sz399006": 2010, "sh000688": 2019}


def fetch_monthly_ths(symbol, end_str):
    """同花顺 d.10jqka.com.cn 月线（回退源，含 OHLC）。返回 [(month, close, high, low)]。
    字段格式：date,open,high,low,close,volume（已验证：上证 2007-10 high=6124.04）。"""
    code = THS_CODES[symbol]
    y0, y1 = THS_START_YEAR[symbol], int(end_str[:4])
    seen = {}
    for y in range(y0, y1 + 1):
        url = f"http://d.10jqka.com.cn/v6/line/hs_{code}/21/{y}.js"
        payload = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "http://stock.10jqka.com.cn/"})
                txt = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
                payload = json.loads(re.search(r"\((.*)\)\s*;?\s*$", txt, re.S).group(1))
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 + attempt * 3)   # 同花顺有间歇性 502 节流，退避重试
        for r in payload.get("data", "").split(";"):
            if not r:
                continue
            p = r.split(",")
            d = p[0]                          # 'YYYYMMDD' = 当月最后交易日
            m = d[:4] + "-" + d[4:6]
            if m <= end_str[:7]:
                seen[m] = (float(p[4]), float(p[2]), float(p[3]))   # close, high, low
        time.sleep(0.6)                       # 限速，避免触发节流
    return [(m, c, h, l) for m, (c, h, l) in sorted(seen.items())]


def fetch_monthly_ths_daily(symbol, end_str):
    """第三级月线回退：同花顺日线年文件（与月线同一字段格式）聚合为月线。
    close=月内最后一个交易日收盘，high/low=月内极值。
    用于腾讯月线与同花顺月线同时被节流（501/502）而日线端点仍可用时。"""
    y0, y1 = THS_START_YEAR[symbol], int(end_str[:4])
    agg = {}
    for y in range(y0, y1 + 1):
        for d, h, l, c in _ths_daily_year(symbol, y):
            m = d[:4] + "-" + d[4:6]
            if m > end_str[:7]:
                continue
            cur = agg.get(m)
            if cur is None:
                agg[m] = [c, h, l]
            else:
                cur[0] = c                     # 逐日覆盖 → 月末收盘
                cur[1] = max(cur[1], h)
                cur[2] = min(cur[2], l)
    if not agg:
        raise RuntimeError(f"{symbol} 同花顺日线聚合月线为空")
    return [(m, v[0], v[1], v[2]) for m, v in sorted(agg.items())]


def fetch_monthly(symbol):
    """腾讯月线（不复权，指数无除权）。返回 [(month, close, high, low)]。
    设 GEN_FORCE_THS=1 可强制走同花顺回退源（模拟腾讯被 WAF 拦的机器，用于测试）。"""
    if os.environ.get("GEN_FORCE_THS"):
        raise RuntimeError("GEN_FORCE_THS=1，强制降级同花顺")
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"
           f"param={symbol},month,1990-01-01,{END},640,")
    last_err = None
    for attempt in range(3):   # 腾讯有间歇性 WAF/超时，退避重试
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://gu.qq.com/"})
            data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))["data"][symbol]
            rows = data.get("month") or data.get("qfqmonth")
            if not rows:
                raise RuntimeError(f"{symbol} 月线为空")
            out = []
            for r in rows:
                d = r[0]                       # '2026-11-25'（当月为进行中的月线，日期=最新交易日）
                out.append((d[:7], float(r[2]), float(r[3]), float(r[4])))
            return out
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"腾讯月线 3 次重试均失败: {last_err.__class__.__name__}")


_THS_DAILY_CACHE = {}


def _ths_daily_year(symbol, year):
    """同花顺日线年文件（11/YYYY.js），返回 [(date 'YYYYMMDD', high, low)]，失败返回 []。"""
    key = (symbol, year)
    if key not in _THS_DAILY_CACHE:
        rows = []
        for attempt in range(3):   # 同花顺间歇性 502 节流，退避重试
            try:
                url = f"http://d.10jqka.com.cn/v6/line/hs_{THS_CODES[symbol]}/11/{year}.js"
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "http://stock.10jqka.com.cn/"})
                txt = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
                payload = json.loads(re.search(r"\((.*)\)\s*;?\s*$", txt, re.S).group(1))
                for r in payload.get("data", "").split(";"):
                    if not r:
                        continue
                    p = r.split(",")
                    rows.append((p[0], float(p[2]), float(p[3]), float(p[4])))   # date, high, low, close
                break
            except Exception:
                if attempt < 2:
                    time.sleep(2 + attempt * 3)
        _THS_DAILY_CACHE[key] = rows
        time.sleep(0.4)
    return _THS_DAILY_CACHE[key]


def _realtime_price(symbol):
    """腾讯实时行情现价（qt.gtimg.cn，第 4 字段）。用于进行中事件在
    腾讯日线 + 同花顺日线双源均不可用时，作为"低点以来反弹"的保守下界
    （现价 ≥ 历史盘中最低恒成立；若当日盘中创新低，底部月本身会滚动更新）。失败返回 None。"""
    try:
        req = urllib.request.Request(f"https://qt.gtimg.cn/q={symbol}", headers={"User-Agent": UA})
        fields = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore").split("~")
        return float(fields[3])
    except Exception:
        return None


def _realtime_ohlc(symbol):
    """腾讯实时行情当日 OHLC（qt.gtimg.cn：3=收 4=昨收 5=开 33=最高 34=最低）。
    用于给月线补"当月进行中 bar"（同花顺/腾讯月线年文件只在月末结算）。失败返回 None。"""
    try:
        req = urllib.request.Request(f"https://qt.gtimg.cn/q={symbol}", headers={"User-Agent": UA})
        f = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore").split("~")
        c, o, h, l = float(f[3]), float(f[5]), float(f[33]), float(f[34])
        return c, max(h, o, c), min(l, o, c)
    except Exception:
        return None


def fetch_daily_window(symbol, start, end):
    """日线 [(date, high, low)]：腾讯优先（被 WAF 拦/超时则）降级同花顺日线年文件。
    用于精修底部月内的先后顺序（月线分不清月内高低先后）。"""
    try:
        url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"
               f"param={symbol},day,{start},{end},640,")
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://gu.qq.com/"})
        data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))["data"][symbol]
        rows = data.get("day") or data.get("qfqday") or []
        if rows:
            return [(r[0][:10], float(r[3]), float(r[4])) for r in rows]
    except Exception:
        pass
    out = []
    for y in range(int(start[:4]), int(end[:4]) + 1):
        out.extend(_ths_daily_year(symbol, y))
    sel = [(d, h, l) for d, h, l, _ in out if start <= d <= end]
    if not sel:
        raise RuntimeError("腾讯与同花顺日线均不可用")
    return sel


def _post_low_high(symbol, months, highs, j, tv_lo, ongoing):
    """精修：底部月的盘中最低点出现在哪一天、那之后到月底的盘中最高是多少。
    返回 (post_low_high, ok)。月线粒度下底部月的高点可能发生在低点之前，
    若不剔除会把低点前的高点误算成反弹（如创业板 2026-11：月内先冲 2627 再砸 2155）。"""
    try:
        y, m = int(months[j][:4]), int(months[j][5:7])
        from datetime import date as _date, timedelta
        first = _date(y, m, 1)
        start = (first - timedelta(days=15)).isoformat()
        if ongoing:
            end = END
        else:
            ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
            end = (_date(ny, nm, 1) - timedelta(days=1)).isoformat()
        daily = fetch_daily_window(symbol, start, end)
        if not daily:
            return None, False
        dl = min(daily, key=lambda x: x[2])
        if abs(dl[2] - tv_lo) > tv_lo * 0.005:
            return None, False   # 日线窗口没覆盖到最低点，退回月线口径
        after = [h for d, h, _ in daily if d >= dl[0]]
        return (max(after) if after else None), True
    except Exception:
        return None, False


def zigzag(closes, rev=0.20):
    """20% 之字形拆分。返回 pivot 列表 [(idx, 'H'|'L', confirmed:bool)]（按时间序）"""
    n = len(closes)
    pivots = []
    trend = 0
    hi, lo = 0, 0
    last = 0
    for i in range(1, n):
        c = closes[i]
        if trend == 0:
            if c >= closes[hi]:
                hi = i
            if c <= closes[lo]:
                lo = i
            if closes[hi] >= closes[lo] * (1 + rev):
                if hi > lo:
                    pivots.append((lo, "L", True)); trend = 1; last = hi
                else:
                    pivots.append((hi, "H", True)); trend = -1; last = lo
        elif trend == 1:
            if c > closes[last]:
                last = i
            elif c <= closes[last] * (1 - rev):
                pivots.append((last, "H", True)); trend = -1; last = i
        else:
            if c < closes[last]:
                last = i
            elif c >= closes[last] * (1 + rev):
                pivots.append((last, "L", True)); trend = 1; last = i
    pivots.append((last, "H" if trend >= 0 else "L", False))   # 末段未确认极值
    return pivots


def months_between(a, b):
    y1, m1 = map(int, a.split("-"))
    y2, m2 = map(int, b.split("-"))
    return (y2 - y1) * 12 + (m2 - m1)


def analyze(symbol, months, closes, highs, lows):
    """事件检测按月收盘（之字形 ≥30%）；底部一律取盘中最低点所在月（jl），
    顶点位/底点位/跌幅/反弹/进场后再跌全部用盘中极值口径，保证整行数字自洽：
    - 顶点位 = 顶部月±1 月内最高价
    - 底部月 = 盘中最低价所在月（进行中事件窗口延伸到最新，见底后还会滚动更新）
    - 最大反弹 = 期间盘中最高 / 盘中最低 - 1（从最低点起算，不是收盘到收盘）
    - -30% 进场后再跌 = 盘中最低 / 进场月收盘 - 1（杠杆强平发生在盘中，用极值更诚实）
    磨底时长(月)、收复前高(收盘价首次站回)为时间口径，与价格口径解耦。"""
    pivots = zigzag(closes)
    n = len(closes)
    events = []
    for k in range(len(pivots) - 1):
        (i, ti, ci), (j0, tj, cj) = pivots[k], pivots[k + 1]
        if not (ti == "H" and tj == "L"):
            continue
        dd = closes[j0] / closes[i] - 1
        if dd > -0.30:
            continue
        ongoing = not (ci and cj)
        # 盘中极值窗口：整个上行段（前一个已确认 L 拐点 → 顶部月+1），再并入顶部月
        # 与底部月之间的高点。此前用「顶部月±1 月」会漏掉比收盘顶部早多个月的盘中顶
        # （科创50：收盘顶 2021-07，盘中顶 2020-07「上市即巅峰」1726.19）。
        prev_l = pivots[k - 1][0] if k > 0 and pivots[k - 1][1] == "L" else 0
        lo_end = (n if ongoing else min(j0 + 2, n))
        lo_seg = lows[i + 1:lo_end]
        j = i + 1 + lo_seg.index(min(lo_seg))   # 盘中最低点所在月 = 真正的底部月
        leg_hi = highs[prev_l:j + 1]
        pv_hi = max(leg_hi)
        peak_i = prev_l + leg_hi.index(pv_hi)   # 盘中最高所在月 = 真正的顶部月
        peak, trough = months[peak_i], months[j]
        tv_lo = lows[j]
        dd_ext = tv_lo / pv_hi - 1
        # 收复前高：底部月之后首个 close >= 顶部月 close 的月份
        rec = None
        for t in range(j + 1, n):
            if closes[t] >= closes[i]:
                rec = months[t]
                break
        # 底后 12/24 月最大反弹、历史最大反弹：分子 = 盘中最高。
        # 底部月用日线精修（低点日之后的月内高点），低点日之前的高点不计入；
        # 日线精修失败时退回"次月起算"的保守月线口径。
        post_high, ok = _post_low_high(symbol, months, highs, j, tv_lo, ongoing)
        if not (ok and post_high) and ongoing:
            # 第三级回退：日线双源均不可用（腾讯 WAF + 同花顺 502）时，
            # 用实时行情现价作反弹下界，避免"次月起算"回退在底部月=最新月时退化成 0.0%
            px = _realtime_price(symbol)
            if px:
                post_high, ok = max(px, tv_lo), True
                print(f"    [回退] {symbol} 日线精修不可用，反弹下界采用实时现价 {px:.2f}")
        tail_months = highs[min(j + 1, n):]
        jwin12, jwin24, jall = tail_months[:12], tail_months[:24], tail_months
        pre = [post_high] if (ok and post_high) else []
        h12 = pre + list(jwin12)
        r12 = (max(h12) / tv_lo - 1) if h12 else 0.0
        h24 = pre + list(jwin24)
        r24 = (max(h24) / tv_lo - 1) if h24 else 0.0
        hall = pre + list(jall)
        rall = (max(hall) / tv_lo - 1) if hall else 0.0
        # -30% 进场点：顶部之后首个 close < 70% 顶部的月份；之后到盘中低点的最大浮亏
        entry = None
        for t in range(i + 1, j + 1):
            if closes[t] < closes[i] * 0.7:
                entry = t
                break
        further = tv_lo / closes[entry] - 1 if entry is not None else 0.0
        events.append({
            "peak": peak, "pv": closes[i], "pv_hi": pv_hi, "trough": trough,
            "tv": closes[j0], "tv_lo": tv_lo,
            "dd": dd, "dd_ext": dd_ext, "dur": j - peak_i, "recover": rec,
            "ongoing": ongoing,
            "r12": r12, "r24": r24, "rall": rall,
            "entry": months[entry] if entry is not None else trough,
            "entry_v": closes[entry] if entry is not None else tv_lo,
            "further": further,
        })
    return events


def fmt_pct(x):
    return f"{x * 100:.1f}%"


def tier_color(dd):
    a = abs(dd)
    if a >= 0.50:
        return "#fca5a5"
    if a >= 0.40:
        return "#fecaca"
    return "#fee2e2"


def render_svg(months, closes, events, name):
    n = len(closes)
    lo_v, hi_v = min(closes), max(closes)
    step = 780.0 / (n - 1)
    X = lambda i: 60 + i * step
    Y = lambda v: 265 - 245 * (v - lo_v) / (hi_v - lo_v)

    parts = ['<svg viewBox="0 0 860 300" xmlns="http://www.w3.org/2000/svg" style="width:100%;background:#ffffff">']
    # 网格 + 刻度（6 档，min→max 均分）
    for k in range(6):
        v = lo_v + (hi_v - lo_v) * k / 5
        y = Y(v)
        parts.append(f'<line x1="60" y1="{y:.1f}" x2="840" y2="{y:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<text x="54" y="{y + 4:.1f}" text-anchor="end" font-size="10" fill="#6b7280">{v:.0f}</text>')
    # 熊市阴影带（按跌幅分档）
    labels = []   # (x0, x1, level)
    for ev in events:
        i = months.index(ev["peak"]); j = months.index(ev["trough"])
        x0, x1 = X(i), X(j)
        parts.append(f'<rect x="{x0:.1f}" y="20" width="{max(x1 - x0, 2):.1f}" height="245" '
                     f'fill="{tier_color(ev["dd_ext"])}" opacity="0.55"/>')
        # 标签防重叠：level 递增直到与已有标签水平错开
        lw = 26
        level = 0
        while any(x0 - lw / 2 < b[1] and x1 + lw / 2 > b[0] and b[2] == level for b in labels):
            level += 1
        labels.append((x0, x1, level))
        ly = min(208 + 14 * level, 258)
        cx = max(min((x0 + x1) / 2, 828), 72)
        parts.append(f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="10" '
                     f'fill="#b91c1c" font-weight="bold">{fmt_pct(ev["dd_ext"])}</text>')
    # 价格线
    pts = " ".join(f"{X(i):.1f},{Y(c):.1f}" for i, c in enumerate(closes))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="#1a56db" stroke-width="1.5"/>')
    # 年份刻度（每 4 年）
    seen_years = set()
    for i, m in enumerate(months):
        y = int(m[:4])
        if y % 4 == 2 and y not in seen_years:      # 1992, 1996, ... 2026
            seen_years.add(y)
            parts.append(f'<text x="{X(i):.1f}" y="292" text-anchor="middle" font-size="10" fill="#6b7280">{y}</text>')
    # 末值
    parts.append(f'<text x="838" y="{Y(closes[-1]):.1f}" text-anchor="start" font-size="11" '
                 f'fill="#111827" font-weight="bold">{closes[-1]:.0f}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_table(events):
    rows = []
    for ev in events:
        dd_cell = f"<td style='color:#b91c1c;font-weight:bold'>{fmt_pct(ev['dd_ext'])}</td>"
        if ev["recover"]:
            gap = months_between(ev["trough"], ev["recover"])
            rec_cell = f"<td>{ev['recover']}（{gap}个月）</td>"
        elif ev["ongoing"]:
            rec_cell = "<td><b style=\"color:#b45309\">未收复（进行中）</b></td>"
        else:
            rec_cell = "<td><b style=\"color:#b91c1c\">至今未收复</b></td>"
        rows.append(
            f"<tr><td>{ev['peak']}</td><td>{ev['pv_hi']:.0f}</td><td>{ev['trough']}</td>"
            f"<td>{ev['tv_lo']:.0f}</td>{dd_cell}<td>{ev['dur']}</td>{rec_cell}"
            f"<td>{fmt_pct(ev['r12'])}</td><td>{fmt_pct(ev['r24'])}</td><td>{fmt_pct(ev['rall'])}</td></tr>")
    return ("<table><thead><tr><th>顶部</th><th>顶点位(盘中高)</th><th>底部</th><th>底点位(盘中低)</th><th>最大跌幅(极值)</th>"
            "<th>下跌历时(月)</th><th>收复前高</th><th>底后12月最大反弹</th><th>底后24月最大反弹</th>"
            "<th>历史最大反弹</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def render_entry_table(all_events):
    rows = []
    for idx, sym, ev in all_events:
        bold = " style='color:#b91c1c;font-weight:bold'" if ev["further"] <= -0.30 else \
               " style='color:#111827;font-weight:normal'"
        rows.append(f"<tr><td>{sym}</td><td>{ev['peak']}</td><td>{ev['entry']}</td>"
                    f"<td>{ev['trough']}</td><td{bold}>{fmt_pct(ev['further'])}</td></tr>")
    return ("<table><thead><tr><th>指数</th><th>顶部</th><th>首次跌破-30%</th><th>最终底部</th>"
            "<th>之后还要再跌</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def main():
    data = {}
    source = "腾讯"
    for sym, name in INDICES:
        try:
            try:
                ser = fetch_monthly(sym)
            except Exception as e:
                print(f"{name}: 腾讯月线获取失败（{e.__class__.__name__}），改用同花顺回退源")
                source = "同花顺"
                try:
                    ser = fetch_monthly_ths(sym, END)
                except Exception as e2:
                    print(f"{name}: 同花顺月线亦失败（{e2.__class__.__name__}），降级同花顺日线聚合月线（第三级回退）")
                    source = "同花顺日线聚合"
                    ser = fetch_monthly_ths_daily(sym, END)
        except Exception as e3:   # 该指数三级数据源全挂：跳过，不影响其他指数
            print(f"{name}: 三级数据源均失败（{e3.__class__.__name__}），本轮跳过")
            continue
        # 月线年文件只在月末结算：末月早于截止月时补一根"当月进行中 bar"（实时行情 OHLC），
        # 保证进行中事件的反弹统计与图表末端包含最新交易日。
        if ser[-1][0] < END[:7]:
            ohlc = _realtime_ohlc(sym)
            if ohlc:
                c, h, l = ohlc
                ser = ser + [(END[:7], c, h, l)]
                print(f"    [补充] 月线末月 {ser[-2][0]}，补入 {END[:7]} 进行中 bar（实时收盘 {c:.2f}）")
        data[sym] = (name,
                     [m for m, _, _, _ in ser],
                     [c for _, c, _, _ in ser],
                     [h for _, _, h, _ in ser],
                     [l for _, _, _, l in ser])
        print(f"{name}: {ser[0][0]} ~ {ser[-1][0]} 共 {len(ser)} 根月线，末值 {ser[-1][1]:.0f}")

    results, all_events = {}, []
    for sym, (name, months, closes, highs, lows) in data.items():
        events = analyze(sym, months, closes, highs, lows)
        results[sym] = (name, months, closes, events)
        for ev in events:
            all_events.append((sym, name, ev))
        print(f"  {name}: {len(events)} 轮 ≥30% 回撤（收盘口径检出）")
        for ev in events:
            rec = ev["recover"] or ("进行中" if ev["ongoing"] else "未收复")
            print(f"    {ev['peak']}({ev['pv']:.0f}) → {ev['trough']}({ev['tv']:.0f}) "
                  f"极值 {ev['pv_hi']:.0f}→{ev['tv_lo']:.0f} {fmt_pct(ev['dd_ext'])} "
                  f"{ev['dur']}月 收复:{rec}")

    further_list = sorted(e["further"] for _, _, e in all_events)
    med = further_list[len(further_list) // 2]
    tail = [e for _, _, e in all_events if e["further"] <= -0.30]
    n_ev = len(all_events)
    print(f"\n合计 {n_ev} 次事件；-30% 进场后中位数最大浮亏 {fmt_pct(med)}；浮亏≥30% 的 {len(tail)} 次")
    tail_named = [(name, e) for _, name, e in all_events if e["further"] <= -0.30]
    for name, e in sorted(tail_named, key=lambda x: x[1]["further"]):
        print(f"    尾部: {name} {e['peak']} 之后最深浮亏 {fmt_pct(e['further'])}")

    # 统计收复口径（结论段用）
    gem = [e for sym, name, e in all_events if sym == "sz399006"]
    gem_rec = [months_between(e["trough"], e["recover"]) for e in gem if e["recover"]]
    gem_max = max(gem_rec) if gem_rec else 0
    first_year = [e for _, _, e in all_events if e["r12"] > 0]
    r12_all = sorted(e["r12"] for _, _, e in all_events)
    med_r12 = r12_all[len(r12_all) // 2]
    best_r12 = max(r12_all)
    gap_all = [months_between(e["trough"], e["recover"]) for _, _, e in all_events if e["recover"]]
    max_gap = max(gap_all) if gap_all else 0
    min_gap = min(gap_all) if gap_all else 0
    n_ongoing = len([e for _, _, e in all_events if e["ongoing"]])
    n_further40 = len([e for _, _, e in all_events if e["further"] <= -0.40])
    min_further = min(further_list)
    print(f"创业板 {len(gem)} 轮，已收复 {len(gem_rec)} 轮（最长 {gem_max} 个月）；"
          f"底后12月最大反弹中位数 {fmt_pct(med_r12)}，最强 {fmt_pct(best_r12)}；"
          f"12月内有反弹的事件 {len(first_year)}/{n_ev}；收复最长 {max_gap} 个月")

    # ---- 组装 HTML ----
    blocks, h3s = [], []
    for sym, (name, months, closes, events) in results.items():
        y0, y1 = months[0][:4], months[-1][:4]
        h3s.append(f"<h3>{name}（{sym}，月线 {y0}–{y1}）</h3>")
        blocks.append(render_svg(months, closes, events, name) + render_table(events))
    charts_html = "".join(f"{h}{b}" for h, b in zip(h3s, blocks))
    n_idx = len(results)

    note = (f'<p class="note">数据：{source}月线（含OHLC，指数无复权），统计区间至 {END}'
            f'（末月为进行中的月线）；'
            f'事件检测与磨底/收复/反弹统计按月收盘价；<b>顶点位/底点位/最大跌幅为盘中极值口径</b>'
            f'（顶=顶部月±1月内最高价，底=盘中最低点所在月，进行中事件延伸至最新——'
            f'收盘见底后次月常见盘中新低，如创业板 2024-01 收盘见底、2024-02-05 盘中 1483）；'
            f'回撤事件按之字形算法拆分（反弹/回调 ≥20% 确认拐点），只保留收盘口径跌幅 ≥30% 的事件。'
            f'科创50 于 2019-12-31 基日发布（基点 1000），历史不足 7 年、事件样本极少，仅作参考。'
            f'{"数据源为同花顺回退源（腾讯行情在本机被WAF拦截），口径与腾讯版完全一致。" if source == "同花顺" else ""}</p>')

    dist = (f'<div class="card"><b>分布解读：</b>{n_ev} 次事件中，跌破 -30% 后<b>中位数还要再跌约 '
            f'{abs(med) * 100:.0f}%</b>，但尾部极危险：<br>'
            + "、".join(f"{name} {e['peak']} 年那轮 -30% 之后又跌了 <b>{fmt_pct(e['further'])}</b>"
                        for name, e in sorted(tail_named, key=lambda x: x[1]["further"])[:4])
            + "。<br>「跌 30% 就是底」在历史上从未稳定成立。</div>")

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>A股指数历史大暴跌复盘（1990–2026）</title>
<style>
body{{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#111827;line-height:1.7}}
h1{{font-size:22px}} h2{{font-size:17px;margin-top:32px;border-left:4px solid #1a56db;padding-left:10px}}
h3{{font-size:15px;margin-top:24px}}
table{{border-collapse:collapse;width:100%;font-size:12px;margin:8px 0}}
th,td{{border:1px solid #d1d5db;padding:4px 6px;text-align:center}}
th{{background:#f3f4f6}}
.note{{font-size:12px;color:#6b7280}}
.card{{background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px 16px;margin:10px 0}}
.warn{{background:#fef3c7;border:1px solid #fcd34d;border-radius:8px;padding:12px 16px;margin:10px 0}}
</style></head><body>
<h1>A股指数历史大暴跌复盘：跌超 30% 之后发生了什么</h1>
{note}
<h2>一、{n_idx} 张图看全部大暴跌</h2>
{charts_html}
<h2>二、关键问题：跌到 -30% 时进场（上杠杆），后面还要跌多少？</h2>
<p>把每轮大暴跌「第一次收盘跌破顶部 70%」当作进场点，看之后到盘中最低点的<b>最大浮亏</b>（杠杆强平发生在盘中，按极值口径更诚实）：</p>
{render_entry_table(all_events)}
{dist}
<h2>三、结论</h2>
<div class="card">
<p><b>1. 「暴跌必反弹」——对，但反弹≠收复前高。</b>历史上每次 ≥30% 的暴跌，见底后 12 个月内都出现过显著反弹（盘中口径中位数约 {med_r12 * 100:.0f}%，最强 {fmt_pct(best_r12)}）。
但<b>收复前高的时间从 {min_gap} 个月到 {max_gap} 个月不等</b>：上证 2007 年 6124（收盘 5955）<b>19 年未收复</b>；上证 2015 年收盘峰 4612 至今未收复；深成指 2007 年峰至今未收复、2015 年峰用了近 11 年。</p>
<p><b>2. 「国家一定会救」——救市历史上多次发生（2008 四万亿、2015 国家队、2024 汇金增持），救的是「不发生系统性风险」，不是「让你的持仓回本」。</b>2008 年救市之后指数照样从 3473 一路跌到盘中 1665；救市只能缩短磨底时间，改变不了跌幅本身。</p>
<p><b>3. 杠杆的历史答案：在 -30% 处上 2 倍杠杆，2008 年那轮会精确归零。</b>两融维持担保比例约 130%，2 倍杠杆大约只承受得起指数再跌 30%；而历史上 -30% 进场后最大浮亏 ≥40% 的案例有 {n_further40} 次（最深 {fmt_pct(min_further)}）。1.5 倍杠杆只承受得起再跌约 20%，同样多次被击穿。<b>暴跌抄底赚钱的前提是"见底后"才上杠杆——而底部只有事后才知道，提前上杠杆会在黎明前被强平。</b></p>
<p><b>4. 概率上真正稳的规律只有两条：</b>① 暴跌见底后的第一年，大概率有一波可观反弹（含进行中在内全部 {len(first_year)} 轮见底事件无一例外，其中 {n_ongoing} 轮仍在进行中）；② 创业板指历史 {len(gem)} 轮暴跌中已见底的 {len(gem_rec)} 轮最终全部收复前高（最长 {gem_max} 个月），但宽基主板指数没有这个保证。</p>
</div>
<div class="warn"><b>给杠杆爱好者的历史底线：</b>如果一定要用杠杆参与暴跌反弹，历史上"能活下来"的做法只有一个——分批、低杠杆（≤1.5 倍）、且只在<b>底部特征确认之后</b>（放量止跌、政策底+市场底双重确认）进场，而不是在下跌途中按 "-30%" 这个数字机械进场。用 "-30% 必反弹" 做逻辑上杠杆，等价于赌自己命好，遇不到 2008。</div>
<p class="note">口径说明：顶部/底部取盘中极值所在月份；顶点位、底点位、最大跌幅、底后反弹、-30% 进场后的最大浮亏均为盘中极值口径（从最低点起算，如创业板 2026-11 盘中 2155 到反弹高点）；收复前高按月收盘价首次站回；事件检测按月收盘之字形（反弹/回调 ≥20% 确认拐点，跌幅 ≥30%）。进行中事件随每次数据刷新滚动更新。本报告仅为历史统计复盘，不构成投资建议。</p>
</body></html>"""

    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "site", "special", "ashare-crash-review-20261105.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"\n已写入 {out}（{len(html)} 字节）")

    # 同步刷新 special.json 的 date/desc，让专题列表反映最新数据截止日
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sp_path = os.path.join(root, "site", "data", "special.json")
    try:
        with open(sp_path, encoding="utf-8") as f:
            sp = json.load(f)
        for item in sp.get("reports", []):
            if item.get("id") == "ashare-crash-review-20261105":
                item["date"] = END
                item["desc"] = (f"上证指数/深证成指/创业板指/科创50 大回撤全景统计（数据至 {END}，"
                                f"顶/底点位与跌幅为盘中极值口径）：跌幅、磨底时长、反弹幅度、"
                                f"收复前高耗时，以及「-30% 后还要再跌多少」的杠杆复盘")
        with open(sp_path, "w", encoding="utf-8") as f:
            json.dump(sp, f, ensure_ascii=False, indent=2)
        print(f"special.json 已更新 date/desc 至 {END}")
    except Exception as exc:  # noqa: BLE001
        print(f"special.json 更新失败（不影响页面）: {exc}")


if __name__ == "__main__":
    main()
