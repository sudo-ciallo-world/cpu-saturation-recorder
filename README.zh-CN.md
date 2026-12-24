# CPU 打满记录器

[English](README.md) | 简体中文

全机 CPU 连续 3 秒 ≥90% 时，记下当时最吃 CPU 的进程、前台窗口和短命进程，用来回答"刚才卡的那一下是谁"。

- **平时开销**：每秒一次系统调用（`GetSystemTimes`），实测约 0.3% 一个核。只在打满时用一次 `NtQuerySystemInformation` 读全部进程（约 0.1 秒），不碰 WMI，也不逐个打开进程。
- **自启**：计划任务 `CPU Saturation Recorder`（登录时，`C:\Python314\pythonw.exe`，无窗口，崩溃后 1 分钟内重启，最多 3 次）。用互斥量防止重复运行。
- **数据**（`data/`，保留 30 天）：
  - `minutes-YYYYMMDD.csv`：每分钟的平均/最高占用、≥90% 的秒数
  - `events-YYYYMMDD.jsonl`：每次打满一条。单次长时间打满时，最多每 30 秒记一条。
  - `errors.log`：仅在崩溃时写入
- **查询**：
  - `python report.py`：今天最忙的分钟和所有打满记录
  - `python report.py 10:20`：10:20 前后 5 分钟
  - `python report.py 10:20 20261110 --span 15`：指定日期，前后 15 分钟
- **口径**：`core_pct` 是"一个逻辑核的百分比"，本机 8 核，800% = 全机满载。
  - `unattributed`：打满窗口内已经退出的进程用掉的 CPU，快照抓不到。
  - `churn`：这些短命进程的名字。
- **自动处理**：10 分钟里有 5 分钟平均 ≥90% 时，启动旁边的 [`lag-ops`](../lag-ops/README.zh-CN.md) 处理一轮，两轮至少隔 45 分钟。
- **停用**：`Disable-ScheduledTask 'CPU Saturation Recorder'`，然后结束对应的 `pythonw` 进程。

配套工具：
- Brave 网页/扩展级归因看 `C:\Users\user\Downloads\code\brave-lag-diagnoser-20260810-0051`（探针扩展在"日常"里）。
- 后台 AI 子任务降优先级由计划任务 `CPU Priority Guard` 负责。

## SG 探针（2026-11-12 加）

专门回答"SG 扩展那一阵在忙什么"。SG 扩展把后台写队列账本（各功能次数/耗时、整图存盘、慢任务）随侧栏同步发给 8767，存在 FocusFlow 库 `sg_sidebar_queue` 表，但扩展一重载就清零。探针每 60 秒只读一次，把增量落盘。

- 计划任务 `SG Probe`（登录时，`C:\Python314\pythonw.exe sg_probe.pyw`，无窗口，互斥量防重复）
- 数据：`data/sg-YYYYMMDD.jsonl`，每个账本更新区间一条；扩展后台重启记一条 `worker_restart`；出错写 `data/sg-errors.log`
- 查询：`python sg_report.py`（今天按功能汇总 + 最忙区间）、`python sg_report.py 14:20`（前后 10 分钟逐条）
- 口径：`ms` 是任务在写队列里运行的墙钟时间（含等存储 I/O），"%核"是近似值，偏高
- 停用：`Disable-ScheduledTask 'SG Probe'`，再结束对应 pythonw
