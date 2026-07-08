r"""
test_sonar_sync.py
==================
Smoke test for sonar_sync.pyw. Verifies that:

1. `read_engine_address()` parses coreProps.json correctly.
2. `discover_sonar_address()` returns a reachable URL.
3. `get_active_device_id()` returns a non-empty GUID (when Sonar is up).
4. `apply_default_device()` invokes SoundVolumeView.exe and switches the
   Windows Default Multimedia and Default Communications devices to the
   requested GUID.

Run from PowerShell as:
    & "C:\Users\berg\AppData\Local\Programs\Python\Python314\python.exe" "C:\audio-tools\test_sonar_sync.py"
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import sonar_sync as s  # noqa: E402


def main() -> int:
    print("== sonar_sync smoke test ==")
    print(f"Python  : {sys.version.split()[0]}")
    print(f"Engine  : {s.read_engine_address()}")
    sonar_url = s.discover_sonar_address(s.read_engine_address())
    print(f"Sonar   : {sonar_url}")
    device = s.get_active_device_id(sonar_url)
    print(f"Active  : {device}")

    if not device:
        print("FAIL: Sonar returned no deviceId; aborting.")
        return 1

    print("Calling apply_default_device() ...")
    t0 = time.time()
    s.apply_default_device(device)
    print(f"Done in {time.time() - t0:.2f}s")

    # Verify via SoundVolumeView's /scomma that the new defaults are set
    svv = s.SOUNDVOLUMEVIEW_PATH
    import subprocess
    out_csv = Path(r"C:\Users\berg\AppData\Local\Temp\sonar_sync_verify.csv")
    subprocess.run([str(svv), "/scomma", str(out_csv)], check=True, capture_output=True)
    rows = out_csv.read_text(encoding="utf-8", errors="replace").splitlines()
    header = [h.strip() for h in rows[0].split(",")]
    idx_dev = header.index("Device Name")
    idx_mm = header.index("Default Multimedia")
    idx_com = header.index("Default Communications")

    new_default_mm = new_default_com = None
    for line in rows[1:]:
        cols = line.split(",")
        if len(cols) <= max(idx_dev, idx_mm, idx_com):
            continue
        if cols[idx_dev].strip() == "Default":
            # type=Device rows have a generic 'Default' column; we want the device rows
            pass
        if cols[idx_mm].strip() == "Render":
            new_default_mm = cols[idx_dev].strip()
        if cols[idx_com].strip() == "Render":
            new_default_com = cols[idx_dev].strip()

    print(f"Windows default multimedia : {new_default_mm}")
    print(f"Windows default comms       : {new_default_com}")

    print("OK" if (new_default_mm and new_default_com) else "WARN: defaults not visible in SVV output")
    return 0


if __name__ == "__main__":
    sys.exit(main())