#!/usr/bin/env python3
"""
scan_cdp_single.py — self-contained CDP scanner (Windows/Linux, stdlib only)

Scans a host or a LAN subnet for Chrome/Edge instances running with remote
debugging enabled (--remote-debugging-port), and prints what it finds.

No pip installs, no other .py files needed. Copy this one file and run it.

Examples:
    python scan_cdp_single.py --check-host 127.0.0.1
    python scan_cdp_single.py --check-host 127.0.0.1:9222
    python scan_cdp_single.py --check-host 192.168.1.211:9222
    python scan_cdp_single.py --subnet 192.168.1.0/24 --json
    python scan_cdp_single.py --subnet 192.168.1.0/24 --ports 9222,9223 --timeout 0.3

Exit codes: 0 = at least one CDP endpoint found, 1 = none found / error, 2 = usage.

Authorized use only — only scan/inject machines you own or operate.
"""
import argparse
import ipaddress
import json
import socket
import sys
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

DEFAULT_CDP_PORTS = "9222,9223,9224,9229,9333"

# ---------------------------------------------------------------------------
# HTTP + CDP helpers
# ---------------------------------------------------------------------------
def _hostport(host, port):
    if ":" in host and not host.startswith("["):
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def _http_json(url, timeout=1.0, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def cdp_version(host, port, timeout=1.0):
    return _http_json(f"http://{_hostport(host, port)}/json/version", timeout)


def cdp_targets(host, port, timeout=1.0):
    data = _http_json(f"http://{_hostport(host, port)}/json/list", timeout)
    if isinstance(data, dict):
        data = data.get("targets", [])
    return data


def is_cdp_version(data):
    return (isinstance(data, dict)
            and "Browser" in data
            and "webSocketDebuggerUrl" in data
            and "Protocol-Version" in data)


# ---------------------------------------------------------------------------
# Probing
# ---------------------------------------------------------------------------
def tcp_open(host, port, timeout):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe(host, port, timeout):
    if not tcp_open(host, port, timeout):
        return None
    try:
        ver = cdp_version(host, port, timeout)
        if not is_cdp_version(ver):
            return None
    except Exception:
        return None

    result = {
        "host": host, "port": port,
        "browser": ver.get("Browser", "?"),
        "protocol_version": ver.get("Protocol-Version", "?"),
        "webSocketDebuggerUrl": ver.get("webSocketDebuggerUrl", ""),
        "target_count": 0, "first_target": None,
    }
    try:
        targets = cdp_targets(host, port, timeout)
        pages = [t for t in targets
                 if isinstance(t, dict) and t.get("type") == "page"]
        result["target_count"] = len(targets)
        if pages:
            p = pages[0]
            result["first_target"] = {
                "id": p.get("id", ""), "title": p.get("title", ""),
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
    net = ipaddress.ip_network(subnet, strict=False)
    if net.num_addresses == 1:
        yield str(net.network_address)
        return
    if isinstance(net, ipaddress.IPv4Network):
        for ip in net.hosts():
            yield str(ip)
    else:
        for ip in net:
            yield str(ip)


def parse_hostspec(spec):
    if spec.count(":") == 1:
        host, port = spec.rsplit(":", 1)
        if port.isdigit():
            return host, int(port)
    return spec, None


def parse_ports(spec):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def scan(args):
    if args.check_host:
        host, port = parse_hostspec(args.check_host)
        ports = [port] if port else parse_ports(args.ports)
        pairs = [(host, p) for p in ports]
    else:
        hosts = list(expand_hosts(args.subnet))
        ports = parse_ports(args.ports)
        pairs = [(h, p) for h in hosts for p in ports]

    print(f"[*] Probing {len(pairs)} (host, port) pairs "
          f"(timeout={args.timeout}s, workers={args.workers})...",
          file=sys.stderr)

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(probe, h, p, args.timeout): (h, p) for h, p in pairs}
        for fut in as_completed(futs):
            try:
                r = fut.result()
            except Exception:
                r = None
            if r:
                results.append(r)
                if not args.json:
                    print(f"[+] CDP found: {r['host']}:{r['port']} "
                          f"| {r['browser']} | targets={r['target_count']}",
                          file=sys.stderr)
    return results


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Self-contained CDP scanner (stdlib only).")
    p.add_argument("--subnet", default="192.168.1.0/24",
                   help="CIDR subnet to scan (ignored with --check-host).")
    p.add_argument("--ports", default=DEFAULT_CDP_PORTS,
                   help=f"comma-separated ports or ranges (default {DEFAULT_CDP_PORTS})")
    p.add_argument("--timeout", type=float, default=0.5)
    p.add_argument("--workers", type=int, default=256)
    p.add_argument("--json", action="store_true",
                   help="print results as JSON to stdout")
    p.add_argument("--check-host", default=None, metavar="HOST[:PORT]",
                   help="single-host mode: probe all --ports on this host "
                        "(or just the given port).")
    args = p.parse_args(argv)

    if args.check_host and args.check_host.startswith("["):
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
    elif results:
        print(f"[+] Summary: {len(results)} CDP endpoint(s) found.")
    else:
        print("[-] No CDP endpoint found.")
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
