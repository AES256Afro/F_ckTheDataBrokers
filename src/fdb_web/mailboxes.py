"""The mailboxes a person connects. The main one is the address letters go out from and replies come back to. Up to
three more are only read: when letters go from a new address, brokers still write to the one they hold, and some
send their confirmation links there. Each provider has a guide and its servers filled in, and Proton Mail Bridge's
own certificate can be trusted for its connections. App passwords are never saved: one is typed for a run, or kept
in memory until the server restarts when the person asks."""

import contextlib
import hashlib
import imaplib
import os
import re
import secrets
import smtplib
import socket
import ssl
import time
import types

from fuck_data_brokers import addresses, errors, inbound, outbound

from . import people

MOST = 3
WAIT = 20  # seconds a connection test or certificate fetch waits for a server
GOOGLE = {'gmail.com', 'googlemail.com'}
PROTON = {'proton.me', 'protonmail.com', 'protonmail.ch', 'pm.me'}
EMAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
PEM = re.compile(r'-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----')

# "fill" uses the page's field names. A field left empty on saving takes the provider's server or port.
PROVIDERS = {
    'gmail': {
        'label': 'Gmail',
        'fill': {'smtp_host': 'smtp.gmail.com', 'smtp_port': '587', 'imap_host': 'imap.gmail.com', 'imap_port': '993', 'folders': 'INBOX, [Gmail]/Spam'},
        'steps': [
            'Turn on 2-Step Verification for the Google account, under Security: https://myaccount.google.com/security',
            'Make an app password at https://myaccount.google.com/apppasswords and name it after this site. Google shows it once, as 16 letters: '
            'that is the password this page asks for. Your Google password never goes here.',
            'Nothing to switch on in Gmail itself: IMAP has been on for every personal account since January 2025. For a work or school account, '
            'its administrator may have turned app passwords or IMAP off.',
            'The servers are filled in below. Spam is read too, since Gmail files some brokers\' replies there.',
            'Save, then test the connection with the app password.',
        ],
    },
    'proton': {
        'label': 'Proton Mail, through Proton Mail Bridge',
        'fill': {'smtp_host': 'protonmail-bridge', 'smtp_port': '25', 'imap_host': 'protonmail-bridge', 'imap_port': '143', 'folders': 'INBOX, Spam'},
        'steps': [
            'Proton Mail has no IMAP or SMTP server of its own. Proton Mail Bridge, Proton\'s app for mail programs, provides them, and it comes '
            'only with a paid plan: https://proton.me/mail/bridge',
            'Bridge answers only on the computer it runs on, so run it where this site runs. On a home server, a community Docker image '
            '(not made by Proton) runs it: https://github.com/shenxn/protonmail-bridge-docker',
            'With that image, sign in once: run its init command, type login, then info to see the username and password, then exit. Start it '
            'with the name protonmail-bridge on the same Docker network as this site. The servers below are filled in for that: sending port 25, '
            'reading port 143.',
            'With Bridge on the same computer as this site instead, the server is 127.0.0.1 and Bridge shows its ports (1025 and 1143 unless changed).',
            'The sign-in name is the username Bridge shows, usually your address. The password this page asks for is the one Bridge made for the '
            'mailbox, never your Proton password.',
            'Bridge makes its own certificate, which no public authority vouches for. Fetch it below and save it, or paste the cert.pem that Bridge '
            'exports (Settings, Advanced settings, Export TLS certificates).',
            'Save, then test the connection with the Bridge password.',
        ],
        'note': 'With your own domain on Proton, Proton\'s SMTP submission sends without Bridge: choose Another provider, server smtp.protonmail.ch, '
                'port 587, and a token made under Settings, IMAP/SMTP, SMTP tokens. It only sends: replies are then read through Bridge, or pasted '
                'on the Replies page.',
    },
    'other': {
        'label': 'Another provider',
        'fill': {},
        'steps': [
            'Make an app password in your provider\'s security settings. Most ask for two-step sign-in first, and most refuse your normal '
            'password from a program like this one.',
            'Find its sending (SMTP) and reading (IMAP) servers in its help pages, often under "mail apps" or "IMAP". Sending is usually port 587, '
            'or 465 encrypted from the first byte; reading is port 993.',
            'Outlook.com, Hotmail and Live take only Microsoft\'s own sign-in, so they cannot be connected here. Open each letter in your mail app '
            'instead, and paste replies on the Replies page.',
            'Save, then test the connection.',
        ],
    },
}

# (person, mailbox): the app password for a mailbox other than the main one, kept in memory only.
KEPT = {}


def guess(address):
    domain = addresses.email_domain(address or '')
    return 'gmail' if domain in GOOGLE else 'proton' if domain in PROTON else ''


def tidy(password, provider):
    """Google shows an app password as four groups of four letters; it is the letters that count."""
    return ''.join(password.split()) if provider == 'gmail' else password


def sync_hours():
    try:
        return max(0, int(os.environ.get('FDB_MAIL_HOURS') or 24))
    except ValueError:
        return 24


# Settings -------------------------------------------------------------------------------------------------------

def host(value):
    value = str(value or '').strip().lower().rstrip('.')
    if value and not people.HOST.fullmatch(value):
        raise errors.Oops('That does not look like a server name, such as smtp.example.com.')
    return value


def port(value, what):
    value = str(value or '').strip()
    if value and not (value.isdigit() and 1 <= int(value) <= 65535):
        raise errors.Oops('The ' + what + ' must be a number between 1 and 65535.')
    return value


def sign_in_name(value):
    value = str(value or '').strip()
    if len(value) > 200 or not value.isprintable() or ' ' in value:
        raise errors.Oops('The sign-in name cannot contain spaces.')
    return value


def folder_list(value):
    value = ','.join(name.strip() for name in str(value or '').split(',') if name.strip())
    if len(value) > 500 or not value.isprintable():
        raise errors.Oops('Give folder names separated by commas.')
    return value


def provider_of(args):
    value = str(args.get('provider') or '')
    if value and value not in PROVIDERS:
        raise errors.Oops('Choose a provider from the list.')
    return value


def certificate(value):
    """A pasted or fetched certificate, kept as one clean PEM block: the first one when several are given."""
    value = str(value or '').strip()
    if not value:
        return ''
    found = PEM.search(value)
    if len(value) > 20000 or not found:
        raise errors.Oops('Paste the certificate as text, from -----BEGIN CERTIFICATE----- to -----END CERTIFICATE-----.')
    try:
        pem = ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(found.group(0)))
        context(pem)
    except (ValueError, ssl.SSLError):
        raise errors.Oops('That certificate cannot be read.') from None
    return pem


def fingerprint(pem):
    if not pem:
        return ''
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ':'.join(digest[i:i + 2] for i in range(0, len(digest), 2))


def yes(value):
    return value is True or str(value).lower() in ('1', 'true', 'on')


def clean_main(args):
    provider = provider_of(args)
    fill = PROVIDERS.get(provider, {}).get('fill', {})
    return {'provider': provider, 'smtp_host': host(args.get('smtp_host')) or fill.get('smtp_host', ''),
            'smtp_port': port(args.get('smtp_port'), 'sending port') or fill.get('smtp_port', ''), 'smtp_user': sign_in_name(args.get('smtp_user')),
            'imap_host': host(args.get('imap_host')) or fill.get('imap_host', ''), 'imap_port': port(args.get('imap_port'), 'reading port') or fill.get('imap_port', ''),
            'imap_folders': folder_list(args.get('imap_folders')), 'ssl': '1' if yes(args.get('ssl')) else '', 'tls_cert': certificate(args.get('tls_cert'))}


def save_main(pid, args):
    out = clean_main(args)
    people.update_meta(pid, mail=out)
    return out


def listing(pid):
    found = people.meta(pid).get('mailboxes')
    keys = ('id', 'address', 'provider', 'imap_host', 'imap_port', 'user', 'folders', 'ssl', 'tls_cert')
    return [{key: str(item.get(key) or '') for key in keys} for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def clean_box(args, main_address, others, which=''):
    """One more mailbox to read. Its reading server is the one given, else its provider's, else the one that goes with
    a free provider's address."""
    address = str(args.get('address') or '').strip()
    if len(address) > 200 or not EMAIL.fullmatch(address):
        raise errors.Oops('That does not look like an email address.')
    if address.lower() == str(main_address or '').lower() or any(b['address'].lower() == address.lower() and b['id'] != which for b in others):
        raise errors.Oops('That mailbox is connected already.')
    known = outbound.FREE_MAIL.get(addresses.email_domain(address), '')
    if known == outbound.FREE_MAIL['outlook.com']:
        raise errors.Oops('Outlook.com, Hotmail and Live take only Microsoft\'s own sign-in, so this site cannot read them. Paste their replies on the Replies page.')
    provider = provider_of(args) or guess(address)
    fill = PROVIDERS.get(provider, {}).get('fill', {})
    reading = host(args.get('imap_host')) or fill.get('imap_host', '') or (inbound.reading_server(known) if known else '')
    if not reading:
        raise errors.Oops('Give the reading server (IMAP) for ' + address + '. Its provider\'s help pages list it.')
    return {'id': which or 'm-' + secrets.token_hex(4), 'address': address, 'provider': provider, 'imap_host': reading,
            'imap_port': port(args.get('imap_port'), 'reading port') or fill.get('imap_port', ''), 'user': sign_in_name(args.get('user')),
            'folders': folder_list(args.get('folders')), 'ssl': '1' if yes(args.get('ssl')) else '', 'tls_cert': certificate(args.get('tls_cert'))}


def save_box(pid, args, main_address):
    with people.LOCK:
        boxes, which = listing(pid), str(args.get('id') or '')
        if which and not any(b['id'] == which for b in boxes):
            raise errors.Oops('No such mailbox.')
        if not which and len(boxes) >= MOST:
            raise errors.Oops('Up to ' + str(MOST) + ' other mailboxes can be read.')
        box = clean_box(args, main_address, boxes, which)
        people.update_meta(pid, mailboxes=[box if b['id'] == which else b for b in boxes] + ([] if which else [box]))
        return box


def remove_box(pid, which):
    with people.LOCK:
        boxes = listing(pid)
        if not any(b['id'] == which for b in boxes):
            raise errors.Oops('No such mailbox.')
        people.update_meta(pid, mailboxes=[b for b in boxes if b['id'] != which])
        KEPT.pop((pid, which), None)


def find(pid, which):
    box = next((b for b in listing(pid) if b['id'] == which), None)
    if box is None:
        raise errors.Oops('No such mailbox.')
    return box


def described(pid):
    return [dict(box, fingerprint=fingerprint(box['tls_cert']), remembered=(pid, box['id']) in KEPT) for box in listing(pid)]


def password_for(pid, box, typed, remember):
    if isinstance(typed, str) and typed.strip():
        typed = tidy(typed.strip(), box['provider'])
        if remember:
            KEPT[(pid, box['id'])] = typed
        return typed
    return KEPT.get((pid, box['id']))


def forget(pid):
    for key in [key for key in KEPT if key[0] == pid]:
        del KEPT[key]


def kept_any(pid):
    return any(key[0] == pid for key in KEPT)


# Connections ----------------------------------------------------------------------------------------------------

def context(cert=''):
    """What a server's certificate must pass: the public authorities, or else be exactly the certificate given.
    Bridge's own certificate is made for 127.0.0.1 and is reached under other names, such as a container's, so a
    certificate trusted on its own is matched whole and its name is not compared."""
    if not cert:
        return ssl.create_default_context()
    pinned = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    pinned.check_hostname = False
    pinned.verify_mode = ssl.CERT_REQUIRED
    pinned.verify_flags |= getattr(ssl, 'VERIFY_X509_PARTIAL_CHAIN', 0x80000)
    pinned.load_verify_locations(cadata=cert)
    return pinned


def unchecked():
    """For fetching a certificate to show the person, before anything is trusted. Nothing is signed in over it."""
    loose = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    loose.check_hostname = False
    loose.verify_mode = ssl.CERT_NONE
    return loose


def connector(trust, number, implicit, timeout=None):
    """A connect function for the tool's mailbox reader, which otherwise always uses SSL on port 993: this port,
    SSL from the first byte or STARTTLS, and this check on the certificate."""
    def opened(name):
        if implicit:
            return imaplib.IMAP4_SSL(name, number, ssl_context=trust)
        box = imaplib.IMAP4(name, number)
        try:
            box.starttls(ssl_context=trust)
        except BaseException:
            try:
                box.shutdown()
            except OSError:
                pass  # a refused certificate has already taken the socket down; the refusal is what to report
            raise
        return box

    def connect(name, ssl_context=None):
        if timeout is None:
            return opened(name)
        # imaplib takes a timeout only from Python 3.9, and the tool supports 3.8, so this is set the way its reach() does
        before = socket.getdefaulttimeout()
        socket.setdefaulttimeout(timeout)
        try:
            return opened(name)
        finally:
            socket.setdefaulttimeout(before)
    return connect


def reading_port(box):
    number = int(box.get('imap_port') or 993)
    return number, number == 993 or bool(box.get('ssl'))


def sending_port(settings):
    number = int(settings.get('smtp_port') or 587)
    return number, number == 465 or bool(settings.get('ssl'))


@contextlib.contextmanager
def sending(pid):
    """The tool's sender checks the server against the public authorities. With a certificate saved for the main
    mailbox, it is handed that certificate's check instead for the length of the block. Every person's work runs
    under people.LOCK, so no other send sees the swap."""
    cert = people.mail_settings(pid)['tls_cert']
    if not cert:
        yield
        return
    trust, plain = context(cert), outbound.ssl
    stand_in = types.SimpleNamespace(**{name: getattr(plain, name) for name in dir(plain) if not name.startswith('__')})
    stand_in.create_default_context = lambda *args, **kwargs: trust
    outbound.ssl = stand_in
    try:
        yield
    finally:
        outbound.ssl = plain


@contextlib.contextmanager
def standing_in(box):
    """The tool reads the one mailbox its environment names. For another, that mailbox's server and sign-in name
    stand in for the main one's while it is read. The sending server is named as well: the reader asks for it only
    to rule out Outlook and to know which domains the provider's own notices come from."""
    names = ('FDB_SMTP_HOST', 'FDB_IMAP_HOST', 'FDB_SMTP_USER', 'FDB_IMAP_FOLDERS', 'FDB_SMTP_PORT', 'FDB_SMTP_SSL')
    before = {name: os.environ.get(name) for name in names}
    try:
        for name in names:
            os.environ.pop(name, None)
        os.environ.update(FDB_SMTP_HOST=box['imap_host'], FDB_IMAP_HOST=box['imap_host'], FDB_SMTP_USER=box['user'] or box['address'])
        if box['folders']:
            os.environ['FDB_IMAP_FOLDERS'] = box['folders']
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def trouble(problem, where):
    """A failed connection in words, with what to change."""
    if isinstance(problem, ssl.SSLCertVerificationError):
        return ('The certificate of ' + where + ' was not accepted (' + str(problem.verify_message or problem)[:160] + '). Proton Mail Bridge '
                'makes its own: fetch it under Your details, Mailboxes, and save it.')
    if isinstance(problem, ssl.SSLError):
        return ('The encrypted connection to ' + where + ' failed (' + str(problem.reason or problem)[:160] + '). Check the port, and whether '
                'the server wants SSL from the first byte.')
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return ('The sending server refused the sign-in name or password. It wants an app password (for Proton Mail Bridge, the password '
                'Bridge shows), never your normal one.')
    if isinstance(problem, smtplib.SMTPNotSupportedError):
        return where + ' offers no encryption (STARTTLS) on this port. Try SSL from the first byte, or another port.'
    if isinstance(problem, smtplib.SMTPException):
        return 'The sending server said: ' + str(problem)[:200]
    if isinstance(problem, imaplib.IMAP4.error):
        if str(problem).startswith('TLS not supported'):
            return where + ' offers no encryption (STARTTLS) on this port. Try SSL from the first byte, or another port.'
        return ('The mailbox said no (' + str(problem)[:160] + '). It wants an app password (for Proton Mail Bridge, the password Bridge '
                'shows), never your normal one.')
    if isinstance(problem, errors.Oops):
        return str(problem)
    if isinstance(problem, (socket.timeout, TimeoutError)):
        return 'No answer from ' + where + ' within ' + str(WAIT) + ' seconds.'
    if isinstance(problem, socket.gaierror):
        return 'No server is known by the name in ' + where + '. A container must be on the same Docker network as this site.'
    if isinstance(problem, ConnectionRefusedError):
        return where + ' refused the connection: nothing answers on that port.'
    if isinstance(problem, OSError):
        return 'Could not reach ' + where + ': ' + str(problem.strerror or problem or type(problem).__name__)[:160]
    return type(problem).__name__


FAILURES = (OSError, smtplib.SMTPException, imaplib.IMAP4.error, errors.Oops, ValueError)


# Reading --------------------------------------------------------------------------------------------------------

def read_all(state, pid, profile, main_password=None, typed=None, remember=False):
    """Every mailbox with a password for this run, typed or kept, read with the tool's own reader. One that fails is
    noted and the others are still read; when every one fails, the first failure is the answer."""
    settings, typed, runs = people.mail_settings(pid), typed if isinstance(typed, dict) else {}, []
    if main_password:
        runs.append((profile['email'], tidy(main_password, settings['provider'] or guess(profile['email'])), contextlib.nullcontext(), settings))
    for box in listing(pid):
        password = password_for(pid, box, typed.get(box['id']), remember)
        if password:
            runs.append((box['address'], password, standing_in(box), box))
    if not runs:
        raise errors.Oops('Enter the app password for a mailbox. It is used for this one run and never saved.')
    out = {'replies': [], 'missing_folders': [], 'mailboxes': []}
    for address, password, place, box in runs:
        missing = []
        try:
            with place:
                number, implicit = reading_port(box)
                found = inbound.inbox(state, password, connect=connector(context(box['tls_cert']), number, implicit), missing=missing)
        except FAILURES as problem:
            out['mailboxes'].append({'address': address, 'read': None, 'problem': trouble(problem, 'the reading server for ' + address)})
            continue
        out['replies'] += found
        out['missing_folders'] += [(address + ': ' if len(runs) > 1 else '') + name for name in missing]
        out['mailboxes'].append({'address': address, 'read': len(found), 'problem': ''})
    if all(m['problem'] for m in out['mailboxes']):
        raise errors.Oops(out['mailboxes'][0]['problem'] if len(runs) == 1 else ' '.join(m['address'] + ': ' + m['problem'] for m in out['mailboxes']))
    return out


def summary(done):
    count = len(done['replies'])
    words = 'Read ' + str(len([m for m in done['mailboxes'] if not m['problem']])) + ' mailbox' + ('es' if len(done['mailboxes']) != 1 else '') + ': '
    words += str(count) + ' new repl' + ('y' if count == 1 else 'ies') + '.'
    return ' '.join([words] + [m['address'] + ': ' + m['problem'] for m in done['mailboxes'] if m['problem']])[:400]


# Testing and certificates ---------------------------------------------------------------------------------------

def smtp_open(name, number, implicit, trust):
    server = (smtplib.SMTP_SSL(name, number, local_hostname='localhost', timeout=WAIT, context=trust) if implicit
              else smtplib.SMTP(name, number, local_hostname='localhost', timeout=WAIT))
    try:
        if not implicit:
            server.starttls(context=trust)
    except BaseException:
        server.close()
        raise
    return server


def smtp_close(server):
    try:
        server.quit()
    except (smtplib.SMTPException, OSError):
        server.close()


def imap_close(box):
    try:
        box.logout()
    except (imaplib.IMAP4.error, OSError):
        pass


def try_sending(name, number, implicit, cert, user, password):
    server = smtp_open(name, number, implicit, context(cert))
    try:
        server.login(user, password)
    finally:
        smtp_close(server)
    return True, 'Signed in. Nothing was sent.'


def try_reading(name, number, implicit, cert, user, password, folders):
    box = connector(context(cert), number, implicit, WAIT)(name)
    try:
        box.login(user, password)
        missing = [folder for folder in folders if box.select(inbound.imap_folder(folder), readonly=True)[0] != 'OK']
    finally:
        imap_close(box)
    if missing:
        return False, 'Signed in, but there is no folder named ' + ', '.join(missing) + '. Give folder names as your mail program shows them.'
    return True, 'Signed in. Folders found: ' + ', '.join(folders) + '. Nothing was changed.'


def attempt(what, where, work):
    try:
        ok, said = work()
    except FAILURES as problem:
        ok, said = False, trouble(problem, where)
    return {'what': what, 'ok': ok, 'said': said}


def folders_of(value):
    return [name.strip() for name in str(value or 'INBOX').split(',') if name.strip()] or ['INBOX']


def test_main(pid, profile, password):
    """Sign in to the main mailbox's sending and reading servers as letters and the reader would, and stop there."""
    settings = people.mail_settings(pid)
    password = tidy(password, settings['provider'] or guess(profile['email']))
    user, checks = settings['smtp_user'] or profile['email'], []
    outbound.check_sign_in(profile)
    name = outbound.smtp_host(profile)
    if name:
        number, implicit = sending_port(settings)
        where = name + ':' + str(number)
        checks.append(attempt('Sending, ' + where, where, lambda: try_sending(name, number, implicit, settings['tls_cert'], user, password)))
    else:
        checks.append({'what': 'Sending', 'ok': False, 'said': 'No sending server is known for this address. Choose its provider above, or give the server.'})
    try:
        reading = inbound.imap_host(profile)
    except errors.Oops:
        checks.append({'what': 'Reading', 'ok': False, 'said': 'No reading server is known for this address. Choose its provider above, or give the server.'})
        return checks
    number, implicit = reading_port(settings)
    where = reading + ':' + str(number)
    checks.append(attempt('Reading, ' + where, where, lambda: try_reading(reading, number, implicit, settings['tls_cert'], user, password,
                                                                          folders_of(settings['imap_folders']))))
    return checks


def test_box(box, password):
    number, implicit = reading_port(box)
    where = box['imap_host'] + ':' + str(number)
    return [attempt('Reading, ' + where, where, lambda: try_reading(box['imap_host'], number, implicit, box['tls_cert'], box['user'] or box['address'],
                                                                    password, folders_of(box['folders'])))]


def peer(name, number, implicit, imap, trust):
    """Connect as a mail program would, up to the encryption, and give back the certificate the server showed: whole,
    and as read (empty unless it was checked). No sign-in is tried."""
    if imap:
        box = connector(trust, number, implicit, WAIT)(name)
        try:
            return box.sock.getpeercert(True), box.sock.getpeercert()
        finally:
            imap_close(box)
    server = smtp_open(name, number, implicit, trust)
    try:
        return server.sock.getpeercert(True), server.sock.getpeercert()
    finally:
        smtp_close(server)


def named(parts):
    short = {'commonName': 'CN', 'organizationName': 'O', 'organizationalUnitName': 'OU', 'countryName': 'C'}
    return ', '.join(short.get(key, key) + '=' + value for part in parts or () for key, value in part)


def fetch(args, profile):
    """The certificate a server shows, for the person to look at and trust. One that a public authority vouches for
    needs no trusting here, and changes whenever the provider renews it, so it is only reported. For the main
    mailbox, both servers must show the same certificate, as Bridge's do."""
    servers = []
    if yes(args.get('main')):
        sending_name = host(args.get('smtp_host')) or (outbound.smtp_host(profile) if profile else '')
        if sending_name:
            number = int(port(args.get('smtp_port'), 'sending port') or 587)
            servers.append((sending_name, number, number == 465 or yes(args.get('ssl')), False))
        reading_name = host(args.get('imap_host')) or (inbound.reading_server(sending_name) if sending_name else '')
    else:
        reading_name = host(args.get('imap_host'))
    if reading_name:
        number = int(port(args.get('imap_port'), 'reading port') or 993)
        servers.append((reading_name, number, number == 993 or yes(args.get('ssl')), True))
    if not servers:
        raise errors.Oops('Give the server first.')
    shown, public = {}, []
    for name, number, implicit, imap in servers:
        where = name + ':' + str(number)
        try:
            try:
                peer(name, number, implicit, imap, context())
                public.append(where)
                continue
            except ssl.SSLCertVerificationError:
                pass
            shown[where] = peer(name, number, implicit, imap, unchecked())[0]
        except FAILURES as problem:
            raise errors.Oops(trouble(problem, where)) from None
    if not shown:
        return {'public': True, 'said': 'A public authority vouches for the certificate of ' + ', '.join(public) + ', so there is nothing to trust '
                'here. Leave the certificate empty.'}
    if len(set(shown.values())) > 1 or public:
        raise errors.Oops('The servers show different certificates (' + ', '.join(list(shown) + public) + '). One certificate is trusted for both, '
                          'as Proton Mail Bridge uses; give each server\'s address again.')
    where, der = next(iter(shown.items()))
    pem = ssl.DER_cert_to_PEM_cert(der)
    name, number, implicit, imap = next(s for s in servers if s[0] + ':' + str(s[1]) == where)
    try:
        info = peer(name, number, implicit, imap, context(pem))[1]
    except FAILURES as problem:
        raise errors.Oops('That certificate cannot be trusted on its own: ' + trouble(problem, where)) from None
    try:
        until = time.strftime('%Y-%m-%d', time.gmtime(ssl.cert_time_to_seconds(info['notAfter'])))
    except (KeyError, ValueError):
        until = ''
    return {'public': False, 'cert': pem, 'fingerprint': fingerprint(pem), 'from': ', '.join(shown), 'subject': named(info.get('subject')),
            'issuer': named(info.get('issuer')), 'until': until}
