#!/usr/bin/env python3
"""
PPT Master - Public HTTP Helpers

Validate user-selected HTTP(S) URLs, redirects and socket targets for the
web converter and direct image downloads.

Usage:
    Import public_http from a script in this directory.

Examples:
    public_http.get("https://example.org/photo.jpg", timeout=30)

Dependencies:
    requests, urllib3
"""

from __future__ import annotations

import ipaddress
import socket
import sys
import unicodedata
from functools import partial
from urllib.parse import urljoin, urlparse

import requests
from urllib3.util import parse_url


class UnsafeUrlError(ValueError):
    """Reject a URL that cannot be verified as a public HTTP(S) target."""


_NON_PUBLIC_IPV4_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "0.0.0.0/8", "100.64.0.0/10", "240.0.0.0/4",
))


def check_url_characters(url: str) -> None:
    """Reject characters clients could strip or reinterpret before parsing."""
    if "\\" in url or any(char.isspace() or unicodedata.category(char) == "Cc" for char in url):
        raise UnsafeUrlError("Refusing URL containing backslash, whitespace, or control characters")


def prepare_url(url: str) -> str:
    """Return the client's URL only when both parsers agree on its hostname."""
    check_url_characters(url)
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise UnsafeUrlError("Only HTTP(S) URLs with a hostname are allowed")
        prepared = requests.PreparedRequest()
        prepared.prepare_url(url, None)
        hostname = parse_url(prepared.url).host
        # The raw hostname must survive preparation unchanged, so a host the
        # client decodes differently (percent-encoded labels) is refused. An IDN
        # host legitimately becomes punycode; compare its IDNA form. urllib3
        # keeps IPv6 brackets; urlparse does not.
        raw_host = parsed.hostname
        if not raw_host.isascii():
            try:
                raw_host = raw_host.encode("idna").decode("ascii")
            except UnicodeError as exc:
                raise UnsafeUrlError(f"Invalid internationalized hostname: {exc}") from exc
        if not hostname or raw_host.lower() != hostname.strip("[]").lower():
            raise UnsafeUrlError("Refusing URL with inconsistent parsed hostnames")
        return prepared.url
    except (ValueError, requests.exceptions.RequestException) as exc:
        if isinstance(exc, UnsafeUrlError):
            raise
        raise UnsafeUrlError(f"Invalid URL: {exc}") from exc


def _resolve_public_addresses(hostname: str, *, allow_private_hosts: bool = False) -> list:
    """Resolve once and validate every address before any socket is created."""
    try:
        addresses = [ipaddress.ip_address(hostname)]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(info[4][0])
                for info in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
            ]
        except (OSError, ValueError) as exc:
            raise UnsafeUrlError(f"Cannot validate URL hostname {hostname}: {exc}") from exc
    if not addresses:
        raise UnsafeUrlError(f"Cannot resolve URL hostname {hostname}")
    if allow_private_hosts:
        return addresses
    for address in addresses:
        scoped = getattr(address, "scope_id", None)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        if (address.is_loopback or address.is_link_local
                or address.is_private or address.is_unspecified
                or address.is_multicast or address.is_reserved
                or scoped
                or any(address in network for network in _NON_PUBLIC_IPV4_NETWORKS)):
            raise UnsafeUrlError(
                f"Refusing non-public URL target: {hostname} resolves to {address}. Use a public URL. "
                "If a TUN/Fake-IP proxy or intranet DNS resolves a trusted host here, bypass Fake-IP "
                "for that domain or pass --allow-private-hosts when explicitly trusted "
                "(default public mode disables environment proxies)."
            )
    return list(dict.fromkeys(addresses))


def validate_url(url: str, *, allow_private_hosts: bool = False) -> tuple[str, list]:
    """Return the prepared URL and its validated addresses for transport use."""
    prepared = prepare_url(url)
    hostname = parse_url(prepared).host.strip("[]")
    return prepared, _resolve_public_addresses(hostname, allow_private_hosts=allow_private_hosts)


class _PublicConnectionMixin:
    """Keep urllib3's hostname/TLS handling but connect only to checked IPs."""

    def _new_conn(self):
        from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
        from urllib3.util import Timeout

        addresses = _resolve_public_addresses(self._dns_host)
        error = None
        for address in addresses:
            sock = None
            try:
                family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
                sock = socket.socket(family, socket.SOCK_STREAM)
                for option in self.socket_options or ():
                    sock.setsockopt(*option)
                if self.timeout is not Timeout.DEFAULT_TIMEOUT:
                    sock.settimeout(self.timeout)
                if self.source_address:
                    sock.bind(self.source_address)
                # Numeric addresses go straight to connect; no second DNS lookup.
                sock.connect((str(address), self.port))
                sys.audit("http.client.connect", self, self.host, self.port)
                return sock
            except OSError as exc:
                error = exc
                if sock is not None:
                    sock.close()
        if isinstance(error, socket.timeout):
            raise ConnectTimeoutError(self, f"Connection to {self.host} timed out") from error
        raise NewConnectionError(self, f"Failed to establish a new connection: {error}") from error


def _public_http_adapter():
    """Build isolated pools without patching requests or urllib3 globally."""
    from urllib3.connection import HTTPConnection, HTTPSConnection
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

    class PublicHTTPConnection(_PublicConnectionMixin, HTTPConnection):
        pass

    class PublicHTTPSConnection(_PublicConnectionMixin, HTTPSConnection):
        pass

    class PublicHTTPConnectionPool(HTTPConnectionPool):
        ConnectionCls = PublicHTTPConnection

    class PublicHTTPSConnectionPool(HTTPSConnectionPool):
        ConnectionCls = PublicHTTPSConnection

    adapter = requests.adapters.HTTPAdapter()
    adapter.poolmanager.pool_classes_by_scheme = {
        "http": PublicHTTPConnectionPool,
        "https": PublicHTTPSConnectionPool,
    }
    return adapter


def _validate_response_redirect(response, *, allow_private_hosts: bool, **kwargs) -> None:
    """Check requests redirects before its redirect engine sends the next hop."""
    try:
        response_url, _ = validate_url(response.url, allow_private_hosts=allow_private_hosts)
        if response.is_redirect:
            # Match requests' decoding of the HTTP Location header.
            location = response.headers["location"].encode("latin1").decode("utf8")
            check_url_characters(location)
            next_url, _ = validate_url(
                urljoin(response_url, location), allow_private_hosts=allow_private_hosts,
            )
            response.headers["location"] = next_url
    except UnsafeUrlError:
        response.close()
        raise


def get(
    url: str,
    *,
    headers: dict | None = None,
    timeout: float | None = None,
    verify: bool = True,
    stream: bool = False,
    allow_private_hosts: bool = False,
) -> requests.Response:
    """Fetch via requests and validate each hop under the same host policy."""
    url, _ = validate_url(url, allow_private_hosts=allow_private_hosts)
    redirect_hook = partial(_validate_response_redirect, allow_private_hosts=allow_private_hosts)
    with requests.Session() as session:
        if not allow_private_hosts:
            session.trust_env = False
            adapter = _public_http_adapter()
            session.mount("http://", adapter)
            session.mount("https://", adapter)
        response = session.get(
            url, headers=headers, timeout=timeout, verify=verify, stream=stream,
            hooks={"response": redirect_hook},
        )
    try:
        validate_url(response.url, allow_private_hosts=allow_private_hosts)
    except UnsafeUrlError:
        response.close()
        raise
    return response
