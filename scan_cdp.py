#!/usr/bin/env python3
"""
scan_cdp.py — find machines on the LAN already running Chrome/Edge with remote
debugging enabled (--remote-debugging-port), so a PRT session can be injected
into them remotely (see remote_inject.py).

How it works:
  1. Expand --subnet into host addresses (or use a single --check-host).
  2. For every (host, port) pair, first do a fast TCP connect check.
  3. Only if the port is open, GET /json/version and confirm it really is a
     Chrome DevTools endpoint (has Browser + webSocketDebuggerUrl +
     Protocol-Version) — an open port that is not CDP is skipped.
  4. GET /json/list to report open targets + first page title.

Stdlib only (socket + urllib + concurrent.futures) — runs on Windows and Linux
with no pip installs.

Examples:
  python scan_cdp.py                                   # scan 192.168.1.0/24
  python scan_cdp.py --subnet 10.0.0.0/24 --json       # JSON to stdout
  python scan_cdp.py --check-host 192.168.1.50         # one host, all ports
  python scan_cdp.py --check-host 192.168.1.50:9222    # one host, one port
  python scan_cdp.py --subnet 192.168.1.0/24 --ports 9222 --timeout 0.3

Exit codes:
  0  at least one CDP endpoint found
  1  no CDP endpoint found (or scan error)
  2  usage error

Authorized use only — only scan/inject machines you own or operate.
"""

import argparse
import ipaddress
import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from cdp_common import (cdp_targets, cdp_version, is_cdp_version,
                        DEFAULT_CDP_PORTS)

TCP_CONNECT_BANNER = "CDP"  # cosmetic, unused


# ---------------------------------------------------------------------------
# Probing
# ---------------------------------------------------------------------------
def tcp_open(host, port, timeout):
    """Fast TCP connect check. Returns True if something accepted the connection."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe(host, port, timeout):
    """Check one (host, port). Returns a result dict, or None if not CDP."""
    if not tcp_open(host, port, timeout):
        return None
    # Port is open — confirm it really speaks CDP (not just any HTTP server)
    try:
        ver = cdp_version(host, port, timeout)
        if not is_cdp_version(ver):
            return None
    except Exception:
        return None

    result = {
        "host": host,
        "port": port,
        "browser": ver.get("Browser", "?"),
        "protocol_version": ver.get("Protocol-Version", "?"),
        "webSocketDebuggerUrl": ver.get("webSocketDebuggerUrl", ""),
        "target_count": 0,
        "first_target": None,
    }
    try:
        targets = cdp_targets(host, port, timeout)
        pages = [t for t in targets
                 if isinstance(t, dict) and t.get("type") == "page"]
        result["target_count"] = len(targets)
        if pages:
            p = pages[0]
            result["first_target"] = {
                "id": p.get("id", ""),
                "title": p.get("title", ""),
                "url": p.get("url", ""),
                "webSocketDebuggerUrl": p.get("webSocketDebuggerUrl", ""),
            }
    except Exception:
        pass
    return result


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def expand_hosts(subnet):
    """Yield every host string in the subnet (skips network/broadcast for IPv4)."""
    net = ipaddress.ip_network(subnet, strict=False)
    if net.num_addresses == 1:
        yield str(net.network_address)
        return
    if isinstance(net, ipaddress.IPv4Network):
        for ip in net.hosts():
            yield str(ip)
    else:  # IPv6: no broadcast concept
        for ip in net:
            yield str(ip)


def parse_hostspec(spec):
    """'host' or 'host:port' -> (host, port_or_None)."""
    if spec.count(":") == 1:
        host, port = spec.rsplit(":", 1)
        if port.isdigit():
            return host, int(port)
    return spec, None


def scan(args):
    """Return (results, errors)."""
    results = []
    errors = []

    if args.check_host:
        host, only_port = parse_hostspec(args.check_host)
        ports = [only_port] if only_port else parse_ports(args.ports)
        pairs = [(host, p) for p in ports]
    else:
        pairs = [(h, p) for h in expand_hosts(args.subnet)
                 for p in parse_ports(args.ports)]

    total = len(pairs)
    if not args.json:
        print(f"[*] probing {total} host:port pair(s) "
              f"(timeout {args.timeout}s, workers {args.workers})…",
              file=sys.stderr, flush=True)

    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe, h, p, args.timeout): (h, p)
                   for h, p in pairs}
        for fut in as_completed(futures):
            done += 1
            h, p = futures[fut]
            try:
                res = fut.result()
            except Exception as exc:  # probe() is defensive; belt and braces
                errors.append(f"{h}:{p}: {exc}")
                res = None
            if res:
                results.append(res)
                if not args.json:
                    _print_result(res)
            elif not args.json and done % 250 == 0:
                print(f"[*] … {done}/{total}", file=sys.stderr, flush=True)

    if not args.json:
        print(f"[*] done: {done} probed, {len(results)} CDP endpoint(s) found",
              file=sys.stderr, flush=True)
        for e in errors:
            print(f"[!] {e}", file=sys.stderr, flush=True)
    return results


def parse_ports(port_spec):
    ports = []
    for chunk in port_spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, hi = chunk.split("-", 1)
            ports.extend(range(int(lo), int(hi) + 1))
        else:
            ports.append(int(chunk))
    return sorted(set(ports))


def _print_result(res):
    t = res.get("first_target") or {}
    title = (t.get("title") or "").strip() or "(untitled)"
    print(f"[+] {res['host']}:{res['port']}  {res['browser']}  "
          f"targets={res['target_count']}  title=\"{title}\"")
    print(f"    ws: {res['webSocketDebuggerUrl']}")
    if t.get("webSocketDebuggerUrl"):
        print(f"    page ws: {t['webSocketDebuggerUrl']}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv):
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--subnet", default="192.168.1.0/24",
                   help="CIDR subnet to scan (default 192.168.1.0/24). "
                        "Ignored when --check-host is used.")
    p.add_argument("--ports", default=DEFAULT_CDP_PORTS,
                   help=f"comma-separated ports or ranges (default "
                        f"\"{DEFAULT_CDP_PORTS}\")")
    p.add_argument("--timeout", type=float, default=0.5,
                   help="per-host connect/read timeout in seconds (default 0.5)")
    p.add_argument("--workers", type=int, default=256,
                   help="concurrent probe threads (default 256)")
    p.add_argument("--json", action="store_true",
                   help="print results as JSON to stdout (progress goes to stderr)")
    p.add_argument("--check-host", default=None, metavar="HOST[:PORT]",
                   help="single-host mode: probe all --ports on this host "
                        "(or just the given port). Hostname or IP.")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.check_host and args.check_host.startswith("["):  # bare IPv6
        args.check_host = args.check_host.strip("[]")
    try:
        results = scan(args)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(results, indent=2))
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
