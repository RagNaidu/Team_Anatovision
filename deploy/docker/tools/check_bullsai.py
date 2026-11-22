"""Can THIS container reach the BullsAI gateway?  Checks the network path step by step and says in plain English what to tell UBIT if it cannot.

  docker compose exec backend python tools/check_bullsai.py              # DNS, TCP, TLS only: no model call, no cost, sends nothing but a TLS handshake
  docker compose exec backend python tools/check_bullsai.py --request    # also ONE tiny request ("Reply with the word ok", 5 tokens): one real gateway call

Reads BULLSAI_BASE_URL and BULLSAI_API_KEY from the container's environment. Prints the HOST NAME of the gateway (that is not secret), never the key, never a full URL with a path.
Exit code 0 = everything checked passed, 1 = something failed.
"""
import socket
import ssl
import sys
import time
from urllib.parse import urlparse

sys.path.insert(0, "/app")

TELL_UBIT = {
    "env": "Nothing to tell UBIT yet: BULLSAI_BASE_URL (and BULLSAI_API_KEY) are not set in .env.production. Fill them in and run `docker compose up -d` again.",
    "dns": ("Tell UBIT: \"Our server cannot look up the name of the BullsAI gateway ({host}). Is that name only visible from the campus network or the VPN? Can you give us "
            "a name or an address that works from outside, or allow our server's address?\""),
    "tcp": ("Tell UBIT: \"Our server can find {host} but cannot connect to it on port {port} (timed out or refused). Please allow connections from our server's public IP address "
            "(you can read it on the DigitalOcean page for the server) to {host} on port {port}.\""),
    "tls": ("Tell UBIT: \"We connect to {host} but the secure (TLS) handshake fails: {detail}. Which certificate authority signs the gateway's certificate? If it is a "
            "UB-internal one, please send us its certificate so we can add it to our server.\""),
    "auth": ("Tell UBIT: \"The gateway answered but refused our key (HTTP {status}). Please check that the key was issued for this service and is not expired, and whether it is "
             "tied to an IP address (ours is the server's public IP).\""),
    "rate": "Tell UBIT: \"The gateway answered HTTP 429 (too many requests) on a single request. What is the limit for our key (requests in flight and per minute)?\"",
    "model": "Tell UBIT: \"The gateway answered, but it does not know the model name we asked for. Which model names are enabled for our key?\"",
    "other": "Tell UBIT: \"The gateway answered HTTP {status} to a tiny test request. Can you look at what that means for our key?\"",
}


def line(ok, text):
    print(("  [ok]   " if ok else "  [FAIL] ") + text)


def what(kind, **kw):
    print("\nWHAT TO TELL UBIT\n  " + TELL_UBIT[kind].format(**kw))


def parse_target(url):
    parsed = urlparse(url or "")
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, host, port


def check_network(host, port, tls=True, timeout=8.0):
    """-> ("ok", detail) or (kind, detail) with kind in dns | tcp | tls. Prints one line per step."""
    t = time.time()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        line(False, f"DNS: cannot look up {host} ({exc.strerror or exc})")
        return "dns", str(exc)
    addrs = sorted({i[4][0] for i in infos})
    line(True, f"DNS: {host} -> {len(addrs)} address(es) in {time.time() - t:.2f} s")
    t = time.time()
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        line(False, f"TCP: cannot connect to {host}:{port} within {timeout:.0f} s ({type(exc).__name__})")
        return "tcp", type(exc).__name__
    line(True, f"TCP: connected to {host}:{port} in {time.time() - t:.2f} s")
    if not tls:
        sock.close()
        return "ok", ""
    t = time.time()
    try:
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(sock, server_hostname=host) as s:
            cert = s.getpeercert()
            line(True, f"TLS: handshake ok ({s.version()}) in {time.time() - t:.2f} s, certificate valid until {cert.get('notAfter', '?')}")
    except ssl.SSLError as exc:
        sock.close()
        reason = getattr(exc, "reason", None) or type(exc).__name__
        line(False, f"TLS: handshake failed ({reason})")
        return "tls", str(reason)
    except OSError as exc:
        sock.close()
        line(False, f"TLS: handshake failed ({type(exc).__name__})")
        return "tls", type(exc).__name__
    return "ok", ""


def one_request():
    """One tiny real call through the app's own client. -> ("ok", "") or (kind, status)."""
    from src import llm
    try:
        client = llm.make_client()
        t = time.time()
        res = llm.complete(client, "Reply with the single word: ok", [{"role": "user", "content": "ok?"}], 16, llm.default_model())
    except llm.LLMError as exc:
        msg = str(exc).lower()
        status = next((s for s in ("401", "403", "404", "429") if s in msg), "?")
        line(False, f"request: the gateway refused or failed the call ({type(exc).__name__}, {status})")
        kind = {"401": "auth", "403": "auth", "404": "model", "429": "rate"}.get(status, "other")
        return kind, status
    line(True, f"request: one reply in {time.time() - t:.1f} s ({res.input_tokens} tokens in, {res.output_tokens} out)")
    return "ok", ""


def main(argv):
    import os
    url, key = os.environ.get("BULLSAI_BASE_URL", ""), os.environ.get("BULLSAI_API_KEY", "")
    print("BullsAI reachability check")
    scheme, host, port = parse_target(url)
    if not host or not key:
        line(False, "BULLSAI_BASE_URL or BULLSAI_API_KEY is not set in this container's environment")
        what("env")
        return 1
    line(True, f"settings: gateway host {host}, port {port}, key is set ({len(key)} characters, not shown)")
    kind, detail = check_network(host, port, tls=scheme == "https")
    if kind != "ok":
        what(kind, host=host, port=port, detail=detail)
        return 1
    if "--request" in argv:
        kind, status = one_request()
        if kind != "ok":
            what(kind, host=host, port=port, status=status)
            return 1
    else:
        print("  (no model request was sent: add --request to send one tiny test question)")
    print("\nAll checks passed." + ("" if "--request" in argv else " The key itself was not tested."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
