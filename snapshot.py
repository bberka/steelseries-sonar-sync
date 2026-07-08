"""snapshot.py - Print Sonar API state for before/after CTRL+F12 comparison."""
import requests
import time

URL = "http://127.0.0.1:65424"

def main():
    print(f"=== Snapshot at {time.strftime('%H:%M:%S')} ===\n")
    print("=== /classicRedirections (per-channel routing) ===")
    r = requests.get(f"{URL}/classicRedirections", timeout=1)
    for ch in r.json():
        if ch['id'] != 'mic':
            print(f"  {ch['id']:8s} -> {ch['deviceId']}  (running={ch.get('isRunning')})")
    print()
    print("=== /audioDevices (render endpoints) ===")
    r = requests.get(f"{URL}/audioDevices", timeout=1)
    for d in r.json():
        if d.get('dataFlow') == 'render':
            print(f"  {d['friendlyName'][:50]:50s}  role={d.get('role',''):10s}  id={d['id']}")
    print()
    print("=== /mode/ ===")
    r = requests.get(f"{URL}/mode/", timeout=1)
    print(f"  mode = {r.text!r}")

if __name__ == "__main__":
    main()