# sonar-sync

> Keep the Windows Default Playback Device in lockstep with SteelSeries Sonar's
> active hardware route, so your keyboard's hardware volume knob keeps adjusting
> the device you're actually hearing.

---

## Why this exists

SteelSeries Sonar is a virtual audio device (VAD) that sits between every app on
your machine and the real sound hardware. Its UI lets you flip the physical
output between, say, your **Arctis Nova Pro Wireless** headset, your **JBL Flip
7** Bluetooth speaker, and your laptop's **Realtek** speakers — instantly,
without unplugging anything.

The catch: when Sonar swaps the physical destination, **Windows' Default
Playback Device does not follow**. Windows still thinks the old device is
default. That breaks two things:

1. **Hardware volume knobs become useless.** Most keyboards (and many mice)
   send volume-up / volume-down / mute as Windows Multimedia keys, which only
   adjust whatever the *Windows default* is. After Sonar swaps the route, your
   knob turns the volume on the wrong (silent) device.
2. **Per-app default device routing falls back to the Windows default**, so
   apps that don't go through Sonar end up on the wrong output too.

`sonar_sync.pyw` is a tiny headless daemon that closes that gap. It polls
Sonar's local HTTP API every 1.5 seconds and, the moment the active channel's
hardware endpoint changes, invokes NirSoft's [SoundVolumeView] CLI to
re-point Windows' Default Multimedia **and** Default Communications devices
at the new endpoint.

[SoundVolumeView]: https://www.nirsoft.net/utils/sound_volume_view.html

---

## How it works

```
+------------------+     GET /classicRedirections      +-------------------+
|  sonar_sync.pyw  |  -------------------------------->|  Sonar HTTP API   |
|  (1.5 s polling) |                                   |  (127.0.0.1:NNN)  |
+--------+---------+                                   +-------------------+
         |
         | deviceId changed?
         v
+--------+---------+    /SetDefault "{guid}" 1     +--------------------+
| SoundVolumeView  |  ---------------------------->|  Windows audio     |
| (NirSoft CLI)    |  /SetDefault "{guid}" 2       |  endpoint policy   |
+------------------+                               +--------------------+
```

1. **Discovery.** The daemon reads
   `C:\ProgramData\SteelSeries\SteelSeries Engine 3\coreProps.json` for the
   Engine's `ggEncryptedAddress` (the GG main webserver). It calls
   `https://<engine>/subApps` to find Sonar's advertised `webServerAddress`.
   If for some reason Sonar isn't listed there, it falls back to scanning the
   listening TCP ports owned by `SteelSeriesSonar.exe` via `netstat`.
2. **Polling.** Every 1.5 s it `GET`s `<sonar>/classicRedirections`, which
   returns one row per Sonar channel (`game`, `chat`, `media`, `aux`) with
   the physical Windows audio endpoint GUID (`deviceId`) each is currently
   routed to.
3. **Detection.** It tracks the `media` channel's `deviceId`. (Override with
   the `SONAR_SYNC_CHANNEL` env var.) When the string changes from the
   previous poll, it considers Sonar to have swapped.
4. **Apply.** For each of the two default-device types NirSoft supports —
   `1` (Multimedia) and `2` (Communications) — it shells out to
   `SoundVolumeView.exe /SetDefault "{guid}" <type>`.
5. **Loop.** Polls again next tick. Errors are logged and retried with
   exponential backoff (capped at 30 s). Sonar restarts are handled
   gracefully (the daemon re-runs discovery on the next error).

The daemon logs to `C:\audio-tools\sonar_sync.log` and never opens a console
window — it runs under `pythonw.exe`.

### Why `media`, not `master`?

Sonar's `/classicRedirections` exposes `game`, `chat`, `media`, `aux` only.
There is no row literally named `master`. The `media` channel is the
primary music / system-audio output and is the closest match to "what
Windows' default playback device should track". If you'd rather watch a
different channel, set `SONAR_SYNC_CHANNEL` before launch:

```powershell
setx SONAR_SYNC_CHANNEL game
& 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe' 'C:\audio-tools\sonar_sync.pyw'
```

---

## Repository layout

```
sonar-sync/
├── .gitignore
├── README.md
├── sonar_sync.pyw       # the daemon (rename to .py when editing)
├── sonar_sync.xml       # Task Scheduler definition (registered by install_task.ps1)
├── install_task.ps1     # elevated installer: registers the scheduled task
├── uninstall_task.ps1   # removes the scheduled task + Startup shortcut
├── test_sonar_sync.py   # one-shot smoke test of the whole pipeline
├── sonar_monitor.py     # verbose poller, prints every /classicRedirections change
└── snapshot.py          # one-shot dump of all Sonar API state
```

The deployed copies live in `C:\audio-tools\`. The repo is the source of
truth; redeploy with `robocopy /MIR D:\Repos\bberka\sonar-sync C:\audio-tools`
after a pull.

---

## Prerequisites

- **Windows 10 / 11** (uses the Win32 audio endpoint API via NirSoft's CLI).
- **SteelSeries GG + Sonar**, currently running. The Engine HTTP endpoint
  (`ggEncryptedAddress`) and Sonar's webserver must both be live.
- **Python 3.10+**, 64-bit. The project uses the standard library plus
  `requests`. (`steelseries-sonar-py` is installed but not actually imported
  by the daemon — its discovery code was reimplemented inline to avoid a
  library-version dependency for a 5-line task.)
- **NirSoft SoundVolumeView** (64-bit). Free; download from
  <https://www.nirsoft.net/utils/soundvolumeview-x64.zip>.

---

## Installation

There are two ways to make the daemon start at logon. Pick one.

### Option A — Startup folder shortcut (no admin required)

The simplest path. A `.lnk` in your Startup folder runs the daemon every time
you sign in.

1. Deploy files to `C:\audio-tools\`:

   ```powershell
   New-Item -ItemType Directory -Path 'C:\audio-tools' -Force
   Copy-Item -Path 'D:\Repos\bberka\sonar-sync\*' -Destination 'C:\audio-tools\' -Recurse -Force
   # Download NirSoft SoundVolumeView into the same folder
   Invoke-WebRequest -Uri 'https://www.nirsoft.net/utils/soundvolumeview-x64.zip' -OutFile "$env:TEMP\svv.zip"
   Expand-Archive -Path "$env:TEMP\svv.zip" -DestinationPath 'C:\audio-tools\' -Force
   Remove-Item "$env:TEMP\svv.zip"
   ```

2. Install Python deps (one-shot):

   ```powershell
   & 'C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe' -m pip install requests
   ```

3. Create the Startup shortcut:

   ```powershell
   $shell = New-Object -ComObject WScript.Shell
   $shortcut = $shell.CreateShortcut("$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk")
   $shortcut.TargetPath       = 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe'
   $shortcut.Arguments        = 'C:\audio-tools\sonar_sync.pyw'
   $shortcut.WorkingDirectory = 'C:\audio-tools'
   $shortcut.WindowStyle      = 7     # minimized / hidden
   $shortcut.Save()
   ```

4. Sign out and back in (or just run it once now to test:

   ```powershell
   Start-Process 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe' `
                 -ArgumentList 'C:\audio-tools\sonar_sync.pyw'
   ```

The daemon writes to `C:\audio-tools\sonar_sync.log`. Tail it to verify:

```powershell
Get-Content 'C:\audio-tools\sonar_sync.log' -Wait -Tail 20
```

### Option B — Windows Task Scheduler (requires admin)

Recommended if you want the `Run with highest privileges` and `IgnoreNew`
(don't double-launch) semantics, or want the task to survive being removed
from the Startup folder by a cleanup tool.

Open **PowerShell as Administrator** (Win+X → Terminal (Admin)) and run:

```powershell
& 'C:\audio-tools\install_task.ps1'
```

That registers `\SonarSync` with:

| Setting | Value |
|---|---|
| Trigger | `LogonTrigger` (any user) |
| RunLevel | `HighestAvailable` |
| MultipleInstances | `IgnoreNew` |
| ExecutionTimeLimit | `PT0S` (no auto-stop; replaces the default 3-day cap) |
| Restart on failure | 3 retries, 1-minute interval |
| Start when available | true |

It also removes the Startup shortcut from Option A so you don't get two
daemons racing.

---

## Configuration

All knobs live near the top of `sonar_sync.pyw`:

| Constant | Default | Purpose |
|---|---|---|
| `POLL_INTERVAL_SECONDS` | `1.5` | How often to hit Sonar. Sub-second makes the daemon feel instant; 1.5 s is a good power / responsiveness compromise. |
| `TARGET_CHANNEL_ID` | `"media"` (overridable via `SONAR_SYNC_CHANNEL` env var) | Which `/classicRedirections` channel to track. |
| `CORE_PROPS_PATH` | `C:\ProgramData\SteelSeries\SteelSeries Engine 3\coreProps.json` | Where to find the Engine port. |
| `SOUNDVOLUMEVIEW_PATH` | `C:\audio-tools\SoundVolumeView.exe` | NirSoft CLI location. |
| `LOG_PATH` | `C:\audio-tools\sonar_sync.log` | Where logs go. |

The NirSoft `/SetDefault` value `1` (Multimedia) and `2` (Communications)
match Windows' "Default Device" and "Default Communication Device" in the
Sound control panel.

---

## Verifying it works

After deploying, run the smoke test:

```powershell
& 'C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe' 'C:\audio-tools\test_sonar_sync.py'
```

Expected output:

```
== sonar_sync smoke test ==
Engine  : https://127.0.0.1:NNNN
Sonar   : http://127.0.0.1:NNNN
Active  : {0.0.0.00000000}.{xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}
Calling apply_default_device() ...
Done in 0.4Xs
Windows default multimedia : <device name>
Windows default comms       : <device name>
OK
```

For a live test, with the daemon running, change Sonar's output in its UI
(or trigger whatever hotkey you have bound — CTRL+F12 by default in
SteelSeries GG, etc.). Within ~1.5 s the log should show:

```
INFO Active device changed: {old guid} -> {new guid}
INFO Set default type=1 device={new guid}
INFO Set default type=2 device={new guid}
```

If you press the hotkey and nothing appears in the log, Sonar's hotkey may
not be flipping the `/classicRedirections.media.deviceId` field. Compare
before/after snapshots of the API:

```powershell
& 'C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe' 'C:\audio-tools\snapshot.py'
```

Run it, press the hotkey, run it again. If the `media` row's GUID is
unchanged, the hotkey is changing a different field (most likely the
active Sonar VAD instead of the per-channel routing); see
[Known limitations](#known-limitations).

---

## Uninstall

### If you installed via Option A (Startup shortcut)

```powershell
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk"
# Stop the running daemon
Get-Process pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like '*Python*' } |
    Stop-Process -Force
# Remove deployed files (logs and SVV too)
Remove-Item 'C:\audio-tools' -Recurse -Force
```

### If you installed via Option B (Task Scheduler)

Open **PowerShell as Administrator**:

```powershell
& 'C:\audio-tools\uninstall_task.ps1' -KillRunning -RemoveTools
```

`-KillRunning` stops any running `pythonw.exe` that was launched from the
script. `-RemoveTools` deletes the entire `C:\audio-tools` folder.

---

## Troubleshooting

### "Sonar not in /subApps; scanning ports…"

SteelSeries GG occasionally starts Sonar as a child process that doesn't
register itself in the Engine's `/subApps` response. The daemon falls back
to `netstat` to find a listening port owned by `SteelSeriesSonar.exe`. The
fallback path is reliable but slower; if you see this log line every restart,
Sonar is racing the Engine at boot. Increasing the initial backoff in the
source can mask the race.

### "SoundVolumeView rc=1" / "device not found"

The `deviceId` from Sonar is the Windows endpoint GUID including its
`{0.0.0.00000000}.{...}` wrapper. SoundVolumeView accepts this form. If
Sonar ever ships a different shape, the daemon will log the failing
deviceId and keep polling.

### The daemon doesn't react when I press CTRL+F12

See [Verifying it works](#verifying-it-works). Most likely Sonar's hotkey
isn't changing `/classicRedirections`. The fix is to watch a different
endpoint or to additionally watch Windows' own "default render endpoint"
and reapply on any change there.

### "Access is denied" when creating the Task Scheduler entry

You're not running elevated. `install_task.ps1` checks for admin and
refuses to proceed if it isn't. Re-launch PowerShell via *Run as
administrator* (or use Option A — Startup shortcut — which doesn't need
admin).

### Multiple daemons fighting each other

If you ever see the device flicker between two states, you probably have
both Option A and Option B installed. Run `uninstall_task.ps1` and check
that the Startup shortcut isn't present, or vice versa.

---

## Known limitations

- **Windows default device is per-user.** The daemon writes to the current
  user's policy keys. If multiple Windows users sign into the same box, each
  one needs the daemon.
- **`/classicRedirections` is the configured channel routing, not the
  "currently playing through" device.** If Sonar ever introduces an
  active-VAD concept that's independent of per-channel routing, this daemon
  will need to watch that signal instead (probably via Windows' own
  `IAudioEndpointVolume` callback).
- **Polling, not events.** 1.5 s latency between Sonar's swap and Windows
  catching up. This is plenty for human-triggered swaps (a hotkey press
  takes longer than 1.5 s to act on anyway), but a programmatic test that
  flips faster than 1.5 s may see only the last state.
- **No streamer-mode support.** In streamer mode the channel mapping changes
  (`streaming` / `monitoring` sliders). For now the daemon targets classic
  mode; if you switch Sonar to streamer mode it'll just keep applying the
  last classic-mode device.
- **NirSoft SoundVolumeView is unsigned.** Windows SmartScreen may warn the
  first time. NirSoft is a long-standing reputable utility author; click
  *More info → Run anyway*.

---

## Development

The daemon is intentionally small (~250 lines, no external Python deps
beyond `requests`). The polling loop is the only stateful bit; everything
else is pure functions over the Sonar HTTP API.

To iterate:

```powershell
# Edit sonar_sync.pyw in D:\Repos\bberka\sonar-sync\
# Mirror to deployed location
Copy-Item 'D:\Repos\bberka\sonar-sync\sonar_sync.pyw' 'C:\audio-tools\sonar_sync.pyw' -Force
# Restart daemon
Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { (Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)").CommandLine -like '*sonar_sync*' } | Stop-Process -Force
Start-Process 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe' -ArgumentList 'C:\audio-tools\sonar_sync.pyw'
# Watch the log
Get-Content 'C:\audio-tools\sonar_sync.log' -Wait -Tail 30
```

There's a deliberate header in `sonar_sync.pyw` explaining the architecture
— read that first if you're changing the polling or discovery logic.

---

## License

MIT. NirSoft's SoundVolumeView is freeware and not redistributed here;
download it directly from NirSoft as part of the install step.