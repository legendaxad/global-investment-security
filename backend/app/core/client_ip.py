"""The real client IP behind our own proxies.

Production chain: client -> Nginx -> web (Next.js BFF) -> backend.
Nginx replaces X-Forwarded-For / X-Real-IP with the TCP peer address; the BFF reads only
X-Real-IP and sends it here as a single-entry X-Forwarded-For.

We accept that header only when BOTH are true:
  * TRUST_PROXY_HEADERS=true, and
  * the direct TCP peer is inside TRUSTED_PROXY_CIDRS (the internal Docker network).
Anything else (a client calling us directly, a bad value) falls back to the peer address.
uvicorn runs with --no-proxy-headers, so this is the only place the header is read.
"""

from ipaddress import IPv4Network, IPv6Network, ip_address

MAX_HEADER_LENGTH = 256


def parse_ip(value: str | None) -> str | None:
    """A normalized IPv4/IPv6 address, or None if `value` isn't one."""
    if not value:
        return None
    try:
        return str(ip_address(value.strip()))
    except ValueError:
        return None


def resolve_client_ip(
    peer: str | None,
    forwarded_for: str | None,
    *,
    trust_proxy_headers: bool,
    trusted_cidrs: list[IPv4Network | IPv6Network],
) -> str | None:
    if not trust_proxy_headers or not forwarded_for or peer is None:
        return peer
    peer_ip = parse_ip(peer)
    if peer_ip is None or not any(ip_address(peer_ip) in net for net in trusted_cidrs):
        return peer
    if len(forwarded_for) > MAX_HEADER_LENGTH:
        return peer
    # The rightmost entry is the one our trusted hop (the BFF) wrote; it sends exactly one.
    return parse_ip(forwarded_for.split(",")[-1]) or peer
