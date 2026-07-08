"""
sonar_monitor.py - Verbose Sonar API monitor for debugging.
Polls /classicRedirections every 0.5s and prints the full response.
Useful for verifying what CTRL+F12 (or any Sonar-side swap) actually changes.
"""
import requests
import time
import sys

URL = "http://127.0.0.1:65424"  # will be auto-discovered if unreachable

def discover():
    try:
        engine = requests.get("https://127.0.0.1:6327/subApps", verify=False, timeout=1).json()
        return engine["subApps"]["sonar"]["metadata"]["webServerAddress"]
    except Exception as e:
        print(f"[!] Could not discover Sonar: {e}", file=sys.stderr)
        return URL

def main():
    url = discover()
    print(f"[*] Monitoring {url}/classicRedirections every 0.5s. Ctrl+C to stop.\n")
    last = None
    while True:
        try:
            r = requests.get(f"{url}/classicRedirections", timeout=1)
            data = r.json()
            if data != last:
                print(f"[{time.strftime('%H:%M:%S')}] CHANGE:")
                for ch in data:
                    print(f"    {ch['id']:8s} -> {ch['deviceId']}  (running={ch.get('isRunning')})")
                print()
                last = data
        except Exception as e:
            print(f"[!] poll error: {e}")
        time.sleep(0.5)

if __name__ == "__main__":
    main()