# Syllabus Exceptions · 课表例外单

Check a recurring class calendar against holiday and makeup dates, offline.
See what would move, what would be cancelled, and what needs a human decision.
Export just the safe exceptions after reviewing the plan.

已有复发课表遇到停课或补课时，用一张日期表查冲突。先在本机查看变更清单，
确认后再导出能安全表达的单次例外。原文件保持不变。

[中文快速开始](#中文快速开始) · [English quick start](#english-quick-start) · [Examples](examples/) · [Prior art](PRIOR-ART.md) · [Test evidence](VERIFICATION.md)

| Original · 原课 | Request · 安排 | Result · 结果 |
| --- | --- | --- |
| Sep 14, 09:00–10:30 | Sep 12 | **Move · 补课** at 09:00 |
| Sep 21, 07:30 and 09:00 | No classes | **Cancel · 停课** for two instances |
| Sep 28 | Already excluded by EXDATE | **Skip · 跳过** |
| Sep 14, 09:00–10:30 | Sep 19 instead | **Review · 待确认** because a seminar starts at 10:00 |

The first three rows use [dates.csv](examples/dates.csv). The last uses
[collision.csv](examples/collision.csv) in a separate run. All examples are fictional.

## 中文快速开始

需要 Python 3.10 或更新版本。从仓库根目录运行。建议先建虚拟环境，首次安装需要获取依赖，
安装后处理课表无需联网或登录。在 macOS 和 Linux 上可执行以下命令。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/syllabus-exceptions examples/term.ics examples/dates.csv --zone Asia/Shanghai --out preview
```

Windows PowerShell 可直接使用虚拟环境中的程序，无需激活脚本。

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\syllabus-exceptions.exe examples/term.ics examples/dates.csv --zone Asia/Shanghai --out preview
```

1. 双击 `preview/index.html`，核对原时间、目标时间和原因。示例应显示补课 1 次、停课 2 次、跳过 1 次。
2. 用自己的**纯课表**替换示例 ICS。复制 CSV，保留表头。每行写一个原上课日，第二列填补课日，留空表示当日停课。留空的第三列也要保留逗号。请明确填写学校所在时区。
3. 每次换一个新输出目录。确认预览后，用同样的输入把 `--out preview` 改成 `--out checked --emit`。只有可导出的条目才会写入 `checked/exceptions.ics`。若日期表或课表有变，先重新预览。
4. 用 `examples/collision.csv` 再跑一次，指定另一个新目录。程序返回 1，报告指出与讲座冲突，即使加了 `--emit` 也不会写入这次补课。

**导入前请先备份并用副本测试。** 例外文件只含变更，普通导入可能被忽略或产生重复。
如果客户端不能识别单次例外，请按预览在原日历中选择“仅此日程”逐项修改。
已改过的课、无法确定的时间、邀请和不支持的重复规则需要人工确认。
本工具不发送会议通知，不修改账号，不读取其他日历。报告含课程名、UID 和原因，请勿公开私人报告。


新增 `--markdown` 开关：在新建的 `--out` 目录中同时写入经过转义的 `summary.md`（不改变原有退出码、stdout 和 `exceptions.ics` 导出条件）。文件读取拒绝符号链接并校验普通文件描述符。

## English quick start

Use Python 3.10+ from the repository root. A first installation downloads
dependencies. After installation the CLI needs no account or network connection.
On macOS or Linux run the following commands.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/syllabus-exceptions examples/term.ics examples/dates.csv --zone Asia/Shanghai --out preview
```

For Windows PowerShell use the three commands in the [Chinese quick start](#中文快速开始)
or the equivalent below.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\syllabus-exceptions.exe examples/term.ics examples/dates.csv --zone Asia/Shanghai --out preview
```

Open **preview/index.html** locally. Expect one move, two cancellations, one
skip and no reviews. After checking the list, repeat the command with the same
inputs and replace `--out preview` with `--out checked --emit`. Choose a fresh
folder on each run. The parent directory must already exist. The CLI recomputes
the plan, so preview again whenever an input changes.

Use [collision.csv](examples/collision.csv) instead for a second run. The seminar
on Sep 19 blocks the proposed makeup. Exit status 1 signals manual review.
Even with `--emit`, the blocked move stays out of the ICS file.

### Write the date table

Save UTF-8 CSV with this exact header. Dates use the campus time zone from
`--zone`, regardless of your computer's location. Use an IANA name such as
`Asia/Shanghai` or `America/New_York`.

```csv
source,makeup,reason
2026-09-14,2026-09-12,Campus closure
2026-09-21,,Study day
```

* Every recurring class **starting** on the source day is in scope. Use a
  course-only calendar. A blank makeup cancels those occurrences. A date moves
  them to the same campus clock time, keeping elapsed duration.
* Map actual dates, including any Saturday makeup for a particular Monday.
  An earlier makeup is allowed. Duplicate sources and destinations that are
  themselves source dates are rejected. Multiple sources may share a destination
  if their classes do not overlap.
* Single appointments only reserve time. A class ending just as another starts
  is fine. Collisions with existing events or other proposed moves require review.
  A day with no confirmed recurring start gets a skip row. Check any separate
  review rows before treating that date as free.
* Use 1–366 rows with dates in 1900–2100. Reasons are optional, single-line,
  up to 240 characters. Quote a reason containing a comma.

### Use the results

| Exit | Files and next step |
| --- | --- |
| 0 | Read `index.html` or `changes.json`. With `--emit`, a nonempty safe set also produces `exceptions.ics`. |
| 1 | Review the flagged entries manually. An export may contain **only the remaining safe subset**. |
| 2 | Check the input, zone, or output path. Discard any incomplete output after a write failure. |

Back up the original and test against a **disposable copy of the series**.
Generic imports may ignore detached events or create duplicates. If your client
does not reconcile them, apply the report manually with “this event only.”
There is no calendar account access, invitation delivery, subscription, or automatic merge.

Each exported VEVENT keeps its UID. RECURRENCE-ID points to its **original**
start in the original UTC or TZID form, even after a move. A cancellation has
STATUS:CANCELLED. Each exception has a fresh DTSTAMP, the master's SEQUENCE
plus one and explicit start and end times. Named zones include a bounded
VTIMEZONE definition. No master RRULE is copied.

### Supported calendars and limits

* UTF-8 iCalendar 2.0. Timed events use UTC or a recognized IANA TZID
  and either DTEND (up to seven days) or a positive DURATION under one day.
  Named times use the installed zone database. Embedded definitions are checked
  for matching offsets at the times used. Keep system time zone data current.
* DAILY and WEEKLY with plain BYDAY, WKST, INTERVAL up to 366, COUNT or UTC
  UNTIL. EXDATE removes instances. Existing detached exceptions reserve their
  actual times unless cancelled. Affected overrides always go to review.
* Ambiguous or missing local times during clock changes, all-day or floating
  events, unknown zones, scheduling methods, invitations, RDATE, range overrides
  and unsupported rules require review. Unresolved occupancy blocks all moves.
  Independent, unambiguous cancellations can still be exported. Malformed files
  or unsafe timezone definitions can stop the run entirely.
* Inputs are capped at 4 MiB of ICS and 256 KiB of CSV. Use at most 5,000
  VEVENTs, 1,024 characters per UID or SUMMARY and a small set of date changes.
  Scans stop eight days past the last requested date to check later overlaps.
  A scan over 3,660 days from a series start or over 100,000 generated instances
  triggers review. Split large batches that hit the 5,000-change limit.
* Only this file contributes conflicts. Reports contain titles, identifiers, times
  and reasons, including conflicting titles. Exported events include their titles
  and UIDs. Descriptions, locations, alarms, links and CSV reasons are omitted
  from the ICS. Keep all output private. HTML contains no scripts or remote resources.

## Other tools and development

[kebiao2ics](https://github.com/hc-ui/kebiao2ics) generates a timetable with
holiday settings. [icalcli](https://github.com/jrvarma/icalcli) edits calendars.
[Google Calendar](https://developers.google.com/workspace/calendar/api/guides/recurringevents)
can update a live instance through its API. This tool starts with an existing
file and a list of exact dates, checks destination conflicts and leaves an offline
record of each decision. See [PRIOR-ART.md](PRIOR-ART.md) for the comparison.

For development, install `python -m pip install ".[test]"` in a virtual environment.
Run `python -m pytest -q` and `ruff check .`. See [VERIFICATION.md](VERIFICATION.md)
for the tested scope and replay procedure. Released under the [MITNC-1.0](LICENSE).

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。


新增 `--csv` 开关：在新建的 `--out` 目录中同时写入带 UTF-8 BOM 的 `changes.csv`（固定 9 列，清理不可见控制字符并防止表格公式注入），不改变 stdout、退出码或 `exceptions.ics` 导出条件。`changes.json` 的每个变更条目新增 `reason_code` 字段：非 `review` 动作为空字符串，`review` 为稳定机器可读原因码；原有字段全部保留。写入阶段发生非 `OSError` 异常时同样回滚新建目录。

Adding `--csv` also writes `changes.csv` (UTF-8 with BOM, a fixed nine-column header,
control characters stripped, and leading `=`, `+`, `-`, or `@` values neutralized
with `'`) inside the same newly created folder. It does not change stdout, exit
status, or the `exceptions.ics` export rules. Every entry in `changes.json` now also
carries `reason_code`: `""` for `move`, `cancel`, and `skip`, and a stable machine
code for `review`; all previous keys are unchanged. Write failures other than
`OSError` also clean up the partial output directory before re-raising.
