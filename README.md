# CPU Saturation Recorder

English | [简体中文](README.zh-CN.md)

Answers one question on Windows: **what was eating the CPU when everything froze a moment ago?**

When the whole machine stays at 90% CPU or more for 3 seconds, it writes down the busiest processes, the foreground window and any short-lived processes. By the time you open Task Manager the culprit is usually gone; here you can look it up afterwards.

- **Cheap while idle.** One system call per second (`GetSystemTimes`), about 0.3% of one core on my machine. Only during saturation does it take a full process snapshot, which takes about 0.1 s. No WMI, no opening of individual processes.
- **Catches processes that already exited.** `unattributed` is the CPU used by processes that ended inside the window, and `churn` lists their names.
- **Can hand over to a fixer.** When 5 of the last 10 minutes averaged 90% or more, it starts [`lag-ops`](../lag-ops) if that folder is next to it, at most once every 45 minutes.

## Run

Python 3 on Windows, no packages needed.

```powershell
pythonw recorder.pyw                      # start recording, no window
python report.py                          # today's busiest minutes and every saturation event
python report.py 10:20                    # 5 minutes around 10:20
python report.py 10:20 20261110 --span 15 # another day, 15 minutes around
```

To keep it running, register `pythonw recorder.pyw` as a scheduled task at logon. A mutex prevents a second copy.

## Data

Everything stays in `data/` for 30 days:

| File | Content |
|---|---|
| `minutes-YYYYMMDD.csv` | average and peak load per minute, seconds at 90% or more |
| `events-YYYYMMDD.jsonl` | one line per saturation event, at most one every 30 s during a long one |
| `errors.log` | written only after a crash |

`core_pct` is a percentage of one logical core, so an 8-core machine is full at 800%.

`sg_probe.pyw` and `sg_report.py` are a second probe for one of my own browser extensions. You can ignore or delete them.
