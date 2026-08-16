#!/usr/bin/env python3
"""
roadrecon.py — RoadRecon for PC.

A standalone CLI that mirrors every feature of the RoadRecon Android app
(auth -> gather -> GUI, deviceless PRT, PRT QR export/import, CDP LAN scan,
PRT injection, dummy data). It reuses the exact Python logic that is bundled
into the APK (roadrecon_runner.py + dummy_data.py) and the roadtx-cdp kit
(scan_cdp.py / remote_inject.py / cdp_inject.py / cdp_common.py).

No Microsoft endpoints are ever contacted by the commands marked
"untested-live" below (auth / gather / get-prt / inject) during --help or
argument validation; those commands only perform real network activity once
you actually run them, and they require valid credentials/a PRT.

Authorized use only — only auth/gather/inject on tenants and machines you own
or operate.

Usage:
    roadrecon.py [--db PATH] [--prt PATH] <command> [options]

Commands (mirror the app's buttons):
    auth        Device-code login -> saves tokens to .roadtools_auth
    gather      Dump Azure AD data into roadrecon.db (needs auth first)
    gui         Start the roadrecon Flask GUI at http://127.0.0.1:5000
    get-prt     Deviceless PRT flow (device cert + device-code auth) -> roadtx.prt
    export-prt  Show roadtx.prt as a QR code (terminal + optional PNG) + print JSON
    import-prt  Import a roadtx.prt JSON (file or stdin) from a Windows machine
    scan-cdp    Scan the LAN for Chrome/Edge running remote debugging (CDP)
    inject      Inject a PRT session into a local or remote CDP Chrome/Edge
    dummy       Generate a fake roadrecon.db (GUI testing, no network)
    status      Show where tokens/db/prt live and what exists

Global flags:
    --db PATH   SQLite database path      (default: ./roadrecon.db)
    --prt PATH  PRT file path             (default: ./roadtx.prt)
"""

import argparse
import json
import sys
import threading
import time
import webbrowser

# Same-directory modules (copied from the APK / roadtx-cdp kit, adapted for PC)
import export_prt_qr
import roadrecon_runner
from roadrecon_runner import (configure, get_device_code_info, get_status,
                              import_prt, run_auth, run_dummy_data, run_gather,
                              run_prt, start_gui, stop_gui,
                              _reset_device_login_state)

try:
    import segno
except ImportError:  # pragma: no cover
    segno = None

DEFAULT_DB = "roadrecon.db"
DEFAULT_PRT = "roadtx.prt"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _copy_clipboard(text):
    """Copy text to the clipboard. Returns True on success (pyperclip may be
    missing or fail without a GUI session — then we just skip it)."""
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        return False


def _watch_device_code(thread, result, label):
    """While the auth/PRT thread runs, watch for the device-code answer and
    surface it: print URL + code, copy the code to the clipboard and open the
    browser — exactly what the Android app's in-app WebView does.

    Uses the runner's _patch_devicecode_capture machinery (the /devicecode
    endpoint response is snapshotted the moment it answers, independent of
    roadlib's console message format)."""
    notified = False
    while thread.is_alive():
        info = get_device_code_info()
        if info is not None and not notified:
            notified = True
            url = info.get("url") or "https://microsoft.com/devicelogin"
            code = info.get("code") or ""
            print()
            print("=" * 50)
            print("DEVICE LOGIN (%s)" % label)
            print("=" * 50)
            print("Open this URL in any browser:")
            print("  %s" % url)
            if code:
                print("Enter this code:")
                print("  %s" % code)
                if _copy_clipboard(code):
                    print("(code copied to clipboard)")
            print("Waiting for approval... (code expires in %ss)"
                  % info.get("expires_in", 900))
            try:
                webbrowser.open(url)
                print("(opened your default browser — if nothing happened, "
                      "open the URL manually)")
            except Exception:
                pass
        time.sleep(0.3)
    thread.join()


def _run_flow(run_fn, label):
    """Run a blocking flow (run_auth / run_prt) in a background thread while
    the device-code watcher handles URL/code/clipboard/browser."""
    _reset_device_login_state()
    result = {}

    def _worker():
        try:
            result["ok"] = run_fn()
        except Exception as ex:  # pragma: no cover - defensive
            print("error: %s" % ex)
            result["ok"] = False

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    _watch_device_code(t, result, label)
    return 0 if result.get("ok") else 1


# ---------------------------------------------------------------------------
# Command implementations
# ---------------------------------------------------------------------------
def cmd_auth(args):
    """Button 1: device-code login."""
    return _run_flow(run_auth, "auth")


def cmd_gather(args):
    """Button 2: dump Azure AD data to the SQLite database."""
    return 0 if run_gather() else 1


def cmd_gui(args):
    """Button 3: start the roadrecon Flask GUI (Ctrl+C to stop)."""
    status = get_status()
    if not status["has_db"]:
        print("Database not found at %s — run 'roadrecon.py gather' "
              "(or 'roadrecon.py dummy' for fake data) first." % status["db_path"])
        return 1
    if not start_gui():
        return 1
    print("GUI server ready at %s — press Ctrl+C to stop." % status["gui_url"])
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print()
        print("Stopping GUI server...")
        stop_gui()
    return 0


def cmd_get_prt(args):
    """Button 4: deviceless PRT flow -> roadtx.prt."""
    return _run_flow(run_prt, "get-prt")


def cmd_export_prt(args):
    """Button 5: show roadtx.prt as a QR code + print the JSON."""
    if args.scale < 1:
        print("error: --scale must be >= 1", file=sys.stderr)
        return 2
    prt_path = args.prt
    try:
        data = export_prt_qr.load_prt(prt_path)
    except (FileNotFoundError, ValueError) as ex:
        print("error: %s" % ex, file=sys.stderr)
        print("Hint: obtain a PRT first with 'roadrecon.py get-prt', or import "
              "one from Windows with 'roadrecon.py import-prt'.",
              file=sys.stderr)
        return 1

    if not args.no_json:
        print("PRT JSON (for copy/paste to the phone app or another machine):")
        print(json.dumps(data, sort_keys=True, indent=4))
        print()

    if not args.no_qr:
        if segno is None:
            print("error: segno not installed (pip install segno) — cannot "
                  "render the QR.", file=sys.stderr)
            return 1
        try:
            content = json.dumps(data, sort_keys=True, separators=(",", ":"))
            qr = segno.make(content, error="m")
            print("QR code (scan with the RoadRecon Android app -> Import PRT, "
                  "or any QR reader):")
            qr.terminal(border=2)
        except Exception as ex:
            print("error: terminal QR rendering failed: %s" % ex, file=sys.stderr)
            return 1

    if args.output:
        try:
            png_bytes = export_prt_qr.render_qr_png(data, args.scale)
            with open(args.output, "wb") as f:
                f.write(png_bytes)
            print("QR PNG saved to: %s" % args.output)
            if not args.no_gui:
                export_prt_qr.show_image(args.output)
        except OSError as ex:
            print("error: could not write %s: %s" % (args.output, ex),
                  file=sys.stderr)
            return 1
    elif args.scale != 10:
        print("(--scale only applies when --output is given)")
    return 0


def cmd_import_prt(args):
    """Button 6: import a roadtx.prt JSON produced on Windows (reverse flow)."""
    if args.file and args.file != "-":
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as ex:
            print("error: could not read %s: %s" % (args.file, ex),
                  file=sys.stderr)
            return 1
    else:
        print("Paste the roadtx.prt JSON, then press Ctrl+D (Linux/macOS) or "
              "Ctrl+Z+Enter (Windows):")
        text = sys.stdin.read()
    return 0 if import_prt(text) else 1


def cmd_scan_cdp(args):
    """Button 7: scan the LAN for CDP endpoints (reuses scan_cdp.py)."""
    import scan_cdp

    argv = []
    if args.subnet:
        argv += ["--subnet", args.subnet]
    if args.check_host:
        argv += ["--check-host", args.check_host]
    if args.ports:
        argv += ["--ports", args.ports]
    if args.timeout is not None:
        argv += ["--timeout", str(args.timeout)]
    if args.workers is not None:
        argv += ["--workers", str(args.workers)]
    if args.json:
        argv.append("--json")
    rc = scan_cdp.main(argv)
    if rc == 0 and not args.json:
        print()
        print("To inject a PRT into a found endpoint:")
        print("  roadrecon.py inject --target <HOST:PORT> --prt-file %s"
              % args.prt)
        print("(target browsers need --remote-allow-origins=* on Chrome >= 111)")
    return rc


def cmd_inject(args):
    """Button 8: inject a PRT session into Chrome/Edge via CDP.

    Without --launch: attaches to an already-running browser (local or remote)
    found with scan-cdp — reuses remote_inject.py.
    With --launch: launches a dedicated Chrome instance with its own profile
    and injects into it — reuses cdp_inject.py.
    """
    if args.launch:
        import cdp_inject
        argv = ["--prt-file", args.prt]
        if args.prt_json:
            argv += ["--prt-json", args.prt_json]
        if not args.user_data_dir:
            print("error: --launch requires --user-data-dir "
                  "(dedicated Chrome profile directory)", file=sys.stderr)
            return 2
        argv += ["--user-data-dir", args.user_data_dir]
        if args.remote_debugging_port:
            argv += ["--remote-debugging-port", str(args.remote_debugging_port)]
        if args.target_url:
            argv += ["--target-url", args.target_url]
        if args.timeout:
            argv += ["--timeout", str(args.timeout)]
        if args.mode:
            argv += ["--mode", args.mode]
        if args.chrome_path:
            argv += ["--chrome-path", args.chrome_path]
        if args.keep_open:
            argv.append("--keep-open")
        if args.force:
            argv.append("--force")
        if args.check_only:
            argv.append("--check-only")
        if args.log_file:
            argv += ["--log-file", args.log_file]
        return cdp_inject.main(argv)

    import remote_inject
    argv = ["--target", args.target]
    argv += ["--prt-file", args.prt]
    if args.prt_json:
        argv += ["--prt-json", args.prt_json]
    if args.target_url:
        argv += ["--target-url", args.target_url]
    if args.timeout:
        argv += ["--timeout", str(args.timeout)]
    if args.mode:
        argv += ["--mode", args.mode]
    if args.keep_open:
        argv.append("--keep-open")
    if args.force:
        argv.append("--force")
    if args.check_only:
        argv.append("--check-only")
    if args.log_file:
        argv += ["--log-file", args.log_file]
    return remote_inject.main(argv)


def cmd_dummy(args):
    """Button 9 (dev/test): generate a fake roadrecon.db for GUI testing."""
    return 0 if run_dummy_data() else 1


def cmd_status(args):
    status = get_status()
    for key in ("token_file", "db_path", "prt_file"):
        print("%-10s %s" % (key + ":", status[key]))
    print("%-10s %s" % ("has_tokens:", "yes" if status["has_tokens"] else "no"))
    print("%-10s %s" % ("has_db:", "yes" if status["has_db"] else "no"))
    print("%-10s %s" % ("has_prt:", "yes" if status["has_prt"] else "no"))
    print("%-10s %s" % ("prt_origin:", status["prt_origin"] or "n/a"))
    return 0


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def build_parser():
    main = argparse.ArgumentParser(
        prog="roadrecon.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    main.add_argument("--db", default=argparse.SUPPRESS, metavar="PATH",
                      help="SQLite database path (default: %s)" % DEFAULT_DB)
    main.add_argument("--prt", default=argparse.SUPPRESS, metavar="PATH",
                      help="PRT file path (default: %s)" % DEFAULT_PRT)

    # Every subcommand also accepts the global flags (e.g. `gather --db x.db`).
    # SUPPRESS defaults mean a subparser only sets the attribute when the flag
    # is actually given, so flags placed BEFORE the subcommand survive parsing.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS, metavar="PATH",
                        help=argparse.SUPPRESS)
    common.add_argument("--prt", default=argparse.SUPPRESS, metavar="PATH",
                        help=argparse.SUPPRESS)

    sub = main.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("auth", parents=[common],
                       help="Device-code login (prints URL+code, copies code to "
                            "clipboard, opens browser)")
    p.set_defaults(func=cmd_auth)

    p = sub.add_parser("gather", parents=[common],
                       help="Dump Azure AD data into roadrecon.db")
    p.set_defaults(func=cmd_gather)

    p = sub.add_parser("gui", parents=[common],
                       help="Start the roadrecon Flask GUI (Ctrl+C to stop)")
    p.set_defaults(func=cmd_gui)

    p = sub.add_parser("get-prt", parents=[common],
                       help="Deviceless PRT flow (device cert + device-code "
                            "auth) -> roadtx.prt")
    p.set_defaults(func=cmd_get_prt)

    p = sub.add_parser("export-prt", parents=[common],
                       help="Show roadtx.prt as a QR code (terminal and/or PNG) "
                            "and print the JSON")
    p.add_argument("--output", default=None, metavar="PATH",
                   help="Also save the QR as a PNG file")
    p.add_argument("--scale", type=int, default=10,
                   help="QR module scale in pixels for the PNG (default: 10)")
    p.add_argument("--no-qr", action="store_true",
                   help="Do not render the QR in the terminal (JSON only)")
    p.add_argument("--no-json", action="store_true",
                   help="Do not print the PRT JSON")
    p.add_argument("--no-gui", action="store_true",
                   help="Do not open the PNG in a viewer after saving")
    p.set_defaults(func=cmd_export_prt)

    p = sub.add_parser("import-prt", parents=[common],
                       help="Import a roadtx.prt JSON (file or stdin) from a "
                            "Windows machine")
    p.add_argument("file", nargs="?", default="-",
                   help="Path to a roadtx.prt JSON file, or '-' to paste from "
                        "stdin (default: stdin)")
    p.set_defaults(func=cmd_import_prt)

    p = sub.add_parser("scan-cdp", parents=[common],
                       help="Scan the LAN for Chrome/Edge CDP endpoints "
                            "(remote debugging)")
    p.add_argument("--subnet", default=None, metavar="CIDR",
                   help="Subnet to scan, e.g. 192.168.1.0/24 (default: "
                        "192.168.1.0/24; ignored with --check-host)")
    p.add_argument("--check-host", default=None, metavar="HOST[:PORT]",
                   help="Probe a single host instead of a whole subnet")
    p.add_argument("--ports", default=None,
                   help="Comma-separated ports or ranges (default: "
                        "9222-9229,9333)")
    p.add_argument("--timeout", type=float, default=None,
                   help="Per-host connect/read timeout in seconds (default: 0.5)")
    p.add_argument("--workers", type=int, default=None,
                   help="Concurrent probe threads (default: 256)")
    p.add_argument("--json", action="store_true",
                   help="Print results as JSON to stdout")
    p.set_defaults(func=cmd_scan_cdp)

    p = sub.add_parser("inject", parents=[common],
                       help="Inject a PRT session into a local or remote CDP "
                            "Chrome/Edge")
    p.add_argument("--target", default="127.0.0.1:9222", metavar="HOST:PORT",
                   help="CDP endpoint to attach to (default: 127.0.0.1:9222 = "
                        "local Chrome; use HOST:PORT from scan-cdp for remote)")
    p.add_argument("--prt-json", default=None,
                   help="roadtx.prt content as an inline JSON string (takes "
                        "precedence over --prt-file)")
    p.add_argument("--target-url", default=None,
                   help="URL to open after injection (default: My Apps portal)")
    p.add_argument("--timeout", type=int, default=None,
                   help="Seconds to wait for sign-in to complete (default: 240)")
    p.add_argument("--mode", choices=["header", "cookie"], default=None,
                   help="header = inject the PRT header on each auth request "
                        "(default); cookie = plant one PRT cookie (experimental)")
    p.add_argument("--keep-open", action="store_true",
                   help="Leave the tab/browser open after injection")
    p.add_argument("--force", action="store_true",
                   help="Re-inject even if the profile already has an "
                        "ESTSAUTH session")
    p.add_argument("--check-only", action="store_true",
                   help="Only check whether the browser profile is signed in "
                        "(no PRT needed)")
    p.add_argument("--log-file", default=None, help="Append log output to a file")
    p.add_argument("--launch", action="store_true",
                   help="Launch a dedicated local Chrome instance (with its own "
                        "profile) and inject into it, instead of attaching to "
                        "an existing browser")
    p.add_argument("--user-data-dir", default=None, metavar="DIR",
                   help="Chrome profile directory (required with --launch)")
    p.add_argument("--remote-debugging-port", type=int, default=None,
                   help="CDP port for --launch (default: 9222)")
    p.add_argument("--chrome-path", default=None,
                   help="Explicit path to chrome.exe/msedge.exe (for --launch)")
    p.set_defaults(func=cmd_inject)

    p = sub.add_parser("dummy", parents=[common],
                       help="Generate a fake roadrecon.db (GUI testing, no "
                            "network)")
    p.set_defaults(func=cmd_dummy)

    p = sub.add_parser("status", parents=[common],
                       help="Show token/db/prt paths and what exists")
    p.set_defaults(func=cmd_status)

    return main


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 2

    # Line-buffer stdout/stderr so progress is visible even when piped.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True)
        except Exception:
            pass

    # Merge global flags: subcommand value wins when explicitly given.
    db = getattr(args, "db", None) or DEFAULT_DB
    prt = getattr(args, "prt", None) or DEFAULT_PRT
    args.db = db
    args.prt = prt
    configure(db_path=db, prt_path=prt)

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
