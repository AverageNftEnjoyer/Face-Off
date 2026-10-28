#!/usr/bin/env python3
"""
netsafe.py -- server-side HTTP with a fixed list of hosts (docs/security/14-ssrf.md).

A fetch whose URL comes from data (a Liquipedia `thumburl`) or that carries a secret (the
GitHub token, the OpenAI key) goes through open(), which:

  * allows https only, to a host in the caller's `hosts` (exact names), with no user:password@;
  * cannot open file:, ftp:, data: or http: at all: the opener is built from HTTPSHandler alone,
    not urllib's default build_opener() (which adds file, ftp, data and http handlers) and with
    no proxy handler;
  * follows a redirect only to the same scheme and host (at most MAX_REDIRECTS), so a header such
    as Authorization never travels to another server and a redirect cannot reach an internal
    address;
  * reads at most `max_bytes` when given (a hostile server cannot send gigabytes).

    with netsafe.open(url, {"liquipedia.net"}, headers={...}, timeout=60) as r:
        data = r.read()

Refusals raise NetRefused (a ValueError) before any connection is made. HTTP errors are
urllib.error.HTTPError as with urlopen. Stdlib only.
"""
import urllib.error
import urllib.request
from urllib.parse import urlsplit

MAX_REDIRECTS = 3


class NetRefused(ValueError):
    """The URL is not https to an allowed host (or a redirect left it)."""


def check(url, hosts):
    """Raise NetRefused unless `url` is https to one of `hosts`, with no credentials in it."""
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
        port = u.port
    except ValueError:
        raise NetRefused(f"not a URL: {url[:80]!r}") from None
    if u.scheme != "https":
        raise NetRefused(f"only https is fetched, not {u.scheme or 'no scheme'!r}: {url[:80]!r}")
    if u.username is not None or u.password is not None:
        raise NetRefused(f"credentials in the URL: {host!r}")
    if host not in {h.lower() for h in hosts}:
        raise NetRefused(f"host {host!r} is not one this fetch may reach ({', '.join(sorted(hosts))})")
    if port not in (None, 443):
        raise NetRefused(f"port {port} is not 443: {host!r}")
    return host


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to https on the same host as the request, at most MAX_REDIRECTS."""
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = (urlsplit(req.full_url).hostname or "").lower()
        check(newurl, {host})          # NetRefused for another host, http:, file: ...
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build():
    od = urllib.request.OpenerDirector()
    for h in (urllib.request.UnknownHandler(), urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(),
              _SameHostRedirect(), urllib.request.HTTPErrorProcessor()):
        od.add_handler(h)
    return od


_OPENER = _build()


def _open(req, timeout):
    """The one place a request leaves this process (the tests replace it)."""
    return _OPENER.open(req, timeout=timeout)


class _Capped:
    """A response whose read() stops at max_bytes."""

    def __init__(self, r, cap):
        self._r, self._cap = r, cap

    def read(self, n=-1):
        data = self._r.read(self._cap + 1 if n is None or n < 0 else min(n, self._cap + 1))
        if len(data) > self._cap:
            raise NetRefused(f"response over {self._cap} bytes")
        return data

    def __getattr__(self, k):
        return getattr(self._r, k)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._r.close()


def open(url, hosts, headers=None, data=None, method=None, timeout=60, max_bytes=None):  # noqa: A001
    """urlopen for `url` if it is https to one of `hosts` (and every redirect stays on its host)."""
    check(url, hosts)
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    r = _open(req, timeout)
    return _Capped(r, max_bytes) if max_bytes else r
