"""Portal URL helpers. Pure logic, no QGIS imports."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def normalize_portal_url(url: str) -> str:
    """The portal URL as stored: trimmed, without trailing slashes."""
    return (url or "").strip().rstrip("/")


def same_portal(a: str, b: str) -> bool:
    """True when two portal URLs name the same portal (trailing slashes ignored)."""
    return normalize_portal_url(a) == normalize_portal_url(b)


def is_insecure_url(url: str) -> bool:
    """True for a plain ``http://`` URL whose host is not the local machine.

    The API key travels in a request header, so over plain HTTP it can be read
    on the network; on localhost that is not a concern.
    """
    parts = urlsplit(normalize_portal_url(url))
    if parts.scheme.lower() != "http":
        return False
    host = (parts.hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True
