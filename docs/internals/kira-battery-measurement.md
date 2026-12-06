# Kira: how to measure idle battery drain

Not measured yet. This figure needs a phone or an emulator; it has not been run.

Two runs on the same device, same Wi-Fi, same screen-off conditions, one with
the old Pocket Agent build and one with Kira, eight idle hours each with a
single reminder scheduled (say 6 hours ahead) so the wake path is exercised.

## Setup

1. Charge to 100%, unplug, and leave the phone alone on a table with the screen
   off and Wi-Fi on. Do not open the app during the eight hours.
2. Note the start time.

## Before each run

    adb shell dumpsys batterystats --reset
    adb shell dumpsys alarm > /dev/null

## After eight hours

    adb shell dumpsys batterystats > after.txt
    adb shell dumpsys alarm > alarm.txt
    adb shell dumpsys deviceidle > idle.txt

What to read in `after.txt`:

- `Estimated power use (mAh)` at the bottom: the total, and the per-UID line for
  `com.abdallah.pocketagent`.
- `Wake locks` for the app's process: how long it held one.
- `Sensor` and `Mobile network` lines for the app.

What to read in `alarm.txt`:

- Under the app's package, the number of wakeup alarms that fired in the eight
  hours, and their names. Expect one for the scheduled reminder, plus the
  fifteen-minute safety net if it is still armed.

What to read in `idle.txt`:

- Whether the device reached `IDLE` (Doze) and whether the app was on the
  `whitelist` (battery-optimisation exemption).

## What good looks like

The eight-hour total for the app should be a few mAh, not tens: the process
should be gone for most of the window, one alarm should have fired for the
reminder, and the device should have reached Doze with the app exempted but
quiet. If the app's total stays high with no wakeups, the process is not
sleeping; if the reminder fired late by more than a minute or two, the wake path
is being throttled by the OEM battery manager.
