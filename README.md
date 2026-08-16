# RoadRecon for PC (`roadrecon-py`)

A standalone PC CLI that mirrors **every feature** of the RoadRecon Android app —
a single tool for Azure AD recon + PRT workflows. It reuses the exact Python
logic that is bundled into the APK (`roadrecon_runner.py`, `dummy_data.py`) and
the `roadtx-cdp` kit (`scan_cdp.py`, `remote_inject.py`, `cdp_inject.py`,
`cdp_common.py`), with the Android `LogBridge` output coupling replaced by a
plain console printer and all file paths made configurable.

```
┌────────────────────────────────────────────────────────────┐
│  RoadRecon Android app          roadrecon.py (this tool)   │
│  ─────────────────────────      ────────────────────────   │
│  1. Auth (device code)     ⇄    auth                       │
│  2. Gather                 ⇄    gather                     │
│  3. Start GUI              ⇄    gui                        │
│  4. Get PRT (deviceless)   ⇄    get-prt                    │
│  5. Export PRT (QR)        ⇄    export-prt                 │
│  6. Import PRT             ⇄    import-prt                 │
│  7. CDP LAN scan           ⇄    scan-cdp                   │
│  8. Inject PRT (CDP)       ⇄    inject                     │
│  (dev) Dummy data          ⇄    dummy                      │
└────────────────────────────────────────────────────────────┘
```

**Authorized use only** — only run `auth`/`gather`/`inject` against tenants and
machines you own or operate.

---

## Install

Requires Python 3.9+ (tested on 3.12).

```bash
cd roadrecon-py
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

`roadtools` pulls in `roadlib` (auth + PRT crypto + DB schema), `roadrecon`
(gather + Flask GUI) and `roadtx`. `scan-cdp` needs no third-party deps;
`pyperclip` is optional (device-code copy-to-clipboard falls back gracefully).

Windows convenience wrapper:

```bat
roadrecon.bat --help
roadrecon.bat gather
```

Global flags (accepted before or after the subcommand):

```
--db PATH   SQLite database path   (default: ./roadrecon.db)
--prt PATH  PRT file path          (default: ./roadtx.prt)
```

---

## Usage

### `auth` — device-code login (app button 1)

```bash
roadrecon.py auth
roadrecon.py auth --db C:\recon\roadrecon.db
```

Prints the Microsoft device-login URL + code, copies the code to the clipboard
(if `pyperclip` is installed), opens your default browser, then waits for
approval. Tokens are saved to `.roadtools_auth` (next to the DB). Required
before `gather`.

### `gather` — dump Azure AD data (app button 2)

```bash
roadrecon.py auth          # once, to get tokens
roadrecon.py gather        # writes ./roadrecon.db (SQLite)
```

Dumps users/groups/devices/apps/roles/policies/etc. into `roadrecon.db` using
roadrecon's own gather engine. Add `--db PATH` to write elsewhere.

### `gui` — start the recon web UI (app button 3)

```bash
roadrecon.py dummy         # optional: fake data, no network
roadrecon.py gui           # http://127.0.0.1:5000 — Ctrl+C to stop
```

Requires an existing database (`gather` or `dummy`). Serves the same Flask GUI
the Android app runs, bound to 127.0.0.1.

### `get-prt` — deviceless PRT (app button 4)

```bash
roadrecon.py get-prt
```

Generates a self-signed device cert (`device.pem`/`device.key`, kept for reuse),
does a device-code login with the WAM broker client, then exchanges the refresh
token for a **deviceless PRT** bound to that device key. Result is saved as
`roadtx.prt` — the same format `roadtx prt` produces on Windows.

### `export-prt` — PRT → QR/JSON (app button 5)

```bash
roadrecon.py export-prt                          # terminal QR + JSON
roadrecon.py export-prt --output prt_qr.png      # also save a scannable PNG
roadrecon.py export-prt --no-qr --no-json        # nothing (pointless) — see flags
roadrecon.py export-prt --output prt.png --no-gui --scale 12
```

Renders `roadtx.prt` as a QR code in the terminal (segno block characters) and
prints the JSON. `--output PATH` additionally saves a PNG (opened in your
viewer unless `--no-gui`). Scan the QR with the RoadRecon Android app
(**Import PRT**) or copy the JSON — both carry the exact same payload.

### `import-prt` — PRT from file/stdin (app button 6)

```bash
roadrecon.py import-prt prt_from_windows.json    # from a file
roadrecon.py import-prt < prt_from_windows.json  # or stdin
roadrecon.py import-prt                          # interactive paste, Ctrl+D / Ctrl+Z
```

Validates the payload (must contain `refresh_token` + hex `session_key`),
writes it to `roadtx.prt` and marks it as imported. This is the **reverse flow**
(Windows → PC): export the PRT as JSON/QR on Windows, get it onto this machine,
import it, then use `inject` or the Android app.

### `scan-cdp` — find Chrome/Edge on the LAN (app button 7)

```bash
roadrecon.py scan-cdp                                # scan 192.168.1.0/24
roadrecon.py scan-cdp --subnet 10.0.0.0/24 --json    # JSON output
roadrecon.py scan-cdp --check-host 192.168.1.50      # one host, all ports
roadrecon.py scan-cdp --check-host 127.0.0.1:9222    # one host, one port
```

Finds machines already running Chrome/Edge with
`--remote-debugging-port=9222 --remote-debugging-address=0.0.0.0` (add
`--remote-allow-origins=*` on Chrome >= 111 so the injector's websocket is
accepted). Reuses the roadtx-cdp scanner (`scan_cdp.py`): TCP probe →
`/json/version` CDP check → target list. Exit code 0 = at least one endpoint
found, 1 = none/error, 2 = usage error.

### `inject` — inject a PRT session into Chrome/Edge (app button 8)

Attach to an **already-running** browser (local or remote, e.g. one found by
`scan-cdp`):

```bash
roadrecon.py inject --target 127.0.0.1:9222          # local Chrome
roadrecon.py inject --target 192.168.1.50:9222       # remote Chrome on the LAN
roadrecon.py inject --target 192.168.1.50:9222 --prt-json '{"refresh_token":"...","session_key":"..."}'
roadrecon.py inject --target 192.168.1.50:9222 --check-only   # is it signed in?
```

Or **launch a dedicated local Chrome** (own profile) and inject into it:

```bash
roadrecon.py inject --launch --user-data-dir C:\recon\chrome-profile
roadrecon.py inject --launch --user-data-dir /tmp/roadrecon-profile --keep-open
```

Mechanism (shared with the roadtx-cdp kit): mode `header` (default) mints a
KDF v2 PRT cookie and injects it as the `x-ms-RefreshTokenCredential` header on
every `login.microsoftonline.com` authorize/login request, then navigates a tab
to the target URL — Azure AD validates the PRT and plants persistent
ESTSAUTH/ESTSAUTHPERSISTENT cookies into the profile. Mode `cookie` plants one
PRT cookie via `Network.setCookie` (valid ~5 minutes, experimental fallback).

Remote etiquette: existing tabs are never closed; only tabs the tool created
itself are closed (unless `--keep-open`). `Browser.close` is never called on a
remote browser.

### `dummy` — fake tenant data (dev/test)

```bash
roadrecon.py dummy
```

Backs up any existing `roadrecon.db` to `roadrecon.db.bak`, then creates a
fresh database with ~25 fabricated HK-style users, groups, devices, apps,
policies etc. using roadrecon's own schema — **no Microsoft endpoints are
contacted**. For trying the GUI without real credentials.

### `status` — where things live

```bash
roadrecon.py status
```

---

## Bidirectional workflow (PC ↔ phone)

Both machines can hold the same Azure AD session and pass it back and forth.
`roadtx.prt` is the interchange format (JSON: `refresh_token` + `session_key`).

**PC → phone (share your Windows/PC session with the app):**

1. On the PC that owns the session: `roadrecon.py export-prt --output qr.png`
   (or `export-prt` and copy the printed JSON).
2. Scan the QR / paste the JSON into the Android app's **Import PRT**.
3. The app now holds the same session — use it with the app's CDP scan/inject,
   or `roadrecon.py scan-cdp` + `roadrecon.py inject` on the PC.

**Phone → PC (bring a session obtained on the phone to the PC):**

1. In the Android app: **Get PRT** (deviceless flow) → **Export PRT** →
   Copy JSON (or scan its QR with any reader to get the JSON).
2. On the PC: `roadrecon.py import-prt < prt.json` (or paste).
3. Inject it: `roadrecon.py scan-cdp` to find a target, then
   `roadrecon.py inject --target HOST:PORT` (or `--launch` a local Chrome).

**Full recon flow (PC only):**

```bash
roadrecon.py auth
roadrecon.py gather
roadrecon.py gui          # browse the recon data at http://127.0.0.1:5000
roadrecon.py get-prt      # obtain a PRT for session sharing / injection
```

---

## Security notes

- **Authorized use only.** `gather` reads tenant-wide directory data; `inject`
  plants a full Azure AD session into a browser profile. Only run these against
  tenants and machines you own or are explicitly authorized to test.
- `roadtx.prt` is a **primary refresh token** — the credential that lets a
  device authenticate as the user without a password. Treat it like a password:
  keep it private, never commit it to git, delete it when no longer needed.
  Anyone with the PRT JSON + the matching session key can impersonate the
  session. QR transfer is convenient but shoulder-surfable — prefer JSON over
  an encrypted channel when possible.
- `.roadtools_auth` holds refresh tokens in plaintext JSON. Protect the file
  (chmod 600 / NTFS ACLs) and the directory it lives in.
- `roadrecon.db` contains the full directory dump (users, group memberships,
  role assignments, device ownership). Restrict access to it.
- The device cert/key pair (`device.pem`/`device.key`) generated by `get-prt`
  is unregistered but is part of the PRT proof-of-possession — keep it with the
  PRT it was minted for. The PRT stops working if the key is lost.
- The GUI server binds to `127.0.0.1` only — do not expose it on a network.
- CDP remote debugging is a powerful attack surface: only enable
  `--remote-debugging-port` on machines you control, and only scan/inject
  endpoints you own. An open CDP port lets anyone drive the browser.
- `dummy` creates fake data only — it never contacts Microsoft and is safe to
  run anywhere.

---

## What needs live testing (not covered by the automated tests)

These commands intentionally never contacted real Microsoft endpoints during
development; their `--help`/argument-validation paths are tested, but the live
flows need a real tenant/credentials:

| Command      | What to verify live                                              |
|--------------|------------------------------------------------------------------|
| `auth`       | device-code URL/code printing, clipboard copy, browser open, token save |
| `gather`     | full dump against a real tenant with consented app permissions    |
| `get-prt`    | deviceless PRT exchange (broker client) + `roadtx.prt` output     |
| `inject`     | PRT cookie minting + ESTSAUTH planting in a real Chrome profile   |
| `gui`        | page rendering against a real (or dummy) DB                      |

Everything else (`export-prt`, `import-prt`, `scan-cdp`, `dummy`, `status`,
`--help`) is exercised by the automated test suite shipped in this repo's
development (see the test report).

---

## Files

```
roadrecon.py         main CLI (this tool)
roadrecon_runner.py  shared app logic, adapted from the APK (LogBridge → console)
dummy_data.py        fake tenant data generator (copied from the APK, unmodified)
cdp_common.py        CDP client + PRT cookie minting (from roadtx-cdp)
scan_cdp.py          LAN CDP scanner (from roadtx-cdp)
remote_inject.py     remote CDP injection (from roadtx-cdp)
cdp_inject.py        local Chrome launch + injection (from roadtx-cdp)
export_prt_qr.py     PRT → QR PNG/JSON (from roadtx-cdp)
requirements.txt     pip dependencies
roadrecon.bat        Windows wrapper
README.md            this file
```

The APK project files (`roadtools-apk/`) are **not** modified by this package —
the shared modules are copies.

---

## Credits & Acknowledgements

This project builds on the excellent open-source work of the Azure AD research
community. Without the following projects this tool would not exist:

- **[ROADtools](https://github.com/dirkjanm/ROADtools)** by **Dirk-jan Mollema**
  (`roadlib`, `roadrecon`, `roadtx`) — the core library that powers `auth`,
  `gather`, `gui`, and all PRT crypto/flow handling. MIT licensed.
- The **RoadRecon Android app** concept and shared Python logic
  (`roadrecon_runner.py`, `dummy_data.py`) — originally bundled into the APK
  via Chaquopy, adapted here for PC as a standalone CLI.
- The **roadtx-cdp** injection kit (`cdp_inject.py`, `remote_inject.py`,
  `scan_cdp.py`, `cdp_common.py`) for CDP-based PRT session injection.

All third-party components are used under their respective licenses. This
repository is distributed under the MIT license — see `LICENSE`.
