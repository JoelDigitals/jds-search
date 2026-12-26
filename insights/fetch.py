"""Loads pages of foreign domains without ever reaching the internal network."""
import ipaddress
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

MAX_BYTES = 2_000_000
MAX_SECONDS = 8
AGENT = "Mozilla/5.0 (compatible; SiteCheck/1.0)"


class FetchError(Exception):
    """The message is shown to the user."""


@dataclass
class Page:
    url: str
    status: int
    headers: dict = field(default_factory=dict)
    text: str = ""
    seconds: float = 0
    hops: int = 0

    @property
    def is_html(self):
        return "html" in self.headers.get("content-type", "html")


def public_address(host, port):
    """The connection goes to exactly this checked address, so DNS cannot be switched in between."""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as exc:
        raise FetchError(f"Die Domain {host} wurde nicht gefunden.") from exc
    if not found or not all(ipaddress.ip_address(address).is_global for address in found):
        raise FetchError(f"Die Domain {host} ist nicht öffentlich erreichbar.")
    return sorted(found, key=lambda address: ":" in address)[0]


def _request(url, agent):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host or parts.port not in (None, 80, 443):
        raise FetchError("Diese Adresse kann nicht geprüft werden.")
    host = host.encode("idna").decode()
    port = parts.port or (443 if parts.scheme == "https" else 80)
    options = {"timeout": urllib3.Timeout(connect=4, read=5), "retries": False}
    address = public_address(host, port)
    if parts.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(
            address, port, server_hostname=host, assert_hostname=host, ca_certs=certifi.where(), **options)
    else:
        pool = urllib3.HTTPConnectionPool(address, port, **options)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    start = time.monotonic()
    with pool:
        response = pool.urlopen(
            "GET", urllib3.util.parse_url(target).request_uri, redirect=False, preload_content=False,
            headers={"Host": host, "User-Agent": agent, "Accept": "text/html,*/*;q=0.5",
                     "Accept-Language": "de,en;q=0.5", "Accept-Encoding": "gzip"},
        )
        seconds = time.monotonic() - start
        headers = {key.lower(): value for key, value in response.headers.items()}
        body = b""
        if response.status not in (301, 302, 303, 307, 308):
            for chunk in response.stream(65536, decode_content=True):
                body += chunk
                if len(body) >= MAX_BYTES or time.monotonic() - start > MAX_SECONDS:
                    break
        response.close()
    return response.status, headers, body[:MAX_BYTES], seconds


def fetch(url, agent=AGENT):
    for hops in range(6):
        try:
            status, headers, body, seconds = _request(url, agent)
        except urllib3.exceptions.SSLError as exc:
            raise FetchError("Das HTTPS-Zertifikat ist ungültig.") from exc
        except (urllib3.exceptions.HTTPError, OSError, UnicodeError, ValueError) as exc:
            raise FetchError("Die Website antwortet nicht.") from exc
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            url = urljoin(url, headers["location"])
            continue
        kind = headers.get("content-type", "")
        charset = kind.lower().partition("charset=")[2].split(";")[0].strip("\"' ") or "utf-8"
        try:
            text = body.decode(charset, "replace")
        except LookupError:
            text = body.decode("utf-8", "replace")
        return Page(url, status, headers, text, seconds, hops)
    raise FetchError("Die Website leitet endlos weiter.")
