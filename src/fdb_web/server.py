"""The web server: the page, its JSON API, sign-in, and a weekly routine for whoever turned it on. Standard library only."""

import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from fuck_data_brokers import VERSION as TOOL_VERSION, errors

from . import VERSION, actions, agent, auth, exposure, llm, notify, people, scam, settings, watch

STATIC = Path(__file__).resolve().parent / 'static'
FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
         '/app.css': ('app.css', 'text/css; charset=utf-8'), '/icon.svg': ('icon.svg', 'image/svg+xml')}
MAX_BODY = 1024 * 1024
BIG_BODY = 32 * 1024 * 1024  # a backup being restored, from someone already signed in
IMPORT_BODY = 6 * 1024 * 1024  # a broker list of up to 4 MB, sent as base64
COOKIE = 'fdb_session'
PERSON_ACTION = re.compile(r'/api/p/(p-[0-9a-f]{8})/([a-z_]{1,40})')
PERSON_CHANGE = re.compile(r'/api/people/(p-[0-9a-f]{8})/(remove|rename)')
HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
                               "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY', 'Cache-Control': 'no-store',
    'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Resource-Policy': 'same-origin', 'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
}


class Handler(BaseHTTPRequestHandler):
    server_version = 'fdb-web'
    sys_version = ''
    timeout = 60  # a client that stops sending mid-request does not hold a thread for ever

    # Plumbing ---------------------------------------------------------------------------------------------------

    def log_request(self, code='-', size='-'):
        if self.server.quiet:
            return
        print('%s %s %s' % (self.command, urlsplit(self.path).path[:120], code), file=sys.stderr, flush=True)

    def log_message(self, format, *args):  # nothing a request carries is written anywhere else
        pass

    def send(self, status, body, kind='application/json; charset=utf-8', cookie=None):
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        if cookie is not None:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def json(self, status, payload, cookie=None):
        self.send(status, json.dumps(payload, ensure_ascii=False).encode('utf-8'), cookie=cookie)

    def token(self):
        for part in self.headers.get('Cookie', '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == COOKIE and value:
                return value
        return ''

    def signed_in(self):
        return self.server.gate.valid(self.token())

    def cookie(self, value, seconds):
        secure = '; Secure' if self.server.secure_cookie or self.headers.get('X-Forwarded-Proto', '').lower() == 'https' else ''
        return COOKIE + '=' + value + '; Path=/; HttpOnly; SameSite=Strict; Max-Age=' + str(seconds) + secure

    def same_origin(self):
        """A change is only taken from this site's own page: the page sends a header no plain form or link can, and a
        browser that names the page's origin must name this host."""
        if self.headers.get('X-FDB-Request') != '1':
            return False
        if self.headers.get('Sec-Fetch-Site', 'same-origin') not in ('same-origin', 'none'):
            return False
        origin = self.headers.get('Origin')
        if origin is None:
            return True
        parts = urlsplit(origin)
        return parts.scheme in ('http', 'https') and parts.netloc == self.headers.get('Host', '')

    def body(self, most=MAX_BODY):
        if self.headers.get('Transfer-Encoding'):
            raise errors.Oops('Send the request with a length.')
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError:
            raise errors.Oops('Send the request with a length.') from None
        if length < 0 or length > most:
            raise errors.Oops('That is too much to send at once.')
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode('utf-8')) if raw else {}
        except (UnicodeDecodeError, ValueError, RecursionError):  # RecursionError: arrays nested thousands deep
            raise errors.Oops('That was not JSON.') from None
        if not isinstance(data, dict):
            raise errors.Oops('That was not a request.')
        return data

    # Routes ----------------------------------------------------------------------------------------------------

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/healthz':
            return self.send(200, b'ok', 'text/plain; charset=utf-8')
        if path in self.server.files:
            body, kind = self.server.files[path]
            return self.send(200, body, kind)
        if path == '/api/session':
            return self.json(200, {'signed_in': self.signed_in(), 'version': VERSION, 'tool_version': TOOL_VERSION})
        if path in ('/api/people', '/api/settings'):
            if not self.signed_in():
                return self.json(401, {'error': 'Sign in first.'})
            return self.json(200, {'people': people.listing()} if path == '/api/people' else settings.public())
        return self.json(404, {'error': 'Not found.'})

    def do_POST(self):
        path = urlsplit(self.path).path
        if not path.startswith('/api/'):
            return self.json(404, {'error': 'Not found.'})
        if not self.same_origin():
            return self.json(403, {'error': 'Changes are only taken from this site\'s own page.'})
        try:
            found = PERSON_ACTION.fullmatch(path)
            big = {'restore': BIG_BODY, 'broker_import': IMPORT_BODY}.get(found.group(2)) if found and self.signed_in() else None
            args = self.body(big or MAX_BODY)
            if path == '/api/login':
                token = self.server.gate.sign_in(args.get('password'), self.client_address[0])
                return self.json(200, {'signed_in': True}, cookie=self.cookie(token, auth.SESSION_SECONDS))
            if path == '/api/logout':
                self.server.gate.sign_out(self.token())
                return self.json(200, {'signed_in': False}, cookie=self.cookie('', 0))
            if not self.signed_in():
                return self.json(401, {'error': 'Sign in first.'})
            return self.json(200, self.signed_in_post(path, args))
        except errors.Oops as problem:
            return self.json(400, {'error': str(problem)})
        except LookupError:
            return self.json(404, {'error': 'Not found.'})
        except Exception as problem:  # the person gets the reason, the server stays up
            traceback.print_exc(file=sys.stderr)
            return self.json(500, {'error': 'It failed: ' + (str(problem) or type(problem).__name__)[:300]})

    def signed_in_post(self, path, args):
        if path == '/api/people':
            pid = people.create(args.get('label'))
            return {'id': pid, 'people': people.listing()}
        if path == '/api/password-check':
            return actions.leak_check(args.get('password'))
        if path == '/api/settings':
            return settings.save(args)
        if path == '/api/settings/models':
            return {'models': llm.models()}
        if path == '/api/settings/test':
            problem = notify.send('Test from F*ck The Data Brokers', 'Notifications reach you. They carry counts only.')
            if problem:
                raise errors.Oops(problem)
            return {'sent': True}
        found = PERSON_CHANGE.fullmatch(path)
        if found:
            pid, change = found.groups()
            if change == 'remove':
                people.remove(pid, args.get('confirm'))
            else:
                people.folder(pid)
                people.update_meta(pid, label=people.clean_label(args.get('label')))
            return {'people': people.listing()}
        found = PERSON_ACTION.fullmatch(path)
        if not found or found.group(2) not in actions.ACTIONS and found.group(2) not in OUTSIDE:
            raise LookupError(path)
        pid, name = found.groups()
        people.folder(pid)
        given = args.get('args') if isinstance(args.get('args'), dict) else {}
        if name in OUTSIDE:
            return OUTSIDE[name](pid, given)
        return actions.run(pid, name, given)


# Work that waits on a language model or another site runs outside the tool's lock, so nobody else waits on it.
OUTSIDE = {**agent.ACTIONS, **exposure.ACTIONS, **scam.ACTIONS, **watch.ACTIONS, 'broker_import': actions.import_file}


def load_files():
    return {path: ((STATIC / name).read_bytes(), kind) for path, (name, kind) in FILES.items()}


def site_password(root):
    """FDB_WEB_PASSWORD, or one made on first start and kept in a file only the server's account can read."""
    given = os.environ.get('FDB_WEB_PASSWORD', '')
    if given:
        if len(given) < 8:
            sys.exit('FDB_WEB_PASSWORD must be at least 8 characters.')
        return given
    file = Path(root) / 'web-password'
    if not file.exists():
        file.touch(mode=0o600)
        people.closed(file, 0o600)
        file.write_text(secrets.token_urlsafe(18), encoding='utf-8')
    print('FDB_WEB_PASSWORD is not set, so the site password is the one in ' + str(file), file=sys.stderr, flush=True)
    return file.read_text(encoding='utf-8').strip()


def scheduler(days, stop, watch_hours=6, mail_hours=24):
    """Every half hour: for each person who turned the routine on and is due, refresh the list, write letters and
    reminders, then a notification with counts. It reads the mailbox and sends only with an app password the person
    chose to keep in memory, and only if they allowed each. Between weekly runs, mailboxes with a kept password are
    read every `mail_hours` for whoever allowed reading. Watched websites are checked every `watch_hours`, and a
    listing scan runs weekly for whoever turned it on."""
    wait = 60
    while not stop.wait(wait):
        wait = 1800
        for entry in people.listing():
            pid, label = entry['id'], entry['label']
            data = people.meta(pid)
            new_listings = 0
            if data.get('exposure_auto') and time.time() - data.get('last_exposure', 0) >= days * 86400:
                people.update_meta(pid, last_exposure=int(time.time()))
                try:
                    new_listings = exposure.weekly(pid)
                except Exception as problem:
                    print('listing scan failed: ' + (str(problem) or type(problem).__name__)[:200], file=sys.stderr, flush=True)
            if watch_hours > 0:
                try:
                    changed = watch.due(pid, watch_hours)
                except Exception as problem:
                    changed = []
                    print('website check failed: ' + (str(problem) or type(problem).__name__)[:200], file=sys.stderr, flush=True)
                if changed:
                    notify.send('Website watch for ' + label, '\n'.join(changed))
            weekly = data.get('auto') and time.time() - data.get('last_auto', 0) >= days * 86400
            # The weekly run reads the mailboxes itself, first, so a separate read is only for the days between.
            if (not weekly and mail_hours > 0 and data.get('auto_read') and actions.kept_any(pid)
                    and time.time() - data.get('last_mail_sync', 0) >= mail_hours * 3600):
                try:
                    synced = actions.run(pid, 'mail_sync', {}, internal=True)
                except Exception as problem:
                    people.update_meta(pid, last_mail_sync=int(time.time()), last_mail_result='Not read: ' + (str(problem) or type(problem).__name__)[:200])
                else:
                    if synced['replies']:
                        notify.send('Replies for ' + label, str(synced['replies']) + ' new ' + ('reply' if synced['replies'] == 1 else 'replies')
                                    + ' read from the mailbox. Open the site to see them.')
            if not weekly:
                if new_listings:
                    notify.send('Exposure for ' + label, str(new_listings) + ' new listings on people-search sites. Open the Exposure page.')
                continue
            try:
                done = actions.run(pid, 'scheduled', {}, internal=True)
            except Exception as problem:
                people.update_meta(pid, last_auto=int(time.time()), last_auto_result='Did not run: ' + (str(problem) or type(problem).__name__)[:200])
                notify.send('Data broker requests for ' + label, 'The weekly run failed. Open the site to see why.')
                continue
            title, message = notify.digest(label, done, done['overview'])
            if new_listings:
                message += '\n' + str(new_listings) + ' new listings on people-search sites.'
            notify.send(title, message)


def make_server(root, password, bind='127.0.0.1', port=8080, secure_cookie=False, quiet=False):
    people.configure(root)
    server = ThreadingHTTPServer((bind, port), Handler)
    server.daemon_threads = True
    server.quiet = quiet
    server.gate = auth.Gate(password)
    server.files = load_files()
    server.secure_cookie = secure_cookie
    return server


def main():
    root = os.environ.get('FDB_WEB_DATA') or str(Path.home() / '.fuck_data_brokers_web')
    Path(root).mkdir(parents=True, exist_ok=True)
    people.configure(root)
    try:
        port = int(os.environ.get('FDB_WEB_PORT') or 8080)
        days = int(os.environ.get('FDB_AUTO_DAYS') or 7)
        watch_hours = int(os.environ.get('FDB_WATCH_HOURS') or 6)
        mail_hours = int(os.environ.get('FDB_MAIL_HOURS') or 24)
    except ValueError:
        sys.exit('FDB_WEB_PORT, FDB_AUTO_DAYS, FDB_WATCH_HOURS and FDB_MAIL_HOURS must be whole numbers.')
    server = make_server(root, site_password(root), os.environ.get('FDB_WEB_BIND') or '127.0.0.1', port, os.environ.get('FDB_WEB_SECURE_COOKIE') == '1')
    stop = threading.Event()
    if days > 0:
        threading.Thread(target=scheduler, args=(days, stop, watch_hours, mail_hours), daemon=True, name='routine').start()
    print('fdb-web ' + VERSION + ' (tool ' + TOOL_VERSION + ') on ' + server.server_address[0] + ':' + str(server.server_address[1]) + ', data in ' + root, file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
