"""
sonar_sync.pyw
==============
Background daemon that re-points the Windows Default Playback Device at
whatever physical endpoint SteelSeries Sonar is currently routing to, so the
hardware volume knob (and any other shortcut bound to the Windows default
endpoint) controls the device the user is actually hearing.

Why this matters
----------------
SteelSeries Sonar exposes four virtual audio devices (VADs) -- Sonar - Gaming,
Sonar - Chat, Sonar - Media, Sonar - Microphone -- and routes each of them
internally to one of the physical devices on the box (headset, Bluetooth
speaker, laptop speakers, ...). Out of the box, Windows' Default Playback
Device is "Sonar - Gaming", so the keyboard's volume keys only adjust the
Gaming channel's volume. They do not adjust the speakers the user is hearing
when listening to anything routed through a different Sonar channel.

This daemon fixes that: it watches Sonar's per-channel routing and, whenever
the watched channel's physical destination changes, it sets Windows' Default
Multimedia + Default Communications devices to that physical device via
NirSoft SoundVolumeView. The hardware knob now turns the speakers up and
down regardless of which Sonar channel the audio is on.

Side effect: SteelSeries GG will surface a yellow "Set Sonar devices as your
default audio devices" warning every time Windows' default is moved away
from a Sonar VAD. That warning has a "Click to auto set defaults" button
which would undo what the daemon just did; ignore it. The daemon does not
interact with that UI -- it only reads Sonar's read-only API and writes
Windows' default via NirSoft.

Operation
---------
1. Reads `C:\\ProgramData\\SteelSeries\\SteelSeries Engine 3\\coreProps.json`
   to learn the local Engine HTTPS endpoint (`ggEncryptedAddress`).
2. Asks the Engine for `/subApps` and reads the Sonar sub-app's advertised
   `webServerAddress` (Sonar's local HTTP API). If the Sonar entry is not
   advertised (some GG builds), it falls back to scanning the listening
   TCP ports of `SteelSeriesSonar.exe` via `netstat`.
3. Polls `GET /classicRedirections` every 1.5 s. The endpoint returns one
   record per Sonar channel (`game`, `chat`, `media`, `aux`) with the
   currently active physical `deviceId` (a Windows audio endpoint GUID).
4. When the target channel's `deviceId` changes from the previous cycle, it
   invokes NirSoft's `SoundVolumeView.exe /SetDefault <guid> 1` and
   `/SetDefault <guid> 2` to update the Windows Default Multimedia and
   Default Communications devices respectively.

The target channel defaults to `media`, which is Sonar's primary output in
classic mode and the closest analogue to a "master" / "system" channel. This
can be overridden with the `SONAR_SYNC_CHANNEL` environment variable.

Runs headless under `pythonw.exe` (no console). All logs go to
`C:\\audio-tools\\sonar_sync.log`.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


# --- Configuration -----------------------------------------------------------

POLL_INTERVAL_SECONDS = 1.5
CORE_PROPS_PATH = Path(r"C:\ProgramData\SteelSeries\SteelSeries Engine 3\coreProps.json")
SOUNDVOLUMEVIEW_PATH = Path(r"C:\audio-tools\SoundVolumeView.exe")
LOG_PATH = Path(r"C:\audio-tools\sonar_sync.log")

# Sonar channel id whose deviceId should drive the Windows Default Playback.
# In Classic mode the available ids are: game, chat, media, aux. "media" is the
# closest match to a master/system output. Override with SONAR_SYNC_CHANNEL.
TARGET_CHANNEL_ID = os.environ.get("SONAR_SYNC_CHANNEL", "media")

REQUEST_TIMEOUT_SECONDS = 1.0      # HTTP timeout; small to keep cadence tight
NETSTAT_TIMEOUT_SECONDS = 3.0
SVV_TIMEOUT_SECONDS = 10.0

INITIAL_BACKOFF_SECONDS = 2.0
MAX_BACKOFF_SECONDS = 30.0


# --- Logging -----------------------------------------------------------------

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, mode="a", encoding="utf-8")],
)
log = logging.getLogger("sonar_sync")


# --- Sonar discovery ---------------------------------------------------------

def read_engine_address() -> str:
    """Parse coreProps.json and return the Engine HTTPS base URL.

    Prefers `ggEncryptedAddress` (Engine) because the Sonar webServerAddress
    is fetched from the Engine's /subApps endpoint. Falls back to the plain
    `address` key if the encrypted one is missing.
    """
    with open(CORE_PROPS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    addr = data.get("ggEncryptedAddress") or data.get("encryptedAddress") or data.get("address")
    if not addr:
        raise RuntimeError("coreProps.json missing ggEncryptedAddress / encryptedAddress / address")
    return f"https://{addr}"


def discover_sonar_address(engine_url: str) -> str:
    """Discover Sonar's HTTP endpoint.

    Primary: Engine /subApps returns Sonar's advertised webServerAddress.
    Fallback: parse netstat to find a listening port owned by
              SteelSeriesSonar.exe (some GG builds omit sonar from /subApps).
    """
    try:
        r = requests.get(
            f"{engine_url}/subApps",
            verify=False,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        r.raise_for_status()
        sonar_meta = (
            r.json()
            .get("subApps", {})
            .get("sonar", {})
            .get("metadata", {})
        )
        addr = sonar_meta.get("webServerAddress")
        if addr:
            log.info("Sonar address from /subApps: %s", addr)
            return addr
    except Exception as e:
        log.warning("Engine /subApps lookup failed: %s", e)

    log.info("Sonar missing from /subApps; scanning SteelSeriesSonar.exe ports")
    addr = _scan_sonar_listening_port()
    log.info("Sonar address from netstat scan: %s", addr)
    return addr


def _scan_sonar_listening_port() -> str:
    """Pick a listening TCP port owned by SteelSeriesSonar.exe."""
    try:
        netstat_out = subprocess.check_output(
            ["netstat", "-ano", "-p", "TCP"],
            text=True,
            timeout=NETSTAT_TIMEOUT_SECONDS,
            errors="replace",
        )
    except Exception as e:
        raise RuntimeError(f"netstat failed: {e}")

    # Parse only LISTENING rows that bind a concrete local port.
    listening_by_pid: dict[str, list[int]] = {}
    listening_re = re.compile(
        r"^\s*(?:TCP)\s+([\d.:\[\]]+):(\d+)\s+[\d.:\[\]]+:\d+\s+LISTENING\s+(\d+)\s*$"
    )
    for line in netstat_out.splitlines():
        m = listening_re.match(line)
        if not m:
            continue
        local_addr, local_port, pid = m.group(1), int(m.group(2)), m.group(3)
        if local_addr.startswith("127.") or local_addr in ("0.0.0.0", "[::]", "[::1]"):
            listening_by_pid.setdefault(pid, []).append(local_port)

    try:
        tl_out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq SteelSeriesSonar.exe", "/NH", "/FO", "CSV"],
            text=True,
            timeout=NETSTAT_TIMEOUT_SECONDS,
            errors="replace",
        )
    except Exception as e:
        raise RuntimeError(f"tasklist failed: {e}")

    sonar_pids: list[str] = []
    for line in tl_out.splitlines():
        if "SteelSeriesSonar.exe" in line:
            # CSV format: "Image Name","PID","Session Name","Session#","Mem Usage"
            parts = [c.strip().strip('"') for c in line.split(",")]
            if len(parts) >= 2 and parts[1].isdigit():
                sonar_pids.append(parts[1])

    if not sonar_pids:
        raise RuntimeError("SteelSeriesSonar.exe is not running")

    candidates: list[int] = []
    for pid in sonar_pids:
        candidates.extend(listening_by_pid.get(pid, []))

    if not candidates:
        raise RuntimeError("No listening TCP ports found for SteelSeriesSonar.exe")

    # Prefer the lowest port (the HTTP API is on a lower numbered port than
    # the ephemeral connection ports Sonar also opens).
    port = sorted(candidates)[0]
    return f"http://127.0.0.1:{port}"


# --- Sonar queries -----------------------------------------------------------

def get_active_device_id(sonar_url: str) -> Optional[str]:
    """Return the deviceId currently mapped to the target Sonar channel.

    /classicRedirections returns:
        [{"id": "aux",    "deviceId": "{...}", "isRunning": true},
         {"id": "chat",   ...},
         {"id": "game",   ...},
         {"id": "media",  ...}]
    The deviceId is a Windows audio endpoint GUID, e.g.
    `{0.0.0.00000000}.{40eba9b6-ffb1-4ec6-86bf-db2f9ed43464}`.
    """
    r = requests.get(
        f"{sonar_url}/classicRedirections",
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    r.raise_for_status()
    rows = r.json()

    target = next((ch for ch in rows if ch.get("id") == TARGET_CHANNEL_ID), None)
    if target and target.get("deviceId") and target.get("isRunning"):
        return target["deviceId"]

    # If the target channel is paused / not running, fall back to whatever
    # channel has a deviceId so the Windows default still reflects an active
    # hardware route rather than staying stuck on a previous one.
    fallback = next(
        (ch["deviceId"] for ch in rows if ch.get("deviceId")),
        None,
    )
    if fallback and not target:
        log.info(
            "Target channel %r not present; using fallback device %s",
            TARGET_CHANNEL_ID, fallback,
        )
    return fallback


# --- Windows default switching ----------------------------------------------

def apply_default_device(device_id: str) -> None:
    """Use SoundVolumeView.exe to set the Windows Default Playback Device.

    NirSoft /SetDefault values:
        0 = Console, 1 = Multimedia, 2 = Communications, "all" = all three.

    We set Multimedia and Communications separately per the user spec.
    """
    if not SOUNDVOLUMEVIEW_PATH.exists():
        log.error("SoundVolumeView.exe missing at %s", SOUNDVOLUMEVIEW_PATH)
        return

    for default_type in (1, 2):
        cmd = [
            str(SOUNDVOLUMEVIEW_PATH),
            "/SetDefault", device_id, str(default_type),
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=SVV_TIMEOUT_SECONDS,
            )
            if res.returncode == 0:
                log.info("Set default type=%s device=%s", default_type, device_id)
            else:
                log.warning(
                    "SoundVolumeView rc=%s err=%r device=%s",
                    res.returncode,
                    (res.stderr or res.stdout or "").strip()[:200],
                    device_id,
                )
        except subprocess.TimeoutExpired:
            log.warning("SoundVolumeView timed out for type=%s device=%s", default_type, device_id)
        except Exception as e:
            log.warning("SoundVolumeView exec failed for type=%s: %s", default_type, e)


# --- Main loop ---------------------------------------------------------------

def wait_for_sonar() -> str:
    """Block until Sonar is reachable; return its base URL."""
    backoff = INITIAL_BACKOFF_SECONDS
    engine_url: Optional[str] = None
    while True:
        try:
            if engine_url is None:
                engine_url = read_engine_address()
            return discover_sonar_address(engine_url)
        except Exception as e:
            log.warning("Sonar not ready (%s); sleeping %.1fs", e, backoff)
            time.sleep(backoff)
            backoff = min(MAX_BACKOFF_SECONDS, backoff * 1.5)


def main() -> int:
    log.info("=== sonar_sync starting (pid=%s, py=%s) ===", os.getpid(), sys.version.split()[0])
    log.info(
        "Config: poll=%.2fs channel=%s svv=%s log=%s",
        POLL_INTERVAL_SECONDS, TARGET_CHANNEL_ID, SOUNDVOLUMEVIEW_PATH, LOG_PATH,
    )

    sonar_url = wait_for_sonar()
    log.info("Connected to Sonar at %s", sonar_url)

    last_device: Optional[str] = None
    backoff = INITIAL_BACKOFF_SECONDS

    while True:
        try:
            device = get_active_device_id(sonar_url)
            if device and device != last_device:
                log.info("Active device changed: %s -> %s", last_device, device)
                apply_default_device(device)
                last_device = device
            elif device is None and last_device is not None:
                log.warning("Sonar returned no deviceId; keeping last=%s", last_device)
            backoff = INITIAL_BACKOFF_SECONDS  # reset after a successful poll
        except requests.RequestException as e:
            log.warning("Sonar HTTP error (%s); reconnecting in %.1fs", e, backoff)
            time.sleep(backoff)
            backoff = min(MAX_BACKOFF_SECONDS, backoff * 1.5)
            try:
                sonar_url = wait_for_sonar()
                log.info("Reconnected to Sonar at %s", sonar_url)
            except KeyboardInterrupt:
                raise
            except Exception as e2:
                log.warning("Reconnect attempt failed: %s", e2)
            continue
        except Exception:
            log.exception("Unexpected error in poll loop")
        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log.info("sonar_sync stopped by user")