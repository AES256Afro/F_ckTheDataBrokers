"""Fetching an address a person typed, without letting it reach the server's own network. The name is looked up once,
every address it gives must be a public one, and the connection goes to the address that was checked, so a name that
changes its answer between the check and the connection (DNS rebinding) gets nowhere. Redirects are followed by hand
and each one is checked the same way."""

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit

from fuck_data_brokers import errors

MOST = 2 * 1024 * 1024
HOPS = 4


def public_ip(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as problem:
        raise errors.Oops('The name ' + host + ' could not be looked up: ' + str(problem)[:120]) from None
    addresses = [ipaddress.ip_address(info[4][0].split('%')[0]) for info in found]
    if not addresses:
        raise errors.Oops('The name ' + host + ' has no address.')
    for ip in addresses:
        if not ip.is_global or ip.is_multicast:
            raise errors.Oops(host + ' points into a private or local network, which this server does not visit.')
    return str(addresses[0])


class Pinned(http.client.HTTPSConnection):
    """A connection to the checked address, with the name kept for the Host header and the certificate check."""

    def __init__(self, host, ip, port, secure, timeout):
        context = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=context)
        self.ip, self.secure, self.certificate = ip, secure, None

    def connect(self):
        sock = socket.create_connection((self.ip, self.port), self.timeout)
        if self.secure:
            sock = self._context.wrap_socket(sock, server_hostname=self.host)
            self.certificate = sock.getpeercert()
        self.sock = sock


def fetch(url, timeout=15, method='GET', headers=None):
    """GET a public page. Returns status, final address, headers (lower-case names), body (up to 2 MB), time taken in
    milliseconds and the certificate of the last hop if it was https."""
    started = time.monotonic()
    for _ in range(HOPS + 1):
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
            raise errors.Oops('Give an address that starts with http:// or https://, with no password in it.')
        secure = parts.scheme == 'https'
        port = parts.port or (443 if secure else 80)
        connection = Pinned(parts.hostname, public_ip(parts.hostname, port), port, secure, timeout)
        try:
            connection.request(method, (parts.path or '/') + ('?' + parts.query if parts.query else ''),
                               headers={'User-Agent': 'fdb-web website check', 'Accept': 'text/html,*/*', **(headers or {})})
            answer = connection.getresponse()
            body = answer.read(MOST) if method != 'HEAD' else b''
            found = {name.lower(): value for name, value in answer.getheaders()}
            certificate = connection.certificate
        except ssl.SSLCertVerificationError as problem:
            raise errors.Oops('The certificate of ' + parts.hostname + ' is not valid: ' + (problem.verify_message or str(problem))[:160]) from None
        except (OSError, http.client.HTTPException) as problem:
            raise errors.Oops(parts.hostname + ' could not be reached: ' + (str(problem) or type(problem).__name__)[:160]) from None
        finally:
            connection.close()
        if answer.status in (301, 302, 303, 307, 308) and found.get('location'):
            url = urljoin(url, found['location'])
            continue
        return {'status': answer.status, 'url': url, 'headers': found, 'body': body, 'ms': int((time.monotonic() - started) * 1000), 'certificate': certificate}
    raise errors.Oops('Too many redirects.')
