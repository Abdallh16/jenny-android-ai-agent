# Background lifecycle: sleep when idle, wake only for work

Requested by the user (Telegram 67085454): the app currently stays up in the
background and drains the battery even when there is nothing to do. It should
sleep when idle, wake only for real work (a due cron job or reminder, an
incoming message, a user action), and go back to sleep.

Target device: Samsung Galaxy J6, Android 10, 3 GB RAM, aggressive OEM battery
handling.

## What already exists

The **wake** half is in place and is exact-alarm based:

- `PowerBridge.scheduleWake(atMs, requestCode)` arms an `AlarmManager` alarm.
  Python calls it from the cron service for the next due job
  (`jenny/cron/service.py`, `WAKE_REQUEST_CODE_CRON`) and from the zone
  sentinel (`jenny/cron/zone_watch.py`, `WAKE_REQUEST_CODE_ZONE`).
- `WakeReceiver` turns a fired alarm into `GatewayStarter.ensureUp(...,
  wakeTick = true, wakeCode = code)`, which restarts the foreground service and
  lets Python wake only the subsystem that asked for that code.
- `GatewayWorker` (WorkManager, every 15 minutes) is the safety net if an alarm
  was lost; `Watchdog` and `AlarmClockFallback` cover the case where the process
  dies while the alarm allowlist has expired.
- `BootReceiver` re-arms everything after a reboot or an app update.

So "a due job must still fire on time" is already true today, and the work below
must not weaken it.

## What is missing

1. Nothing ever **stops**. `GatewayService` starts on boot, calls
   `startForeground` immediately, and holds a foreground notification (id 1,
   `gateway_notification_title`) for as long as the process lives, whether a
   turn is running or not. Python and the WebView live in that process.
2. There is no notion of "idle" that both sides agree on: no point in the code
   that asks "is anything due, pending, or running?" and decides to stop.

## Design

**Idle predicate (Python, single source of truth).** A new
`jenny/runtime/lifecycle.py` exposes `idle_report()` returning:

- `running`: a turn, a cron run, a subagent or a browser session is active;
- `pending_inbound`: an unprocessed inbound message is queued;
- `next_due_ms`: the earliest `next_run_at` across cron jobs, zone watches and
  reminders, or `None`;
- `reason`: a short string for the log, so "why did it stay up" is answerable.

**Sleep (Kotlin).** `GatewayService.maybeSleep()` runs after every turn end and
after every cron tick, and only when no Activity is in the foreground:

- if `running` or `pending_inbound`, do nothing;
- if `next_due_ms` is within `SLEEP_GRACE_MS` (5 minutes), stay up;
- otherwise arm the wake alarm for `next_due_ms` (already done by Python),
  drop the foreground notification, `stopForeground(STOP_FOREGROUND_REMOVE)`,
  then `stopSelf()`; if no UI is open, the process is allowed to die, which is
  what actually stops Python and the WebView.

**Notification only while working.** Two states, not one: a silent, low-priority
notification while idle (or none at all once the process is asleep), and the
current "Kira is working" notification only while a turn or a job runs. The user
must be able to tell asleep from working by looking at the shade.

**Incoming messages.** This is the part that decides the battery figure. The
gateway currently receives messages over its own sockets, which cannot exist
while the process is asleep. Two options, and the user has to pick one:

- **Poll on a schedule** (cheap, no server): WorkManager every 15 minutes wakes
  the runtime for a few seconds, drains the channels' inboxes, sleeps again.
  Worst case a message is answered up to 15 minutes late.
- **Push** (instant, needs a relay): a server sends a high-priority FCM data
  message, which wakes the app. Needs an account, a backend and the user's
  consent, and does not work for local-only channels.

**Exemption, asked once, in plain language.** Exact alarms and surviving Doze
need `SCHEDULE_EXACT_ALARM` plus "not optimised" for the app. The settings
screen already knows the state (`PowerBridge.canScheduleExactAlarms`); the
request should be one sentence with a button, not a silent drain.

## Risks

- Killing the process at the wrong moment loses an in-flight turn. The idle
  predicate must be conservative: any doubt means stay up.
- Some OEMs (Samsung included) kill background processes and drop alarms; the
  WorkManager net and the watchdog must stay armed across sleep, or jobs start
  firing late and the user notices exactly that.
- A WebView session open in `browser_*` counts as work; the process must not
  sleep under it.

## Test plan

1. Unit: `idle_report()` in each state (turn running, message queued, job due in
   1 minute, nothing due) with fake clocks.
2. Instrumented (needs a device or an emulator): a job due in 2 minutes fires
   within ±10 s while the app sleeps; a job due in 6 hours does not keep the
   process alive; the notification disappears when idle.
3. Battery: `dumpsys batterystats --reset`, 8 hours idle with one reminder
   scheduled, then `dumpsys batterystats` and `dumpsys alarm` for wakeup count
   and mAh. Compare with the current build on the same device.

## Status

Implemented in this branch:

- `jenny/runtime/lifecycle.py` — the idle predicate and `decide()` (unit-tested,
  ten cases in `tests/runtime/test_lifecycle_idle.py`).
- `jenny/runtime/kira_lifecycle.py` — the bridge that sends the report to Kotlin.
- `GatewayContainer._lifecycle_loop` — one measurement a minute, cancelled on
  shutdown.
- `KiraLifecycleBridge` + `GatewayService.setWorking` / `sleepIfIdle` — the
  notification tells the truth, and the service stops when the report says it
  may. `KiraUi.visible` keeps it up while the app is on screen.
- The restart alarm that `onDestroy` normally arms 30 s later is skipped for a
  deliberate sleep, and the service wakelock is released then, or the process
  would stay awake for nothing.

Still open, and honest about it:

- The Python gateway thread is **not** force-killed; the service leaves the
  foreground and releases its wakelock, and Android may reclaim the process.
  A clean gateway shutdown on sleep is the next step, and it is what would make
  the saving complete.
- The 15-minute incoming-message poll is the chosen design (the user picked
  polling over a relay on 2026-12-06); the `peers` system job already runs on
  that cadence, so sleep windows are bounded by it.
- Nothing here is measured on a device: no emulator and no phone in this
  environment. The recipe is `docs/internals/kira-battery-measurement.md`.
