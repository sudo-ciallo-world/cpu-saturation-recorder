"""Show what was saturating the CPU around a time.

  python report.py              # today: busiest minutes + every episode
  python report.py 10:20        # +-5 minutes around 10:20 today
  python report.py 10:20 20261110 --span 15
"""
import argparse
import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("time", nargs="?")
    ap.add_argument("date", nargs="?", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--span", type=int, default=5, help="minutes either side")
    a = ap.parse_args()
    day = datetime.strptime(a.date, "%Y%m%d")
    lo = hi = None
    if a.time:
        h, m = map(int, a.time.split(":"))
        center = day.replace(hour=h, minute=m)
        lo, hi = center - timedelta(minutes=a.span), center + timedelta(minutes=a.span)

    minutes = []
    mp = DATA / f"minutes-{a.date}.csv"
    if mp.exists():
        with open(mp, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                t = datetime.strptime(r["minute"], "%Y-%m-%d %H:%M")
                if lo is None or lo <= t <= hi:
                    minutes.append((t, float(r["avg"]), float(r["max"]), int(r["secs_over"])))
    if lo is None:
        print(f"== {a.date}: {len(minutes)} minutes logged; "
              f"{sum(1 for m in minutes if m[3] >= 10)} minutes with >=10 s at >=90%")
        shown = sorted(minutes, key=lambda m: -m[3])[:15]
        shown.sort()
    else:
        shown = minutes
    for t, avg, mx, over in shown:
        print(f"{t:%H:%M}  avg {avg:5.1f}%  max {mx:5.1f}%  {over:2d}s >=90%")

    ep = DATA / f"events-{a.date}.jsonl"
    events = []
    if ep.exists():
        for line in ep.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            t = datetime.fromisoformat(r["at"])
            if lo is None or lo <= t <= hi:
                events.append(r)
    print(f"\n== {len(events)} saturation episodes")
    for r in events:
        print(f"\n{r['at'][11:]}  busy {r['busy_avg']}% over {r['window_s']}s  foreground={r['foreground']}"
              f"  unattributed {r['unattributed_core_pct']}% core  "
              f"(+{r['started_during']} started / -{r['exited_during']} exited)")
        if r.get("churn"):
            print("    short-lived: " + ", ".join(f"{k} x{v}" for k, v in r["churn"].items()))
        for g in r["by_name"][:8]:
            print(f"    {g['core_pct']:6.1f}% core  {g['name']} x{g['n']}")


if __name__ == "__main__":
    main()
