# INTEGRATION_NOTE — "CDP Scan" button in the RoadRecon Android APK

**Status: blueprint only.** The APK integration is deliberately NOT done here —
a separate subagent owns `roadtools-apk/`. This note tells that workstream
exactly what to touch and how to call the scanner logic from Chaquopy Python.

The good news: `scan_cdp.py` is **stdlib-only** (socket + urllib +
concurrent.futures, all pure Python) and imports one sibling module
(`cdp_common.py`), also stdlib-only for the HTTP parts. That means the scanner
can be bundled into the APK as plain Chaquopy Python with **zero extra pip
dependencies**. The *injector* (`remote_inject.py`) additionally needs
`websocket-client` + `roadlib` — see the trade-off discussion below.

---

## 1. Files to add to the APK project

| New file (in `roadtools-apk/app/src/main/python/`) | Origin |
|---|---|
| `cdp_scan.py` | Copy of `roadtx-cdp/scan_cdp.py` minus the `argparse` CLI — expose a `scan(...)` function instead (see §3). |
| `cdp_common.py` | Copy from `roadtx-cdp/` (only the HTTP/JSON helpers are used by the scanner: `cdp_version`, `cdp_targets`, `is_cdp_version`; the websocket/roadlib parts are inert without those deps but harmless). |

Alternatively keep the files verbatim and shell out to them with
`Python.getModule(...)` — but a function-level API is cleaner for a UI button
(no argv plumbing, no subprocess on Android).

## 2. Files to touch in the existing APK

- `app/src/main/python/roadrecon_runner.py` — add a `scan_cdp(subnet, ports,
  timeout)` wrapper that runs the scan on a background thread and returns
  results (the file already follows the "call library functions directly, no
  argparse" pattern, so this fits).
- `app/src/main/java/com/roadrecon/app/MainActivity.java` — add the "CDP Scan"
  button + result list UI, and call the Python module on a worker thread
  (Chaquopy: `Python.getInstance().getModule("roadrecon_runner")` →
  `callAttr("scan_cdp", subnet, ports, timeout)`). Do **not** block the UI
  thread — a /24 × 9-port scan takes seconds.
- `app/src/main/res/layout/*.xml` — the button + a `RecyclerView`/`ListView`
  for results (see UI sketch below).
- `app/build.gradle` — nothing needed for the scan (stdlib only). If the
  inject-on-phone path is added later, add `pip` deps there (see §5).

## 3. Scanner API to expose (no CLI)

The current `scan_cdp.py` is a CLI; the APK wants a callable. Suggested
refactor of the copy inside the APK:

```python
# cdp_scan.py (APK copy) — public entry point
def scan(subnet="192.168.1.0/24", ports="9222,9223,9224,9225,9226,9227,9228,9229,9333",
         timeout=0.5, check_host=None, workers=64):
    """Returns list of dicts:
       [{host, port, browser, protocol_version, webSocketDebuggerUrl,
         target_count, first_target: {id, title, url, webSocketDebuggerUrl}}, ...]"""
    # identical probe()/ThreadPoolExecutor logic as scan_cdp.py,
    # but with results returned instead of printed; progress via callback/log
```

Notes:
- Cap `workers` at ~64 on phones (256 threads is heavy for a mobile CPU; the
  per-host timeout dominates anyway).
- Default subnet: make it editable in the UI, default to the phone's current
  Wi-Fi subnet (derive from `WifiManager` connection info, or just default to
  `192.168.1.0/24` and let the user type e.g. `10.0.0.0/24`).
- Ports are Android-friendly: same defaults (9222-9229, 9333).
- `check_host` maps to the single-host mode (used when the user taps a result
  row and re-scans just that host to refresh targets).

## 4. UI sketch

```
┌─────────────────────────────────┐
│ RoadRecon                       │  ← MainActivity
│                                 │
│  [ Get PRT ]  [ Export PRT ]    │  ← existing PRT buttons (other workstream)
│                                 │
│  ── CDP Scan ────────────────── │
│  Subnet: [192.168.1.0/24    ]   │
│  Ports:  [9222,9223,…,9333  ]   │
│  [ 🔍 Scan LAN ]               │  ← new button
│                                 │
│  ● 192.168.1.50:9222            │  ← result rows (tap = actions)
│    Chrome/136.0.0.0 · 5 tabs    │
│    "My Apps"                    │
│  ○ 192.168.1.62:9222            │
│    Edg/103.0.1264.71 · 2 tabs   │
│    "Inbox"                      │
│                                 │
│  [Status: 2 endpoints found]    │
└─────────────────────────────────┘
```

Tap-on-row action sheet (the natural place for the PRT flow the sibling
workstream is adding):

```
┌─────────────────────────────┐
│ 192.168.1.50:9222           │
│  ● Check session (CDP)      │  → remote_inject --check-only logic
│  ● Inject PRT (header)      │  → remote_inject header mode, PRT from this app
│  ● Inject PRT (cookie)      │  → remote_inject cookie mode (experimental)
│  ● Copy CDP endpoint        │  → clipboard "192.168.1.50:9222" (use on a PC)
│  ○ Cancel                   │
└─────────────────────────────┘
```

## 5. Inject-on-phone: trade-offs (decide later)

The scanner is dependency-free, but running the **injector on the phone** needs:

- `websocket-client` — pure Python, has Android wheels? (verify: it is pure
  Python, so Chaquopy can usually bundle it; add under `chaquopy { pip { install
  "websocket-client; python_version>='3.7'" } }` in `app/build.gradle`).
- `roadlib` — pulls in `requests`, `cryptography`, `pyjwt`, `adal`… `requests`
  + `cryptography` ship Android wheels via Chaquopy, so this *may* work, but it
  grows the APK notably and needs testing.

**Recommended split for v1:** phone does **scan + check-only** (stdlib only,
tiny), and the actual injection runs on a PC/laptop on the same Wi-Fi
(`remote_inject.py --target <host>:<port> --prt-json '<JSON from the app>'`).
The "Copy CDP endpoint" row action supports exactly this workflow. The app's
"Export PRT / Copy JSON" button (sibling workstream) produces the
`--prt-json` input — the two features compose perfectly.

If phone-side injection is wanted later, add the pip deps and reuse
`remote_inject.py`'s `run()` with a `--target` filled from the tapped row; the
CDP/websocket logic in `cdp_common.py` is already device-agnostic.

## 6. Security reminders for the APK implementation

- The scan + inject capability is exactly what an attacker would want — gate
  the screen behind the existing app unlock/pin if present, and log every scan
  and injection (the app already has `LogBridge`).
- PRT stays on-device (`PRT_FILE` in `roadrecon_runner.py` is already
  `$HOME/roadtx.prt`); never send it to the scanned machines — the injector
  mints cookies locally and only sends the short-lived cookie/header.
- Remote debugging exposes full browser control; only scan/inject networks the
  user owns.

## 7. Testing checklist (when implementing)

1. Bundle `cdp_scan.py` + `cdp_common.py`; call `scan("127.0.0.1/32", "9222")`
   from a unit test (emulator/device with a desktop Chrome on the same Wi-Fi
   running `--remote-debugging-port=9222 --remote-debugging-address=0.0.0.0`).
2. Verify result dicts map cleanly to the RecyclerView rows (title may be empty
   → show "(untitled)").
3. Verify `--check-host` single-port refresh on row tap.
4. If inject-on-phone is included: run `remote_inject.py --check-only`
   equivalent against the desktop Chrome from the device; then a cookie-mode
   injection with a mock PRT; never test with a real PRT until the full
   authorized-use review is done.
