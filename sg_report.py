"""SG 探针报告：某段时间 SG 后台在忙什么。

  python sg_report.py                 # 今天：按功能汇总 + 最忙的 10 个区间
  python sg_report.py 14:20           # 14:20 前后 10 分钟逐条
  python sg_report.py 20261112           # 某天汇总
  python sg_report.py 14:20 20261112 --span 30
"""
import argparse
import collections
import json
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("time", nargs="?")
    ap.add_argument("date", nargs="?", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--span", type=int, default=10)
    ap.add_argument("--costs", action="store_true", help="按操作和任务列出整图开销")
    a = ap.parse_args()
    if a.time and ":" not in a.time:  # sg_report.py 20261114：只给日期
        a.date, a.time = a.time, None
    p = DATA / f"sg-{a.date}.jsonl"
    if not p.exists():
        print("没有记录", p)
        return
    recs = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    if a.time:
        h, m = map(int, a.time.split(":"))
        c = datetime.strptime(a.date, "%Y%m%d").replace(hour=h, minute=m)
        lo, hi = c - timedelta(minutes=a.span), c + timedelta(minutes=a.span)
        recs = [r for r in recs if lo <= datetime.fromisoformat(r["at"]) <= hi]

    rows = [r for r in recs if "jobs" in r]
    total = collections.Counter(); cnt = collections.Counter(); secs = 0
    for r in rows:
        secs += r.get("span_s") or 0
        for k, v in r["jobs"].items():
            total[k] += v["ms"]; cnt[k] += v["n"]
    busy = sum(total.values())
    print(f"== {len(rows)} 个区间，覆盖 {secs/60:.0f} 分钟；SG 写队列合计 {busy/1000:.0f} 秒"
          f"（队列忙碌墙钟占比 {busy/10/secs if secs else 0:.0f}%，不是 CPU）")
    for r in recs:
        if r.get("worker_restart"):
            print(f"   {r['at'][11:]} 扩展后台重启（账本清零）")
    print("\n-- 按功能")
    for k, ms in total.most_common(15):
        print(f"{ms/1000:8.1f}s {cnt[k]:5d}次  {ms/cnt[k]/1000 if cnt[k] else 0:5.2f}s/次  {k[:80]}")
    if a.costs and secs:
        ms_sum = collections.Counter()
        counts = collections.Counter()
        for r in rows:
            for key, delta in r.get("stores", {}).items():
                if key.startswith(("full-copy:", "full-store ", "full-path ", "noop ")):
                    ms_sum[key] += delta["ms"]
                    counts[key] += delta["n"]
        print("\n-- 整图与标签核对：次/分钟  秒/分钟  毫秒/次")
        for key, ms in ms_sum.most_common():
            n = counts[key]
            print(f"{60*n/secs:9.2f} {ms*.06/secs:8.3f} {ms/max(n,1):9.2f}  {key}")

    shown = rows if a.time else sorted(rows, key=lambda r: -r["busy_ms"] / max(r.get("span_s") or 60, 1))[:10]
    print("\n-- " + ("逐条" if a.time else "最忙的区间"))
    for r in sorted(shown, key=lambda r: r["at"]):
        span = r.get("span_s") or 60
        top = ", ".join(f"{k.split('@')[0].replace('bg:', '')} {v['ms']/1000:.1f}s×{v['n']}"
                        for k, v in list(r["jobs"].items())[:4])
        gl = r.get("graph_loads") or {}
        extra = f"  整图加载 {gl['ms']/1000:.1f}s" if gl.get("n") else ""
        print(f"{r['at'][11:]} {span:5.0f}s  队列忙 {r['busy_ms']/10/span:4.0f}%  {top}{extra}")


if __name__ == "__main__":
    main()
