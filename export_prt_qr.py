#!/usr/bin/env python3
"""
export_prt_qr.py — render a roadtx.prt file as a QR code (PNG) for transfer.

Part of the roadtx-cdp kit. Use this on the Windows machine that OWNS the PRT
(the machine where `roadtx prt` / `roadtx gettokens --device-code` ran) to turn
roadtx.prt into a QR code that the RoadRecon Android app can import
(button 6. "Import PRT"), or that any phone QR reader can capture.

The reverse direction (phone -> Windows) is handled by the RoadRecon app's
"5. Export PRT" button; the QR it produces encodes the exact same JSON.

Pure Python: stdlib + segno + pypng only (no roadtx/roadlib needed, so this
runs even on machines without the roadtx install).

Usage:
    python export_prt_qr.py                     # roadtx.prt -> roadtx_prt_qr.png (opens viewer on Windows)
    python export_prt_qr.py --prt-file C:\\prt\\roadtx.prt --scale 12
    python export_prt_qr.py --output prt.png --no-gui
    python export_prt_qr.py --json              # print the PRT JSON to stdout (for copy/paste)

Exit codes:
    0  success
    1  error (file missing / invalid PRT JSON / QR rendering failed)
    2  usage error
"""

import argparse
import io
import json
import os
import sys


def load_prt(prt_file):
    """Read + validate a roadtx.prt JSON file.

    Returns the parsed dict. Raises ValueError if it does not look like a
    roadtx.prt (must contain refresh_token + session_key, session_key hex).
    """
    if not os.path.exists(prt_file):
        raise FileNotFoundError("PRT file not found: %s" % prt_file)
    with open(prt_file, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as ex:
            raise ValueError("PRT file is not valid JSON: %s" % ex)
    if not isinstance(data, dict):
        raise ValueError("PRT file must contain a JSON object")
    if "refresh_token" not in data or "session_key" not in data:
        raise ValueError("PRT data does not look like a roadtx.prt file "
                         "(missing refresh_token/session_key)")
    sk = data["session_key"]
    if not sk:
        raise ValueError("PRT data has an empty session_key - cannot be used "
                         "for PRT cookies. Obtain with 'roadtx prt' (not PRTv4).")
    try:
        bytes.fromhex(sk)
    except (TypeError, ValueError):
        raise ValueError("session_key in PRT data is not valid hex")
    return data


def render_qr_png(data, scale, border=2):
    """Render the PRT JSON as a QR PNG; returns PNG bytes."""
    import segno  # imported lazily so --help works without the dep installed

    content = json.dumps(data, sort_keys=True, separators=(",", ":"))
    qr = segno.make(content, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=scale, border=border)
    return buf.getvalue()


def default_output_path(prt_file):
    """roadtx.prt -> roadtx_prt_qr.png (next to the PRT file)."""
    base = os.path.basename(prt_file)
    stem = base[:-4] if base.lower().endswith(".prt") else base
    return os.path.join(os.path.dirname(prt_file) or ".", stem + "_qr.png")


def show_image(path):
    """Open the PNG in the default viewer (Windows/macOS); Linux just prints."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
            return True
        if sys.platform == "darwin":
            os.system('open "%s"' % path)
            return True
    except OSError:
        pass
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Render roadtx.prt as a QR code PNG (for transfer to the RoadRecon Android app).")
    ap.add_argument("--prt-file", default="roadtx.prt",
                    help="Path to roadtx.prt (default: roadtx.prt)")
    ap.add_argument("--output", default=None,
                    help="PNG output path (default: <prt-stem>_qr.png next to the PRT file)")
    ap.add_argument("--scale", type=int, default=10,
                    help="QR module scale in pixels (default: 10)")
    ap.add_argument("--no-gui", action="store_true",
                    help="Save the PNG only - do not open it in a viewer")
    ap.add_argument("--json", action="store_true",
                    help="Also print the PRT JSON to stdout (for copy/paste)")
    args = ap.parse_args(argv)

    if args.scale < 1:
        print("error: --scale must be >= 1", file=sys.stderr)
        return 2

    try:
        data = load_prt(args.prt_file)
    except (FileNotFoundError, ValueError) as ex:
        print("error: %s" % ex, file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, sort_keys=True, indent=4))

    try:
        png_bytes = render_qr_png(data, args.scale)
    except Exception as ex:
        print("error: QR rendering failed: %s" % ex, file=sys.stderr)
        return 1

    out_path = args.output or default_output_path(args.prt_file)
    try:
        with open(out_path, "wb") as f:
            f.write(png_bytes)
    except OSError as ex:
        print("error: could not write %s: %s" % (out_path, ex), file=sys.stderr)
        return 1

    print("QR code saved to: %s" % out_path)

    if not args.no_gui:
        if show_image(out_path):
            print("Opened in the default image viewer. Scan it with the "
                  "RoadRecon app (Import PRT) or any QR reader.")
        else:
            print("Open the PNG and scan it with the RoadRecon app "
                  "(Import PRT) or any QR reader.")
    else:
        print("(--no-gui: not opening a viewer)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
