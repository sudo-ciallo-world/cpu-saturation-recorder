"""Session Graph 扩展探针：每分钟把 SG 后台写队列账本的增量落盘。

账本由 SG 扩展随侧栏同步发给 8767，存在 FocusFlow 库 sg_sidebar_queue 表里，
扩展每次重载就清零，所以要持续抓增量才能事后知道"那一阵是 SG 的哪个功能"。
只读打开 SQLite，不碰浏览器、不碰 WMI。
"""
import ctypes
import json
import pathlib
import sqlite3
import time
import traceback
from datetime import datetime, timedelta

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "data"
DB = pathlib.Path(r"C:\Users\user\Downloads\meme-calculate-pnl-master\meme-calculate-pnl-master"
                  r"\pomodoro\src\data\focusflow_web.sqlite3")
POLL = 60
KEEP_DAYS = 30


def read_queue():
    c = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=3)
    try:
        for (data,) in c.execute("SELECT data FROM sg_sidebar_queue"):
            v = json.loads(data)
            q = ((v.get("webNavigation") or {}).get("sync") or {}).get("queue")
            if q and q.get("stats"):
                return v.get("updated"), q
    finally:
        c.close()
    return None, None


def delta(new, old):
    out = {}
    for k, r in (new or {}).items():
        o = (old or {}).get(k) or {"ms": 0, "count": 0}
        ms, n = r.get("ms", 0) - o.get("ms", 0), r.get("count", 0) - o.get("count", 0)
        if n > 0 or ms > 0:
            out[k] = {"ms": round(ms), "n": n}
    return dict(sorted(out.items(), key=lambda x: -x[1]["ms"]))


def cleanup():
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y%m%d")
    for f in DATA.glob("sg-*.jsonl"):
        if f.stem[3:] < cutoff:
            f.unlink(missing_ok=True)


def main():
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\SGProbeMutex")
    if ctypes.windll.kernel32.GetLastError() == 183:
        return
    DATA.mkdir(exist_ok=True)
    prev = None  # (updated, since, stats)
    last_slow = 0
    day = None
    while True:
        try:
            updated, q = read_queue()
            if q:
                st = q["stats"]
                since = st.get("since")
                if prev and prev[1] == since and updated != prev[0]:
                    jobs = delta(st.get("jobs"), prev[2].get("jobs"))
                    if jobs:
                        gl_new, gl_old = st.get("graphLoads") or {}, prev[2].get("graphLoads") or {}
                        rec = {
                            # updated 是秒级时间戳；since / slow.at 是毫秒
                            "at": datetime.fromtimestamp(updated).isoformat(timespec="seconds"),
                            "span_s": round(updated - prev[0], 1),
                            "busy_ms": sum(r["ms"] for r in jobs.values()),
                            "jobs": jobs,
                            "stores": delta(st.get("stores"), prev[2].get("stores")),
                            "graph_loads": {"n": gl_new.get("count", 0) - gl_old.get("count", 0),
                                            "ms": round(gl_new.get("ms", 0) - gl_old.get("ms", 0))},
                            "slow": [s for s in q.get("slow", []) if s.get("at", 0) > last_slow],
                        }
                        d = datetime.now().strftime("%Y%m%d")
                        with open(DATA / f"sg-{d}.jsonl", "a", encoding="utf-8") as f:
                            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        if d != day:
                            day = d
                            cleanup()
                elif prev and prev[1] != since:
                    d = datetime.now().strftime("%Y%m%d")
                    with open(DATA / f"sg-{d}.jsonl", "a", encoding="utf-8") as f:
                        f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"),
                                            "worker_restart": True}) + "\n")
                slows = [s.get("at", 0) for s in q.get("slow", [])]
                if slows:
                    last_slow = max(last_slow, max(slows))
                if not prev or updated != prev[0] or prev[1] != since:
                    prev = (updated, since, st)
        except Exception:
            with open(DATA / "sg-errors.log", "a", encoding="utf-8") as f:
                f.write(datetime.now().isoformat() + "\n" + traceback.format_exc() + "\n")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
