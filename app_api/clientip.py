"""The real client address of a request, behind one or more reverse proxies (nginx).

Behind a proxy, `request.client.host` is the PROXY's address, so the login limiter (LOGIN_IP_MAX failures per address in 5 minutes) would count the whole class as one
client: a few wrong passwords would lock everybody out. The proxy tells us the real address in `X-Forwarded-For` / `X-Real-IP`, but any client can send those headers too,
so they are believed ONLY when the direct peer is a proxy we trust.

Env: TRUSTED_PROXY_CIDRS, comma-separated networks. Default: the private ranges Docker hands out (172.16.0.0/12, 10.0.0.0/8, 192.168.0.0/16, fc00::/7).
Loopback is NOT trusted by default (the one-machine deployment in docs/DEPLOY.md uses uvicorn's own --proxy-headers --forwarded-allow-ips=127.0.0.1, which rewrites the peer
before this code runs; both ways give the same answer). Set TRUSTED_PROXY_CIDRS= (empty) to trust nobody: the peer address is always used.

Rules:
  1. The peer is not in a trusted network (or is not an IP address at all): the peer address. Headers are ignored, so a spoofed header from the open internet does nothing.
  2. The peer is trusted and X-Forwarded-For is present: read it from the RIGHT, skip every address that is itself a trusted proxy, and take the first other one. The right-hand
     entries were added by our own proxies; anything a client put on the left is never reached. If every entry is trusted (a client inside the private network), the leftmost.
  3. Otherwise, if X-Real-IP is a valid address: that.
  4. Otherwise the peer (and one WARNING per process: a trusted proxy that sends no address means every student will look like one client).
"""
import ipaddress
import json
import logging
import os

DEFAULT_CIDRS = "172.16.0.0/12,10.0.0.0/8,192.168.0.0/16,fc00::/7"
log = logging.getLogger("anatovision.clientip")
_parsed = {"raw": None, "nets": ()}
_warned = {"missing": False, "bad_cidr": set()}


def trusted_networks():
    """-> a tuple of ip_network objects from TRUSTED_PROXY_CIDRS (default: private Docker ranges). A bad entry is logged once (by name) and skipped, never fatal."""
    raw = os.environ.get("TRUSTED_PROXY_CIDRS")
    raw = DEFAULT_CIDRS if raw is None else raw
    if raw == _parsed["raw"]:
        return _parsed["nets"]
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            if part not in _warned["bad_cidr"]:
                _warned["bad_cidr"].add(part)
                log.warning(json.dumps({"event": "trusted_proxy_cidr_ignored", "entry": part[:64]}))
    _parsed.update(raw=raw, nets=tuple(nets))
    return _parsed["nets"]


def _ip(text):
    try:
        return ipaddress.ip_address((text or "").strip().strip("[]"))
    except ValueError:
        return None


def _is_trusted(addr, nets):
    return addr is not None and any(addr.version == n.version and addr in n for n in nets)


def client_ip(request):
    """-> the client's address as text, or "?" when the request has none."""
    peer = request.client.host if request.client else None
    peer_ip = _ip(peer)
    nets = trusted_networks()
    if not _is_trusted(peer_ip, nets):
        return peer or "?"
    xff = request.headers.get("x-forwarded-for", "")
    entries = [e.strip() for e in xff.split(",") if e.strip()]
    if entries:
        parsed = [(e, _ip(e)) for e in entries]
        for text, addr in reversed(parsed):
            if addr is None:                               # garbage in the chain: stop believing it from here to the left
                break
            if not _is_trusted(addr, nets):
                return str(addr)
        else:
            if parsed and parsed[0][1] is not None:
                return str(parsed[0][1])
    real = _ip(request.headers.get("x-real-ip", ""))
    if real is not None:
        return str(real)
    if not _warned["missing"]:
        _warned["missing"] = True
        log.warning(json.dumps({"event": "proxy_sent_no_client_address",
                                "detail": "a trusted proxy connected without X-Forwarded-For or X-Real-IP: every student will count as one address for the login limit. "
                                          "Check the proxy's proxy_set_header lines (docs/DEPLOY_DOCKER.md)."}))
    return peer or "?"
