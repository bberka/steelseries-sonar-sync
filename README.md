# steelseries-sonar-sync

Keeps the Windows Default Playback Device pointed at whatever physical
endpoint SteelSeries Sonar is currently routing to, so the hardware
volume knob (and any other shortcut bound to the Windows default
endpoint) actually controls the speakers you're hearing.

## The problem

Sonar exposes four virtual audio devices (Gaming, Chat, Media,
Microphone) and routes each to a physical device on the box. Out of
the box, Windows' Default Playback Device is the **Sonar - Gaming**
VAD, so the keyboard's volume keys only adjust the Gaming channel.
Audio going through Media, Chat, etc. is invisible to the knob.

This daemon watches Sonar's `/classicRedirections` and, whenever the
configured channel's physical destination changes, sets Windows'
Default Multimedia and Default Communications devices to that
physical device via NirSoft's SoundVolumeView CLI. The knob now
controls the speakers regardless of which Sonar channel the audio
is on.

## ⚠ Ignore SteelSeries' "set as default" warning

When this daemon moves Windows' default away from a Sonar VAD,
SteelSeries GG surfaces a yellow warning that says roughly:

> Sonar devices should be set as your default audio devices.
> Set Sonar devices as your default audio devices in your Windows
> sound settings. *Click to auto set defaults*

**Don't click "auto set defaults"** — it undoes what the daemon
just did. Dismiss the warning (close it / click the X) and let the
daemon do its job. The daemon does not interact with SteelSeries'
UI; it only reads Sonar's read-only API and writes Windows' default
via NirSoft. Audio continues to work correctly through Sonar's
routing either way.

## Install

```powershell
# 1. Deploy files
New-Item -ItemType Directory -Path 'C:\audio-tools' -Force
Copy-Item -Path 'D:\Repos\bberka\steelseries-sonar-sync\*' `
          -Destination 'C:\audio-tools\' -Recurse -Force

# 2. NirSoft SoundVolumeView
Invoke-WebRequest 'https://www.nirsoft.net/utils/soundvolumeview-x64.zip' `
                  -OutFile "$env:TEMP\svv.zip"
Expand-Archive "$env:TEMP\svv.zip" -DestinationPath 'C:\audio-tools\' -Force
Remove-Item "$env:TEMP\svv.zip"

# 3. Python deps
& 'C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe' `
   -m pip install requests

# 4. Startup shortcut (no admin required)
$sc = (New-Object -ComObject WScript.Shell).CreateShortcut(
  "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk")
$sc.TargetPath       = 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe'
$sc.Arguments        = 'C:\audio-tools\sonar_sync.pyw'
$sc.WorkingDirectory = 'C:\audio-tools'
$sc.WindowStyle      = 7
$sc.Save()
```

Alternative to step 4 (Task Scheduler with `Run with highest
privileges`, `IgnoreNew`, no 3-day auto-stop): open PowerShell **as
Administrator** and run `& 'C:\audio-tools\install_task.ps1'`.

## Verify

Smoke test (one shot, prints state and forces a default change):

```powershell
& 'C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe' `
   'C:\audio-tools\test_sonar_sync.py'
```

Live test — change Sonar's routing in its UI (or press CTRL+F12).
Within ~1.5 s the log at `C:\audio-tools\sonar_sync.log` should show:

```
INFO Active device changed: {old guid} -> {new guid}
INFO Set default type=1 device={new guid}
INFO Set default type=2 device={new guid}
```

If nothing appears, the hotkey probably isn't changing
`/classicRedirections.media.deviceId`. Compare snapshots before and
after with `& '...python.exe' 'C:\audio-tools\snapshot.py'`.

## Uninstall

```powershell
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk"
Get-Process pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like '*Python*' } | Stop-Process -Force
Remove-Item 'C:\audio-tools' -Recurse -Force
```

If you installed via Task Scheduler instead, run
`& 'C:\audio-tools\uninstall_task.ps1' -KillRunning -RemoveTools`
from an **elevated** PowerShell.

## Configuration

Top of `sonar_sync.pyw`:

| Constant | Default | Purpose |
|---|---|---|
| `POLL_INTERVAL_SECONDS` | `1.5` | Polling cadence |
| `TARGET_CHANNEL_ID` | `"media"` (env: `SONAR_SYNC_CHANNEL`) | Channel to track |
| `CORE_PROPS_PATH` | `C:\ProgramData\SteelSeries\SteelSeries Engine 3\coreProps.json` | Where to find the Engine port |
| `SOUNDVOLUMEVIEW_PATH` | `C:\audio-tools\SoundVolumeView.exe` | NirSoft CLI |
| `LOG_PATH` | `C:\audio-tools\sonar_sync.log` | Log file |

## How it works (brief)

1. Read `coreProps.json` → Engine's `ggEncryptedAddress` → `https://<engine>/subApps` → Sonar's `webServerAddress` (fallback: `netstat` for `SteelSeriesSonar.exe` ports).
2. Every 1.5 s, `GET <sonar>/classicRedirections` and read the `media` channel's `deviceId` (a Windows endpoint GUID).
3. On change, run `SoundVolumeView.exe /SetDefault "{guid}" 1` (Multimedia) and `2` (Communications).
4. Log to file; never opens a console (runs under `pythonw.exe`).

## Known limitations

- **Per-user.** Writes the current user's audio policy keys; each Windows user on the box needs the daemon.
- **Polling, not events.** 1.5 s lag is fine for human swaps; faster programmatic flips may be missed.
- **Classic mode only.** Streamer mode (`streaming` / `monitoring` sliders) is not watched — the daemon keeps applying the last classic-mode device.
- **SteelSeries warning is unavoidable.** They will keep showing it as long as Windows' default isn't a Sonar VAD. Just don't click "auto set defaults".

## License

MIT. NirSoft's SoundVolumeView is freeware; download it directly
from NirSoft as part of the install step.