"""Client-address helpers."""

import ipaddress


def in_networks(address: str | None, cidrs: str) -> bool:
    """True when ``address`` falls inside any of the comma-separated CIDRs."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return False
    return any(ip in ipaddress.ip_network(c.strip(), strict=False) for c in cidrs.split(",") if c.strip())


def forwarded_client(peer: str | None, forwarded_for: str, trusted: str) -> str | None:
    """The real client behind trusted proxies: walk X-Forwarded-For from the
    right and stop at the first hop we do not control. Anything further left is
    client-supplied and worthless.
    """
    if not trusted or not in_networks(peer, trusted):
        return peer
    client = peer
    for hop in reversed([h.strip() for h in forwarded_for.split(",") if h.strip()]):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            break
        client = hop
        if not in_networks(hop, trusted):
            break
    return client
