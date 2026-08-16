#!/usr/bin/env python3
"""
cdp_inject.py — Azure AD PRT session injection into Chrome via Chrome DevTools Protocol.

This helper is part of the roadtx-cdp deployment kit (see roadtx_cdp_inject.ps1 and README.md).
It is intended for AUTHORIZED tenant administrators injecting a session into Chrome on
machines they own/operate. Do not use on machines you do not control.

Mechanism (mirrors roadtx's selenium.py request interceptor):
  * Loads a roadtx PRT file (roadtx.prt JSON: {"refresh_token": ..., "session_key": <hex>}).
  * Launches Chrome (or Edge) with --remote-debugging-port and a dedicated --user-data-dir.
  * Mode "header" (default, recommended): enables the CDP Fetch domain for
    login.microsoftonline.com and injects a freshly minted PRT cookie
    (KDF v2, x-ms-RefreshTokenCredential header, Edge user agent) on every
    authorize/login/kmsi/reprocess/resume request — exactly like
    `roadtx browserprtauth` / `roadtx browserprtinject` do with selenium-wire.
    After the PRT-based sign-in completes, Azure AD plants ESTSAUTH/ESTSAUTHPERSISTENT
    cookies into the Chrome profile, which persist the session for later use.
  * Mode "cookie" (fallback/experimental): mints ONE PRT cookie and plants it as a
    cookie named x-ms-RefreshTokenCredential on login.microsoftonline.com via
    Network.setCookie, then navigates. PRT cookies are only valid ~5 minutes, so this
    mode is single-shot. (ESTSAUTH cookies themselves CANNOT be pre-minted from a PRT —
    they are issued by Azure AD during the interactive sign-in.)

Shared logic (CDP client, cookie minting, interceptors, cookie checks) lives in
cdp_common.py and is also used by the remote variant remote_inject.py.

Requires: Python 3.9+, requests (roadtx dep), websocket-client.
The PRT cookie is minted with roadlib (installed as a dependency of roadtx), so no
crypto needs to be reimplemented here.

Exit codes:
  0  success (session present / injected)
  1  error
  2  usage error
  3  --check-only: profile exists but NOT signed in
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

try:
    import websocket
except ImportError:
    websocket = None

from cdp_common import (CDP, Logger, cdp_version, get_all_cookies, has_estsauth,
                        load_prt, make_header_interceptor, pick_page_target,
                        plant_prt_cookie, HAS_ROADLIB)

# Windows Chrome/Edge locations + Linux fallbacks (for testing on non-Windows hosts)
CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", r"C:\Users\user\AppData\Local"),
                 r"Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
]


# ---------------------------------------------------------------------------
# Chrome discovery / launch (local-only; remote_inject.py has no launch step)
# ---------------------------------------------------------------------------
def find_chrome(explicit=None):
    if explicit:
        if os.path.exists(explicit):
            return explicit
        raise FileNotFoundError(f"Chrome binary not found at: {explicit}")
    for cand in CHROME_CANDIDATES:
        if cand and os.path.exists(cand):
            return cand
    which = shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("msedge")
    if which:
        return which
    raise FileNotFoundError(
        "Could not find Chrome or Edge. Pass --chrome-path or set CHROME_PATH.")


def launch_chrome(chrome_path, user_data_dir, port):
    cmd = [
        chrome_path,
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        "--remote-allow-origins=*",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "about:blank",
    ]
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **kwargs)


def wait_for_cdp(port, timeout=60):
    """Poll http://127.0.0.1:port/json/version until Chrome answers."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = cdp_version("127.0.0.1", port, timeout=2)
            return r
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"Chrome did not open the CDP endpoint on port {port}")


def get_page_target(port):
    """Return (target_id, ws_url) of an existing page target, creating one if needed."""
    tid, ws_url, _created = pick_page_target("127.0.0.1", port, create=True, timeout=5)
    return tid, ws_url


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------
def run(args, logger):
    prt, session_key = load_prt(args.prt_file, args.prt_json)
    chrome_path = find_chrome(args.chrome_path)
    logger.log(f"Using browser: {chrome_path}")
    if args.prt_json is not None:
        logger.log("PRT source: --prt-json (imported from phone)")
    elif args.prt_file == "-":
        logger.log("PRT source: stdin (imported from phone)")
    else:
        logger.log(f"PRT file: {args.prt_file}")
    logger.log(f"Profile: {args.user_data_dir}")
    os.makedirs(args.user_data_dir, exist_ok=True)

    # Pick a free debugging port
    port = args.remote_debugging_port
    proc = None
    try:
        proc = launch_chrome(chrome_path, args.user_data_dir, port)
        wait_for_cdp(port)
        target_id, ws_url = get_page_target(port)
        logger.log(f"CDP connected (target {target_id[:8]}…, port {port})")
        cdp = CDP(ws_url, logger)

        # --- idempotency check: already signed in? ---
        cdp.call("Network.enable")
        cookies = get_all_cookies(cdp)
        signed_in = has_estsauth(cookies)
        if args.check_only:
            logger.log("check-only: profile " +
                       ("ALREADY signed in" if signed_in else "NOT signed in"))
            close_browser(cdp, proc)
            return 0 if signed_in else 3
        if signed_in and not args.force:
            logger.log("Chrome profile already has an Azure AD session "
                       "(ESTSAUTH cookie present) — skipping injection. "
                       "Use --force to re-inject.")
            close_browser(cdp, proc)
            return 0

        if args.mode == "cookie":
            plant_prt_cookie(cdp, prt, session_key, logger)
        else:
            cdp.call("Fetch.enable", {
                "patterns": [{"urlPattern": "*login.microsoftonline.com/*",
                              "requestStage": "Request"}]
            })
            cdp.request_handler = make_header_interceptor(cdp, prt, session_key, logger)

        logger.log(f"Navigating to {args.target_url} …")
        cdp.call("Page.enable")
        cdp.send("Page.navigate", {"url": args.target_url})  # fire-and-forget

        # Wait for the sign-in to complete (ESTSAUTH cookies appear in profile)
        deadline = time.time() + args.timeout
        last_check = 0.0
        success = False
        while time.time() < deadline:
            cdp.drain(2)
            if time.time() - last_check >= 2:
                last_check = time.time()
                try:
                    cookies = get_all_cookies(cdp)
                except Exception as exc:
                    logger.log(f"WARNING: CDP connection lost while waiting: {exc}")
                    success = False
                    break
                if has_estsauth(cookies):
                    success = True
                    break
        if success:
            logger.log("SUCCESS: Azure AD session established in the Chrome profile.")
        else:
            logger.log(f"WARNING: no ESTSAUTH cookie detected within {args.timeout}s. "
                       "The browser may be waiting for interactive MFA — complete the "
                       "sign-in manually in the open window, or re-run with --keep-open.")

        if args.keep_open:
            logger.log("--keep-open set: leaving the browser open. "
                       "Close it manually when done (session persists in the profile).")
            return 0  # browser left open for manual completion; treat as handled
        else:
            close_browser(cdp, proc)
            return 0 if success else 1
    finally:
        if proc is not None and proc.poll() is None and not args.keep_open:
            try:
                proc.terminate()
            except Exception:
                pass


def close_browser(cdp, proc):
    """Gracefully close via the browser-level CDP endpoint if possible."""
    try:
        cdp.call("Browser.close", timeout=5)
        if proc is not None:
            proc.wait(timeout=10)
        return
    except Exception:
        pass
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prt-file", default="roadtx.prt",
                   help="roadtx PRT file (default: roadtx.prt). Pass '-' to read the PRT "
                        "JSON from stdin (e.g. pasted from the phone's clipboard).")
    p.add_argument("--prt-json", default=None,
                   help="roadtx.prt content as an inline JSON string (e.g. pasted from the "
                        "phone's clipboard after 'Copy JSON'). Takes precedence over "
                        "--prt-file.")
    p.add_argument("--user-data-dir", required=True,
                   help="Chrome profile directory to use/inject into (must be dedicated; "
                        "Chrome cannot share a profile with a running instance)")
    p.add_argument("--remote-debugging-port", type=int, default=9222,
                   help="CDP port (default 9222)")
    p.add_argument("--target-url", default="https://myapps.microsoft.com",
                   help="URL to open after injection (default: My Apps portal)")
    p.add_argument("--timeout", type=int, default=240,
                   help="Seconds to wait for sign-in to complete (default 240)")
    p.add_argument("--mode", choices=["header", "cookie"], default="header",
                   help="header = inject x-ms-RefreshTokenCredential on each auth request "
                        "(recommended); cookie = plant one PRT cookie via Network.setCookie "
                        "(experimental fallback)")
    p.add_argument("--chrome-path", default=None, help="Explicit path to chrome.exe/msedge.exe")
    p.add_argument("--keep-open", action="store_true",
                   help="Leave the browser open after injection")
    p.add_argument("--force", action="store_true",
                   help="Re-inject even if the profile already has an ESTSAUTH session")
    p.add_argument("--check-only", action="store_true",
                   help="Only check whether the profile is signed in; "
                        "exit 0 if yes, 3 if no")
    p.add_argument("--log-file", default=None, help="Append log output to this file")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    logger = Logger(args.log_file)
    if websocket is None:
        logger.log("ERROR: 'websocket-client' module missing (pip install websocket-client)")
        return 2
    if not HAS_ROADLIB:
        logger.log("ERROR: roadlib missing — install roadtx (pip install roadtx)")
        return 2
    try:
        return run(args, logger)
    except FileNotFoundError as exc:
        logger.log(f"ERROR: {exc}")
        return 1
    except TimeoutError as exc:
        logger.log(f"ERROR: {exc}")
        return 1
    except Exception as exc:
        logger.log(f"ERROR: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
