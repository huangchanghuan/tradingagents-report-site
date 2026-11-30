#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
国家队（汇金）宽基ETF行为规律 — 510300 复盘专题「动态化」生成器。
每次同步根据最新数据重算整页：
  - 510300 日线（腾讯 fqkline，前复权，2015-01-05 起）→ 价格/量能/250日分位/前瞻收益
  - site/data/nt_shares.json（sync_nt_shares.py 产出）→ 份额曲线（月频锚点 + 日频尾段）
  - 进行中的承接窗口自动延伸到最新交易日并重算指标
  - 动态文字：数据区间、份额曲线注释、表格脚注、「最新动态」条目
模板: scripts/nt_review_template.html（占位符 __DATA__/__SUB__/__CHART2_NOTE__/__TBL_FOOT__/__LATEST_LI__）
输出: site/special/nt-pattern-review.html + special.json 日期联动
用法: python3 gen_nt_review.py
"""
import json
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
TEMPLATE = Path(__file__).resolve().parent / "nt_review_template.html"
REF = Path(__file__).resolve().parent / "nt_review_ref.json"   # 事件窗口与标注点配置（历史事实，人工维护）
OUT = SITE / "special" / "nt-pattern-review.html"
SPECIAL_JSON = SITE / "data" / "special.json"
SYMBOL = "sh510300"
START = "2015-01-05"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
HOSTS = ("https://web.ifzq.gtimg.cn", "https://proxy.finance.qq.com/ifzqgtimg", "https://ifzq.gtimg.cn")


def fetch_daily(symbol):
    """腾讯日线（前复权），700 日分块。返回 (dates, closes, vols)。"""
    dates, closes, vols = [], [], []
    cur = date.fromisoformat(START)
    end = date.today()
    while cur <= end:
        w_end = min(date.fromordinal(cur.toordinal() + 699), end)
        param = f"{symbol},day,{cur:%Y-%m-%d},{w_end:%Y-%m-%d},640,qfq"
        rows = None
        for host in HOSTS:
            for attempt in range(3):
                try:
                    req = urllib.request.Request(f"{host}/appstock/app/fqkline/get?param={param}",
                                                 headers={"User-Agent": UA, "Referer": "https://gu.qq.com/"})
                    data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))["data"][symbol]
                    rows = data.get("qfqday") or data.get("day")
                    if rows:
                        break
                except Exception:
                    time.sleep(1.5 * (attempt + 1))
            if rows:
                break
            time.sleep(1)
        if not rows:
            raise RuntimeError(f"{symbol} 日线拉取失败: {cur}~{w_end}")
        for it in rows:
            dates.append(str(it[0])[:10])
            closes.append(round(float(it[2]), 3))
            vols.append(float(it[5]))
        cur = w_end + __import__("datetime").timedelta(days=1)
        time.sleep(0.5)
    return dates, closes, vols


def merge_shares():
    """份额曲线：月频锚点（2015 起）+ 日频尾段（近 45 交易日），日频优先。返回 (dates, vals 亿份)。"""
    st = json.loads((SITE / "data" / "nt_shares.json").read_text(encoding="utf-8"))
    pts = {}
    for ym, v in sorted(st.get("monthly", {}).items()):
        if "510300" in v.get("shares", {}):
            pts[v["date"]] = round(v["shares"]["510300"] / 1e4, 1)
    for d, v in sorted(st.get("daily", {}).items()):
        if "510300" in v:
            pts[d] = round(v["510300"] / 1e4, 1)
    pts = {k: pts[k] for k in sorted(pts)}
    return list(pts.keys()), list(pts.values()), st


def compute_events(dates, closes, vols, events):
    idx = {d: i for i, d in enumerate(dates)}
    n = len(dates)
    out = []
    last_ev = events[-1]
    for e in events:
        # 进行中的承接窗口自动延伸到最新交易日
        end = dates[-1] if (e is last_ev and e["type"] == "buy") else min(e["end"], dates[-1])
        if e["start"] not in idx:
            raise RuntimeError(f"窗口起点 {e['start']} 不在日线范围内")
        i0 = idx[e["start"]]
        i1 = idx[end]
        i2 = min(i1, n - 1)
        vol_win = sum(vols[i0:i2 + 1]) / (i2 - i0 + 1)
        base = sum(vols[max(0, i0 - 60):i0]) / max(1, min(60, i0))
        vol_ratio = round(vol_win / base, 2) if base else None
        chg_pct = round((closes[i2] / closes[i0] - 1) * 100, 2)
        window = closes[max(0, i2 - 249):i2 + 1]
        pos_pct = round((sum(1 for c in window if c <= closes[i2]) / len(window)) * 100, 1)
        fwd = {}
        for key, off in (("T20", 20), ("T60", 60), ("T120", 120)):
            j = i2 + off
            fwd[key] = round((closes[j] / closes[i2] - 1) * 100, 2) if j < n else None
        out.append({**e, "end": end, "vol_ratio": vol_ratio, "chg_pct": chg_pct,
                    "pos_pct": pos_pct, "fwd": fwd})
    return out


def main() -> int:
    ref = json.loads(REF.read_text(encoding="utf-8"))
    dates, closes, vols = fetch_daily(SYMBOL)
    sh_dates, sh_vals, nt_state = merge_shares()
    events = compute_events(dates, closes, vols, ref["events"])
    marks = ref["marks"]

    # 份额曲线净变动
    sh_chg = [None] + [round(sh_vals[i] - sh_vals[i - 1], 1) for i in range(1, len(sh_vals))]

    data = {"dates": dates, "closes": closes, "vols": vols,
            "shDates": sh_dates, "shVals": sh_vals, "shChg": sh_chg,
            "events": events, "marks": marks}

    # ---------- 动态文字 ----------
    n = len(dates)
    last_d, last_c = dates[-1], closes[-1]
    win = closes[max(0, n - 250):]
    pos = round(sum(1 for c in win if c <= last_c) / len(win) * 100, 1)
    latest_sh = sh_vals[-1]
    # 近 20 个份额采样点的净变动（约 1 个月）
    look = min(20, len(sh_vals) - 1)
    chg20 = round(sh_vals[-1] - sh_vals[-1 - look], 1)
    trend = ("持续净申购" if chg20 > 5 else ("持续净赎回" if chg20 < -5 else "申赎大体平衡"))
    direction = "流入" if chg20 > 0 else "流出"

    q3 = {"label": e["label"] for e in events}
    # 未到期的前瞻收益
    pending = [(e["label"], [k for k, v in e["fwd"].items() if v is None]) for e in events
               if any(v is None for v in e["fwd"].values())]
    pend_txt = "；".join(
        f"{lb} 的 {'/'.join('T+' + k[1:] for k in sorted(ps, key=lambda x: int(x[1:])))} 尚未到期"
        for lb, ps in pending) or "各窗口前瞻收益均已到期"

    sub = (f"价格与成交量：腾讯财经日线（前复权），{dates[0]} ~ {last_d}；"
           f"份额：上交所官方按日归档（月频采样，万份→亿份）与基金定期报告；"
           f"事件窗口为公开公告/定期报告/申赎数据的推定口径。生成日期：{date.today().isoformat()}")
    chart2_note = (
        f"份额（上交所官方申赎口径）比K线量能更能锁定国家队：月频采样下，2024年低位持续净申购、"
        f"2026-01起腰斩式净赎回、2026年9月起持续净申购（241→{latest_sh}亿份），与K线的天量顶部/底部放量一一对应。"
        f"精确到日的变化见基金定期报告披露的季度节点：888(25年末)→448(26Q1)→189(26Q2)→241(26Q3)→"
        f"{latest_sh}({sh_dates[-1][5:]})亿份。")
    tbl_foot = (f"前瞻收益为窗口末收盘相对后20/60/120个交易日收盘的涨跌幅；{pend_txt}。"
                f"样本量小（8个窗口），统计意义有限，规律以方向一致性为主。")
    latest_li = (
        f"<b>最新动态（{last_d} 收盘复核，本条每次发布自动重算）。</b>"
        f"510300 收 {last_c} 元，250 日价格分位 {pos}%；"
        f"份额 {latest_sh} 亿份，最近约一个月净{direction} {abs(chg20)} 亿份（{trend}）。"
        + ("进行中的「2026-09~11 低位承接」窗口已自动延伸至最新交易日并重算指标；"
           if events[-1]["end"] == last_d else "")
        + ("当前处于低位承接窗口，价格尚未确认反转前仅提示「下行风险被承接」，不构成加仓信号。"
           if events[-1]["type"] == "buy" and pos < 60 else
           "当前份额行为与价格位置的组合请对照上文规律①②判断所处区间。"))

    tpl = TEMPLATE.read_text(encoding="utf-8")
    html = (tpl.replace("__SUB__", sub)
               .replace("__CHART2_NOTE__", chart2_note)
               .replace("__TBL_FOOT__", tbl_foot)
               .replace("__LATEST_LI__", latest_li)
               .replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
    OUT.write_text(html, encoding="utf-8")

    # special.json 日期联动（数据截止日）
    sj = json.loads(SPECIAL_JSON.read_text(encoding="utf-8"))
    for r in sj["reports"]:
        if r["id"] == "nt-pattern-review":
            r["date"] = last_d
    SPECIAL_JSON.write_text(json.dumps(sj, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[国家队复盘] 已重生成: 日线 {dates[0]}~{last_d} ({n} 根) | 份额 {len(sh_vals)} 点 "
          f"(最新 {latest_sh} 亿份) | 窗口末分位: " +
          ", ".join(f"{e['label'].split()[0]}={e['pos_pct']}%" for e in events))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
