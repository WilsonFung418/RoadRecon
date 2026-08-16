"""
RoadRecon runner - the shared Python logic behind the RoadRecon Android app,
adapted for the standalone PC CLI (roadrecon-py).

This module is the PC counterpart of the APK's roadrecon_runner.py (which is
bundled via Chaquopy and invoked from MainActivity). The Android-specific
LogBridge (Java) output capture has been replaced with a plain console printer,
and all file paths are configurable via configure() instead of being pinned to
Android app storage.

It drives the roadrecon workflow programmatically (auth -> gather -> gui),
runs the Flask GUI server on 127.0.0.1:5000, and mirrors every feature button
of the Android app so the CLI behaves identically.

Why not `roadrecon main.py`? Its argument parser unconditionally imports ALL
plugins (including road2timeline, which requires numpy/pandas/pyyaml). We
instead call the underlying library functions directly.
"""

import argparse
import os
import sys
import threading
import time

BASE = os.getcwd()
DB_PATH = os.path.join(BASE, "roadrecon.db")
TOKEN_FILE = os.path.join(BASE, ".roadtools_auth")
PRT_FILE = os.path.join(BASE, "roadtx.prt")
PRT_ORIGIN_FILE = os.path.join(BASE, "prt_origin.txt")
DEVICE_CERT = os.path.join(BASE, "device.pem")
DEVICE_KEY = os.path.join(BASE, "device.key")
GUI_HOST = "127.0.0.1"
GUI_PORT = 5000
GUI_URL = "http://%s:%d" % (GUI_HOST, GUI_PORT)

# Android builds set this to the Java LogBridge class; the PC build keeps it
# None and console output goes straight to stdout/stderr via _log().
LogBridge = None


def configure(db_path=None, prt_path=None, token_file=None, device_cert=None,
              device_key=None, prt_origin_file=None, gui_host=None, gui_port=None):
    """Point the runner at custom file paths (PC CLI --db/--prt flags).

    Only the given values are changed; None keeps the current default.
    Call this BEFORE any run_* function so auth/gather/PRT state lands where
    the user asked.
    """
    global DB_PATH, TOKEN_FILE, PRT_FILE, PRT_ORIGIN_FILE
    global DEVICE_CERT, DEVICE_KEY, GUI_HOST, GUI_PORT, GUI_URL
    if db_path:
        DB_PATH = db_path
    if prt_path:
        PRT_FILE = prt_path
    if token_file:
        TOKEN_FILE = token_file
    if device_cert:
        DEVICE_CERT = device_cert
    if device_key:
        DEVICE_KEY = device_key
    if prt_origin_file:
        PRT_ORIGIN_FILE = prt_origin_file
    if gui_host:
        GUI_HOST = gui_host
    if gui_port:
        GUI_PORT = gui_port
    GUI_URL = "http://%s:%d" % (GUI_HOST, GUI_PORT)

_server = None
_server_thread = None

# Pending device-code flow info (set when the devicecode endpoint answers,
# consumed by the UI to open the in-app WebView on the Microsoft device
# login page).
_pending_device_code = None

# URLs already pushed to the UI (dedupe so the WebView opens exactly once
# per auth attempt, no matter how many console lines / triggers fire).
_notified_urls = set()


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
# The Android build duplicates console output to the Java LogBridge view;
# the PC build just prints. _log()/_log_section() are the single choke point,
# so swapping in rich/colored output later only touches these two functions.


def _log_section(title):
    _log("")
    _log("=" * 50)
    _log(title)
    _log("=" * 50)


def _log(msg):
    print(msg)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def _store_device_code(data):
    """Remember the pending device code + verification URL and immediately
    notify Java so the in-app WebView opens on the Microsoft device-login
    page.

    This is the PRIMARY trigger: it fires as soon as the /devicecode endpoint
    answers, so it does NOT depend on roadlib's console message format (the
    old keyword-based trigger silently failed when the wording changed).
    """
    global _pending_device_code
    url = data.get("verification_url") or "https://microsoft.com/devicelogin"
    code = data.get("user_code", "")
    _pending_device_code = {
        "url": url,
        "code": code,
        "expires_in": int(data.get("expires_in") or 900),
        "message": data.get("message", ""),
        "obtained_at": time.time(),
    }
    # Robust trigger: push the device-login page to the UI right now,
    # independent of any console output.
    _notify_device_login(url, code)


def _patch_devicecode_capture(auth):
    """Wrap auth.requests_post so the devicecode endpoint response is
    snapshotted (user_code + verification_url) before roadlib prints the
    message. The UI reads it via get_device_code_info()."""
    orig = auth.requests_post

    def wrapped(url, *args, **kwargs):
        resp = orig(url, *args, **kwargs)
        try:
            if str(url).endswith("/devicecode") and getattr(resp, "status_code", None) == 200:
                _store_device_code(resp.json())
        except Exception:
            pass
        return resp

    auth.requests_post = wrapped


def get_device_code_info():
    """Return the pending device-code info {url, code, expires_in, remaining,
    message} or None if no device-code flow is in progress."""
    global _pending_device_code
    info = _pending_device_code
    if not info:
        return None
    remaining = info["expires_in"] - int(time.time() - info["obtained_at"])
    return {
        "url": info["url"],
        "code": info["code"],
        "expires_in": info["expires_in"],
        "remaining": max(0, remaining),
        "message": info["message"],
    }


def _notify_device_login(url, code):
    """Push the device-login page to the UI. On Android this opens the in-app
    WebView via LogBridge; on PC the CLI's device-code watcher handles browser
    opening + clipboard, so this is a no-op unless a bridge is installed.

    Dedupes by URL so the page opens exactly once per auth attempt."""
    global _notified_urls
    if LogBridge is None or not url:
        return
    if url in _notified_urls:
        return
    try:
        LogBridge.openDeviceLogin(url, code)
    except Exception:
        try:
            LogBridge.openDeviceLogin(url)
        except Exception:
            return  # both failed - leave un-notified so a later line retries
    _notified_urls.add(url)


def _reset_device_login_state():
    """Clear pending device-code state at the start of each auth attempt so
    a re-run gets a fresh WebView trigger (new code = new notification)."""
    global _pending_device_code, _notified_urls
    _pending_device_code = None
    _notified_urls = set()


def run_auth():
    """Authenticate to Azure AD with the device code flow."""
    _reset_device_login_state()
    _log_section("ROADRECON AUTH - device code flow")
    from roadtools.roadlib.auth import Authentication

    auth = Authentication()
    _patch_devicecode_capture(auth)
    parser = argparse.ArgumentParser(add_help=False)
    auth.get_sub_argparse(parser, for_rr=True)
    args = parser.parse_args(["--device-code", "-f", TOKEN_FILE])
    auth.parse_args(args)

    try:
        res = auth.get_tokens(args)
        if res is False:
            _log("Authentication failed (no tokens returned).")
            return False
        auth.save_tokens(args)
        _log("Tokens saved to %s" % TOKEN_FILE)
        return True
    except SystemExit:
        _log("Authentication aborted.")
        return False
    except Exception as ex:
        _log("Auth error: %s" % ex)
        return False


# ---------------------------------------------------------------------------
# PRT (deviceless Primary Refresh Token)
# ---------------------------------------------------------------------------
def _generate_device_cert(cert_path, key_path):
    """Generate a self-signed (unregistered) RSA-2048 device keypair.

    Azure AD accepts an unregistered cert for the deviceless PRT flow: the
    cert (x5c) and the request signature prove possession of the device key.
    Mirrors the keypair generated by the roadtx-cdp Windows kit.
    """
    import datetime
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"roadrecon-android")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()))


def run_prt():
    """Deviceless PRT flow: device-code auth (broker client) -> PRT exchange.

    Reimplements `roadtx gettokens --device-code -c broker -u <user>` +
    `roadtx prt -r file -c device.pem -k device.key` via roadlib library
    calls (no subprocess, no selenium). The resulting roadtx.prt contains
    the PRT (refresh_token) + session key, ready to be exported to Windows.
    """
    import codecs
    import json
    from roadtools.roadlib.auth import Authentication
    from roadtools.roadlib.deviceauth import DeviceAuthentication

    _reset_device_login_state()
    _log_section("GET PRT - deviceless flow")

    # 1. Ensure the device keypair exists (generate once, keep forever)
    if not (os.path.exists(DEVICE_CERT) and os.path.exists(DEVICE_KEY)):
        _log("Generating self-signed device certificate (RSA-2048)...")
        try:
            _generate_device_cert(DEVICE_CERT, DEVICE_KEY)
        except Exception as ex:
            import traceback
            _log("Failed to generate device certificate: %s" % ex)
            _log(traceback.format_exc())
            return False
        _log("Device certificate saved: %s" % DEVICE_CERT)
    else:
        _log("Reusing existing device certificate: %s" % DEVICE_CERT)

    # 2. Device-code auth with the WAM broker client. Using the broker client
    #    (29d9ed98-...) means the refresh token is issued to the same client
    #    roadlib uses to request the PRT - no FOCI dependency.
    auth = Authentication()
    _patch_devicecode_capture(auth)
    parser = argparse.ArgumentParser(add_help=False)
    auth.get_sub_argparse(parser, for_rr=False)
    args = parser.parse_args(["--device-code", "-c", "broker", "-f", TOKEN_FILE])
    auth.parse_args(args)
    _log("Open the shown URL in any browser and enter the code to approve.")
    _log("Waiting for device-code approval...")
    try:
        res = auth.get_tokens(args)
        if res is False:
            _log("Authentication failed (no tokens returned).")
            return False
        auth.save_tokens(args)
    except SystemExit:
        _log("Authentication aborted.")
        return False
    except Exception as ex:
        _log("Device-code auth error: %s" % ex)
        return False
    _log("Refresh token obtained (broker client).")

    # 3. Load the refresh token we just saved
    try:
        with codecs.open(TOKEN_FILE, "r", "utf-8") as infile:
            tokenobject = json.load(infile)
        refresh_token = tokenobject["refreshToken"]
    except (KeyError, ValueError, IOError) as ex:
        _log("Could not read refresh token from %s: %s" % (TOKEN_FILE, ex))
        return False

    # 4. Exchange the refresh token for a PRT bound to our device key
    deviceauth = DeviceAuthentication(auth)
    if not deviceauth.loadcert(DEVICE_CERT, DEVICE_KEY):
        _log("Failed to load device certificate.")
        return False
    _log("Requesting PRT (deviceless, no device registration)...")
    try:
        prtdata = deviceauth.get_prt_with_refresh_token(refresh_token)
    except Exception as ex:
        import traceback
        _log("PRT request failed: %s" % ex)
        _log(traceback.format_exc())
        return False

    # 5. Save in roadtx.prt format (same JSON as `roadtx prt` produces)
    deviceauth.saveprt(prtdata, PRT_FILE)
    _set_prt_origin("obtained")
    _log("PRT obtained ✅")
    _log("PRT saved to %s" % PRT_FILE)
    _log("Use 'Export PRT' to move it to a Windows machine (QR or clipboard).")
    return True


def _set_prt_origin(origin):
    """Record where the current roadtx.prt came from: 'obtained' (on-device
    deviceless flow) or 'imported' (pasted from a Windows machine)."""
    try:
        with open(PRT_ORIGIN_FILE, "w", encoding="utf-8") as f:
            f.write(origin)
    except Exception:
        pass


def get_prt_origin():
    """Return 'obtained' / 'imported' / None (no PRT yet)."""
    if not os.path.exists(PRT_FILE):
        return None
    try:
        with open(PRT_ORIGIN_FILE, "r", encoding="utf-8") as f:
            origin = f.read().strip()
        if origin in ("obtained", "imported"):
            return origin
    except Exception:
        pass
    return "obtained"  # pre-marker PRTs count as obtained


def import_prt(prt_json):
    """Import a roadtx.prt JSON produced on a Windows machine (reverse flow:
    Desktop -> QR -> phone). Validates the payload, saves it as roadtx.prt,
    and marks it as 'imported' so the status card reflects where it came from.

    Returns True on success, False on any validation/write error (details are
    logged to the console)."""
    import json as _json

    _log_section("IMPORT PRT")
    if not prt_json or not str(prt_json).strip():
        _log("Import failed: no PRT JSON was pasted.")
        return False
    try:
        data = _json.loads(str(prt_json))
    except ValueError as ex:
        _log("Import failed: pasted text is not valid JSON (%s)." % ex)
        return False
    if not isinstance(data, dict):
        _log("Import failed: PRT JSON must be an object.")
        return False
    if "refresh_token" not in data or "session_key" not in data:
        _log("Import failed: missing refresh_token/session_key - "
             "paste the full roadtx.prt content (use 'Copy JSON' on Windows).")
        return False
    sk = data["session_key"]
    if not sk:
        _log("Import failed: session_key is empty (PRTv4 PRTs have no session key).")
        return False
    try:
        bytes.fromhex(sk)
    except (TypeError, ValueError):
        _log("Import failed: session_key is not valid hex.")
        return False
    try:
        # Same formatting as roadtx saveprt (sort_keys, indent=4) so the file
        # round-trips byte-for-byte with the Windows side.
        with open(PRT_FILE, "w", encoding="utf-8") as f:
            _json.dump(data, f, sort_keys=True, indent=4)
    except OSError as ex:
        _log("Import failed: could not write %s: %s" % (PRT_FILE, ex))
        return False
    _set_prt_origin("imported")
    _log("PRT imported ✅")
    _log("Saved to %s (origin: Windows)" % PRT_FILE)
    _log("This phone now holds the same Azure AD session as the Windows machine.")
    return True


def get_prt_json():
    """Return the raw roadtx.prt JSON text, or None if it doesn't exist yet."""
    if not os.path.exists(PRT_FILE):
        return None
    with open(PRT_FILE, "r", encoding="utf-8") as f:
        return f.read()


def export_prt_qr_png(scale=10):
    """Render roadtx.prt as a QR code; return PNG bytes or None."""
    import io
    import segno
    content = get_prt_json()
    if content is None:
        return None
    try:
        qr = segno.make(content, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=scale, border=2)
        return buf.getvalue()
    except Exception as ex:
        _log("QR generation failed: %s" % ex)
        return None


# ---------------------------------------------------------------------------
# CDP LAN scan (find Chrome/Edge with remote debugging on the LAN)
# ---------------------------------------------------------------------------
def run_cdp_scan(subnet=None):
    """Scan the LAN for Chrome/Edge instances running --remote-debugging-port.

    The phone only SCANS and lists targets; the actual PRT injection runs on
    a PC with remote_inject.py (roadtx-cdp kit) using the PRT JSON from
    button 5 (Export PRT -> Copy JSON). For every found endpoint we print the
    exact command to run on the PC.

    subnet: CIDR string from the UI dialog; None/empty -> 192.168.1.0/24.
    Returns True if at least one CDP endpoint was found.
    """
    if not subnet or not str(subnet).strip():
        subnet = "192.168.1.0/24"
    subnet = str(subnet).strip()

    _log_section("CDP LAN SCAN")
    _log("Scanning %s for Chrome/Edge remote-debugging ports..." % subnet)
    _log("Note: target browsers must be started with")
    _log("  --remote-debugging-port=9222 --remote-debugging-address=0.0.0.0")
    _log("  --remote-allow-origins=*   (Chrome >= 111)")
    _log("and the phone must be on the same network. This may take ~30s.")

    try:
        # Reuse the PC scan_cdp.py engine (same logic as the kit's LAN scanner).
        import types
        import scan_cdp
        ns = types.SimpleNamespace(
            subnet=subnet,
            check_host=None,
            ports=scan_cdp.DEFAULT_CDP_PORTS,
            timeout=0.5,
            workers=64,
            json=False,
        )
        results = scan_cdp.scan(ns)
    except ValueError as ex:
        _log("Scan aborted: invalid subnet '%s' (%s)" % (subnet, ex))
        _log("Use CIDR notation, e.g. 192.168.1.0/24 or 10.0.0.0/24")
        return False
    except Exception as ex:
        import traceback
        _log("Scan error: %s" % ex)
        _log(traceback.format_exc())
        return False

    _log("")
    if not results:
        _log("No CDP endpoints found on %s." % subnet)
        _log("Hint: start Chrome/Edge on the target machine with")
        _log("  --remote-debugging-port=9222 --remote-debugging-address=0.0.0.0")
        return False

    _log("=" * 50)
    _log("Found %d CDP endpoint(s):" % len(results))
    _log("=" * 50)
    for res in results:
        host = res.get("host", "?")
        port = res.get("port", "?")
        browser = res.get("browser", "?") or "?"
        # Shorten the UA string to 'Chrome/136.0.0.0' or 'Edg/103.0.1264.71'
        short = browser
        for token in ("Chrome/", "Edg/", "Mobile Safari/"):
            if token in browser:
                short = browser.split(" ")[0]
                break
        t = res.get("first_target") or {}
        title = (t.get("title") or "").strip() or "(untitled)"
        _log("%s:%s - %s - %d tabs - title: %s" % (
            host, port, short, res.get("target_count", 0), title))
        _log("  PC: python remote_inject.py --prt-json '<paste JSON from Export PRT>' "
              "--target %s:%s" % (host, port))
    _log("")
    _log("On a PC on the same LAN (roadtx-cdp kit), run the matching 'PC:' line.")
    _log("Get the PRT JSON via button 5 (Export PRT) -> Copy JSON, then paste it")
    _log("in place of '<paste JSON from Export PRT>'.")
    return True


# ---------------------------------------------------------------------------
# Gather
# ---------------------------------------------------------------------------
def _patch_aiohttp_proxy():
    """roadrecon 2.0.0 passes proxy=None to aiohttp.ClientSession, but the
    proxy kwarg was removed in aiohttp 3.9. The proxy feature is dead code
    (always None), so we just strip the kwarg."""
    try:
        import aiohttp
    except Exception:
        return
    try:
        sig_vars = aiohttp.ClientSession.__init__.__code__.co_varnames
        if "proxy" in sig_vars:
            return  # this aiohttp version still accepts proxy=
    except Exception:
        return
    _orig_init = aiohttp.ClientSession.__init__

    def _patched_init(self, *args, **kwargs):
        kwargs.pop("proxy", None)
        _orig_init(self, *args, **kwargs)

    aiohttp.ClientSession.__init__ = _patched_init


def run_gather():
    """Dump all Azure AD data into the local SQLite database."""
    _log_section("ROADRECON GATHER")
    _patch_aiohttp_proxy()
    from roadtools.roadrecon import gather as rrgather

    parser = argparse.ArgumentParser(add_help=False)
    rrgather.getargs(parser)
    args = parser.parse_args(["-d", DB_PATH, "-f", TOKEN_FILE])

    try:
        rrgather.main(args)
        _log("Gather finished. Database: %s" % DB_PATH)
        return True
    except SystemExit:
        _log("Gather aborted.")
        return False
    except Exception as ex:
        import traceback
        _log("Gather error: %s" % ex)
        _log(traceback.format_exc())
        return False


# ---------------------------------------------------------------------------
# Dummy data (UI testing without a real gather)
# ---------------------------------------------------------------------------
def run_dummy_data():
    """Generate a realistic fake Azure AD database for GUI testing.

    Backs up any existing roadrecon.db to roadrecon.db.bak, then creates a
    fresh dummy database at the same path using roadrecon's own schema init
    (roadlib database.init(create=True)) populated with fabricated HK-style
    tenant data. No Microsoft endpoints are contacted.

    Real recon still requires button 2 (Gather) - this is for trying the GUI.
    """
    _log_section("GENERATE DUMMY DATA (UI testing only)")
    if os.path.exists(DB_PATH):
        bak = DB_PATH + ".bak"
        try:
            if os.path.exists(bak):
                os.remove(bak)  # keep only the newest backup
            os.rename(DB_PATH, bak)
            _log("Existing database backed up to %s" % bak)
        except OSError as ex:
            _log("Backup failed: %s" % ex)
            return False

    try:
        from dummy_data import generate_dummy_db
        _log("Creating fresh roadrecon schema (roadrecon's own init)...")
        summary = generate_dummy_db(DB_PATH)
        _log(summary)
        _log("")
        _log("Dummy database created at %s" % DB_PATH)
        try:
            with open(DB_PATH + ".dummy", "w") as f:
                f.write("1")
        except Exception:
            pass
        _log("NOTE: This is FAKE data for UI testing only.")
        _log("Run button 2 (Gather) for real recon of your tenant.")
        return True
    except Exception as ex:
        import traceback
        _log("Dummy data generation failed: %s" % ex)
        _log(traceback.format_exc())
        return False


# ---------------------------------------------------------------------------
# GUI server
# ---------------------------------------------------------------------------
def start_gui():
    """Start the roadrecon Flask GUI on 127.0.0.1:5000 (non-blocking)."""
    global _server, _server_thread
    if _server is not None:
        _log("GUI server is already running at %s" % GUI_URL)
        return True

    if not os.path.exists(DB_PATH):
        _log("Database not found at %s - run Gather first!" % DB_PATH)
        return False

    _log_section("STARTING ROADRECON GUI on %s" % GUI_URL)
    try:
        import roadtools.roadrecon.server as srv
        from flask_sqlalchemy import SQLAlchemy
        from werkzeug.serving import make_server

        srv.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + DB_PATH
        srv.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        srv.db = SQLAlchemy(srv.app)

        _server = make_server(GUI_HOST, GUI_PORT, srv.app, threaded=True)

        def _serve():
            try:
                _server.serve_forever()
            except Exception as ex:
                _log("Server error: %s" % ex)

        _server_thread = threading.Thread(target=_serve, daemon=True)
        _server_thread.start()
        _log("GUI server ready at %s" % GUI_URL)
        return True
    except Exception as ex:
        import traceback
        _log("Failed to start GUI server: %s" % ex)
        _log(traceback.format_exc())
        return False


def stop_gui():
    """Stop the Flask GUI server."""
    global _server, _server_thread
    if _server is None:
        _log("GUI server is not running.")
        return
    try:
        _server.shutdown()
    except Exception:
        pass
    _server = None
    _server_thread = None
    _log("GUI server stopped.")


def gui_running():
    return _server is not None


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------
def get_status():
    status = {}
    status["token_file"] = TOKEN_FILE
    status["db_path"] = DB_PATH
    status["prt_file"] = PRT_FILE
    status["has_tokens"] = os.path.exists(TOKEN_FILE)
    status["has_db"] = os.path.exists(DB_PATH)
    status["has_prt"] = os.path.exists(PRT_FILE)
    status["prt_origin"] = get_prt_origin()
    status["gui_running"] = gui_running()
    status["gui_url"] = GUI_URL
    return status



