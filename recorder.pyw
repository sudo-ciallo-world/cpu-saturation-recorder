"""CPU saturation recorder: notes who is using the CPU when the machine is pinned.

Idle cost is one GetSystemTimes call per second. A full process table is read
only while the machine is >= THRESHOLD busy (one NtQuerySystemInformation call,
no WMI, no per-process OpenProcess), so it cannot become a load of its own.

Output (data/):
  minutes-YYYYMMDD.csv   one row per minute: avg/max busy %, seconds >= threshold
  events-YYYYMMDD.jsonl  one record per saturation episode (top processes,
                         foreground app, CPU not attributable to live processes)
"""
import ctypes
import ctypes.wintypes as W
import json
import os
import sys
import time
from collections import Counter, deque
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
THRESHOLD = 90.0      # whole-machine busy %
SUSTAIN = 3           # consecutive 1 s samples at/above threshold
COOLDOWN = 30         # seconds between records during one long episode
TOP = 15
RETENTION_DAYS = 30
OPERATOR = ROOT.parent / "lag-ops" / "lagops.py"  # started when the machine stays pinned
OPERATOR_MINUTES = 5       # pinned minutes out of the last 10
OPERATOR_COOLDOWN = 45 * 60

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
NCPU = os.cpu_count() or 1


def _ft(f):
    return (f.dwHighDateTime << 32) | f.dwLowDateTime


def system_times():
    idle, kern, user = W.FILETIME(), W.FILETIME(), W.FILETIME()
    if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())
    return _ft(idle), _ft(kern) + _ft(user)  # kernel time includes idle


_buf = ctypes.create_string_buffer(4 << 20)


def processes():
    """{pid: (name, cpu_100ns, create_time)} for every process, one syscall."""
    global _buf
    need = ctypes.c_ulong()
    while True:
        st = ntdll.NtQuerySystemInformation(5, _buf, len(_buf), ctypes.byref(need)) & 0xFFFFFFFF
        if st == 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
            _buf = ctypes.create_string_buffer(max(need.value, len(_buf)) * 2)
            continue
        if st:
            raise OSError(f"NtQuerySystemInformation 0x{st:08X}")
        break
    raw, base, off, out = _buf.raw, ctypes.addressof(_buf), 0, {}
    i64 = int.from_bytes
    while True:
        nxt = i64(raw[off:off + 4], "little")
        create = i64(raw[off + 32:off + 40], "little")
        cpu = i64(raw[off + 40:off + 48], "little") + i64(raw[off + 48:off + 56], "little")
        nlen = i64(raw[off + 56:off + 58], "little")
        nptr = i64(raw[off + 64:off + 72], "little")
        pid = i64(raw[off + 80:off + 88], "little")
        name = raw[nptr - base:nptr - base + nlen].decode("utf-16-le") if nptr and nlen else "System Idle"
        if pid:
            out[pid] = (name, cpu, create)
        if not nxt:
            return out
        off += nxt


def foreground():
    pid = W.DWORD()
    u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def record(start, end, seconds, peak, busy_avg):
    fg = foreground()
    rows, attributed = [], 0
    for pid, (name, cpu, create) in end.items():
        before = start.get(pid)
        base = before[1] if before and before[2] == create else 0  # new process: all of it
        delta = (cpu - base) / 1e7 / seconds * 100  # % of one core
        if delta > 0:
            attributed += delta
            rows.append((delta, pid, name, before is None or before[2] != create))
    rows.sort(reverse=True)
    exited = [v[0] for p, v in start.items() if p not in end or end[p][2] != v[2]]
    groups = {}
    for d, _, name, _ in rows:
        n, s = groups.get(name, (0, 0.0))
        groups[name] = (n + 1, s + d)
    total_core = busy_avg * NCPU
    rec = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "window_s": round(seconds, 1), "busy_avg": round(busy_avg, 1), "busy_peak": round(peak, 1),
        "total_core_pct": round(total_core), "attributed_core_pct": round(attributed),
        "unattributed_core_pct": round(max(0.0, total_core - attributed)),
        "started_during": sum(1 for r in rows if r[3]),
        "exited_during": len(exited),
        # Short-lived processes are where the unattributed CPU went; name them.
        "churn": dict(Counter([r[2] for r in rows if r[3]] + exited).most_common(10)),
        "foreground": end.get(fg, ("?",))[0] if fg else None,
        "top": [{"name": n, "pid": p, "core_pct": round(d, 1), "new": new}
                for d, p, n, new in rows[:TOP]],
        "by_name": [{"name": k, "n": v[0], "core_pct": round(v[1], 1)}
                    for k, v in sorted(groups.items(), key=lambda kv: -kv[1][1])[:10]],
    }
    with open(DATA / f"events-{datetime.now():%Y%m%d}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def prune():
    cutoff = (datetime.now() - timedelta(days=RETENTION_DAYS)).strftime("%Y%m%d")
    for p in DATA.glob("*-*.*"):
        stamp = p.stem.rsplit("-", 1)[-1]
        if stamp.isdigit() and stamp < cutoff:
            p.unlink(missing_ok=True)


def start_operator():
    import subprocess
    if OPERATOR.exists():
        subprocess.Popen([sys.executable, str(OPERATOR), "run"], cwd=OPERATOR.parent, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW | subprocess.NORMAL_PRIORITY_CLASS)


def main():
    DATA.mkdir(exist_ok=True)
    if not k32.CreateMutexW(None, False, "Local\\cpu-saturation-recorder") or ctypes.get_last_error() == 183:
        return  # already running
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.SetPriorityClass.argtypes = [W.HANDLE, W.DWORD]
    k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00008000)  # above normal: still sees the spike
    idle0, tot0 = system_times()
    minute, msamples, hot = None, [], deque(maxlen=SUSTAIN)
    episode = None  # (snapshot, t_start, samples)
    last_record, last_prune = 0.0, 0.0
    averages, last_operator = deque(maxlen=10), -float(OPERATOR_COOLDOWN)
    while True:
        time.sleep(1)
        idle1, tot1 = system_times()
        busy = 100.0 * (1 - (idle1 - idle0) / max(1, tot1 - tot0))
        idle0, tot0 = idle1, tot1
        now = time.monotonic()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        if stamp != minute:
            if minute and msamples:
                path = DATA / f"minutes-{minute[:10].replace('-', '')}.csv"
                new = not path.exists()
                with open(path, "a", encoding="utf-8") as f:
                    if new:
                        f.write("minute,avg,max,secs_over\n")
                    f.write(f"{minute},{sum(msamples) / len(msamples):.1f},{max(msamples):.1f},"
                            f"{sum(1 for s in msamples if s >= THRESHOLD)}\n")
                averages.append(sum(msamples) / len(msamples))
                if (sum(a >= THRESHOLD for a in averages) >= OPERATOR_MINUTES
                        and now - last_operator >= OPERATOR_COOLDOWN):
                    last_operator = now
                    try:
                        start_operator()
                    except OSError:
                        pass
            minute, msamples = stamp, []
            if now - last_prune > 86400:
                prune()
                last_prune = now
        msamples.append(busy)
        hot.append(busy)
        if busy >= THRESHOLD:
            if episode is None:
                try:
                    episode = (processes(), now, [busy])
                except OSError:
                    episode = None
                continue
            episode[2].append(busy)
            if (len(hot) == SUSTAIN and min(hot) >= THRESHOLD and now - last_record >= COOLDOWN):
                try:
                    record(episode[0], processes(), now - episode[1], max(episode[2]),
                           sum(episode[2]) / len(episode[2]))
                    last_record = now
                except OSError:
                    pass
                episode = None
        else:
            episode = None


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        with open(ROOT / "data" / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat()} {traceback.format_exc()}\n")
        sys.exit(1)
