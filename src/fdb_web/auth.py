"""One password for the site, set by whoever installs it. Sessions are kept in memory, so a restart signs everyone out."""

import hmac
import secrets
import threading
import time

from fuck_data_brokers import errors

SESSION_SECONDS = 12 * 3600
TRIES, PAUSE = 5, 60  # wrong passwords in a row from one address, and the seconds it then waits


class Gate:
    def __init__(self, password):
        self.password = password.encode('utf-8')
        self.sessions = {}
        self.failures = {}
        self.lock = threading.Lock()

    def sign_in(self, offered, address):
        now = time.monotonic()
        with self.lock:
            count, until = self.failures.get(address, (0, 0))
            if until > now:
                raise errors.Oops('Too many wrong passwords. Wait a minute and try again.')
            if not isinstance(offered, str) or not hmac.compare_digest(offered.encode('utf-8'), self.password):
                count += 1
                self.failures[address] = (0, now + PAUSE) if count >= TRIES else (count, 0)
                if len(self.failures) > 10000:  # a flood of addresses cannot grow this without end
                    self.failures = {key: value for key, value in self.failures.items() if value[1] > now}
                raise errors.Oops('That is not the password.')
            self.failures.pop(address, None)
            token = secrets.token_urlsafe(32)
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            self.sessions[token] = now + SESSION_SECONDS
            return token

    def valid(self, token):
        if not token:
            return False
        with self.lock:
            expiry = self.sessions.get(token)
            if expiry is None:
                return False
            if expiry <= time.monotonic():
                self.sessions.pop(token, None)
                return False
            return True

    def sign_out(self, token):
        with self.lock:
            self.sessions.pop(token, None)
