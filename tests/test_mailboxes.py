"""Mailboxes: the providers' settings, more than one mailbox read, and Proton Mail Bridge's own certificate trusted for
its connections. A stand-in for Bridge runs on free local ports, with certificates made for these tests by openssl."""

import base64
import hashlib
import os
import shutil
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fdb_web import actions, mailboxes, notify, people, server
from fuck_data_brokers import outbound
from tests.test_web import WebCase

OPENSSL = shutil.which('openssl')
BRIDGE_PASSWORD = 'bridge-made-password'


def make_certificate(folder, name, authority=True):
    """A certificate for 127.0.0.1 that nobody signed, as Bridge makes. Bridge's may or may not say it is an authority."""
    cert, key = Path(folder) / (name + '.pem'), Path(folder) / (name + '-key.pem')
    command = [OPENSSL, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(key), '-out', str(cert), '-days', '3650',
               '-subj', '/O=Bridge stand-in/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1']
    if not authority:
        command += ['-addext', 'basicConstraints=critical,CA:FALSE']
    subprocess.run(command, check=True, capture_output=True)
    return str(cert), str(key)


class Quiet(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass  # a client that refuses the certificate drops the connection; that is what some tests want


class Lines:
    """One connection, plain at first and encrypted after STARTTLS."""

    def __init__(self, sock):
        self.sock, self.file = sock, sock.makefile('rb')

    def say(self, *lines):
        self.sock.sendall(b''.join(line.encode() + b'\r\n' for line in lines))

    def hear(self):
        return self.file.readline().decode(errors='replace').rstrip('\r\n')

    def encrypt(self, tls):
        self.sock = tls.wrap_socket(self.sock, server_side=True)
        self.file = self.sock.makefile('rb')

    def close(self):
        self.file.close()
        self.sock.close()


class SMTPStandIn(socketserver.BaseRequestHandler):
    def handle(self):
        line = Lines(self.request)
        try:
            self.talk(self.server.bridge, line)
        finally:
            line.close()

    def talk(self, bridge, line):
        secure = False
        line.say('220 bridge ESMTP')
        while True:
            said = line.hear()
            verb = said.split(' ')[0].upper()
            if not said:
                return
            if verb in ('EHLO', 'HELO'):
                line.say('250-bridge', '250 AUTH PLAIN' if secure else '250 STARTTLS')
            elif verb == 'STARTTLS':
                line.say('220 go ahead')
                line.encrypt(bridge.tls)
                secure = True
            elif verb == 'AUTH':
                _, user, password = base64.b64decode(said.split(' ')[2]).split(b'\0')
                bridge.logins.append(('smtp', user.decode(), password.decode()))
                line.say('235 ok' if (user.decode(), password.decode()) in bridge.accounts else '535 no')
            elif verb in ('MAIL', 'RCPT', 'RSET', 'NOOP'):
                line.say('250 ok')
            elif verb == 'DATA':
                line.say('354 go ahead')
                body = []
                while (part := line.hear()) != '.':
                    body.append(part)
                bridge.mail.append('\n'.join(body))
                line.say('250 queued')
            elif verb == 'QUIT':
                line.say('221 bye')
                return
            else:
                line.say('502 not here')


class IMAPStandIn(socketserver.BaseRequestHandler):
    def handle(self):
        line = Lines(self.request)
        try:
            self.talk(self.server.bridge, line)
        finally:
            line.close()

    def talk(self, bridge, line):
        secure = False
        line.say('* OK bridge ready')
        while True:
            said = line.hear()
            if not said:
                return
            tag, _, rest = said.partition(' ')
            verb, _, args = rest.partition(' ')
            verb = verb.upper()
            if verb == 'CAPABILITY':
                line.say('* CAPABILITY IMAP4rev1 AUTH=PLAIN' + ('' if secure else ' STARTTLS'), tag + ' OK done')
            elif verb == 'STARTTLS':
                line.say(tag + ' OK begin')
                line.encrypt(bridge.tls)
                secure = True
            elif verb == 'LOGIN':
                user, password = [part.strip('"') for part in args.split(' ', 1)]
                bridge.logins.append(('imap', user, password))
                line.say(tag + (' OK in' if (user, password) in bridge.accounts else ' NO [AUTHENTICATIONFAILED] no'))
            elif verb in ('SELECT', 'EXAMINE'):
                line.say(*(['* 0 EXISTS', '* FLAGS ()', tag + ' OK [READ-ONLY] done'] if args.strip('"') in bridge.folders else [tag + ' NO no such folder']))
            elif verb == 'SEARCH':
                line.say('* SEARCH', tag + ' OK done')
            elif verb == 'LOGOUT':
                line.say('* BYE', tag + ' OK bye')
                return
            else:
                line.say(tag + ' BAD not here')


class BridgeStandIn:
    """SMTP and IMAP that start plain and switch on encryption with STARTTLS, as Bridge does by default."""

    def __init__(self, cert, key, accounts, folders=('INBOX', 'Spam')):
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(cert, key)
        self.accounts, self.folders, self.logins, self.mail = set(accounts), set(folders), [], []
        self.servers = []
        for handler in (SMTPStandIn, IMAPStandIn):
            one = Quiet(('127.0.0.1', 0), handler)
            one.bridge = self
            threading.Thread(target=one.serve_forever, daemon=True).start()
            self.servers.append(one)
        self.smtp_port, self.imap_port = (str(one.server_address[1]) for one in self.servers)

    def stop(self):
        for one in self.servers:
            one.shutdown()
            one.server_close()


def pem_of(path):
    return Path(path).read_text(encoding='ascii')


def sha256_of(path):
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem_of(path))).hexdigest().upper()
    return ':'.join(digest[i:i + 2] for i in range(0, len(digest), 2))


class MailboxCase(WebCase):
    def setUp(self):
        super().setUp()
        mailboxes.KEPT.clear()
        self.addCleanup(mailboxes.KEPT.clear)


class Settings(MailboxCase):
    def test_a_provider_fills_in_the_servers_left_empty(self):
        self.sign_in()
        pid = self.ready_person()
        mail = self.act(pid, 'mail_settings', {'provider': 'proton'})['mail']
        self.assertEqual((mail['smtp_host'], mail['smtp_port'], mail['imap_host'], mail['imap_port']), ('protonmail-bridge', '25', 'protonmail-bridge', '143'))
        mail = self.act(pid, 'mail_settings', {'provider': 'gmail', 'imap_folders': 'INBOX, [Gmail]/Spam'})['mail']
        self.assertEqual((mail['smtp_host'], mail['smtp_port'], mail['imap_host'], mail['imap_port']), ('smtp.gmail.com', '587', 'imap.gmail.com', '993'))
        self.assertEqual(mail['imap_folders'], 'INBOX,[Gmail]/Spam')
        mail = self.act(pid, 'mail_settings', {'provider': 'other', 'smtp_host': 'mail.example.org', 'smtp_port': '465', 'ssl': True})['mail']
        self.assertEqual((mail['smtp_host'], mail['smtp_port'], mail['imap_host'], mail['ssl']), ('mail.example.org', '465', '', '1'))
        for bad in ({'provider': 'yahoo-ish'}, {'smtp_port': '70000'}, {'imap_port': 'abc'}, {'imap_host': 'two words'}, {'smtp_user': 'a b'}):
            self.act(pid, 'mail_settings', bad, expect=400)
        overview = self.act(pid, 'overview')
        self.assertEqual(set(overview['providers']), {'gmail', 'proton', 'other'})
        self.assertEqual((overview['mail']['provider'], overview['mailboxes'], overview['mailboxes_most']), ('other', [], 3))

    def test_the_provider_is_guessed_from_the_address(self):
        self.assertEqual([mailboxes.guess(a) for a in ('avery@gmail.com', 'avery@example.com', '')], ['gmail', '', ''])
        self.assertEqual({mailboxes.guess('avery@' + domain) for domain in mailboxes.PROTON}, {'proton'})
        self.assertEqual(mailboxes.tidy('abcd efgh ijkl mnop', 'gmail'), 'abcdefghijklmnop')
        self.assertEqual(mailboxes.tidy('Bridge pass', 'proton'), 'Bridge pass')

    def test_other_mailboxes_up_to_three_never_outlook_never_twice(self):
        self.sign_in()
        pid = self.ready_person()
        box = self.act(pid, 'mailbox_save', {'address': 'someone@gmail.com'})['mailbox']
        self.assertEqual((box['provider'], box['imap_host'], box['imap_port']), ('gmail', 'imap.gmail.com', '993'))
        self.assertEqual(self.act(pid, 'mailbox_save', {'address': 'avery@gmail.com', 'provider': 'other'})['mailbox']['imap_host'], 'imap.gmail.com')
        for bad, words in (({'address': 'someone@gmail.com'}, 'connected already'), ({'address': 'avery@example.com'}, 'connected already'),
                           ({'address': 'avery@hotmail.com'}, 'Microsoft'), ({'address': 'avery@example.net'}, 'reading server'),
                           ({'address': 'not an address'}, 'email address'),
                           ({'id': 'm-00000000', 'address': 'avery@example.org', 'imap_host': 'imap.example.org'}, 'No such')):
            self.assertIn(words, self.act(pid, 'mailbox_save', bad, expect=400)['error'])
        self.act(pid, 'mailbox_save', {'address': 'avery@example.net', 'imap_host': 'imap.example.net'})
        self.assertIn('Up to 3', self.act(pid, 'mailbox_save', {'address': 'avery@example.org', 'imap_host': 'imap.example.org'}, expect=400)['error'])
        changed = self.act(pid, 'mailbox_save', dict(box, folders='INBOX, Spam'))['mailbox']
        self.assertEqual((changed['id'], changed['folders']), (box['id'], 'INBOX,Spam'))
        mailboxes.KEPT[(pid, box['id'])] = 'kept'
        self.act(pid, 'mailbox_remove', {'id': box['id']})
        self.assertEqual([m['address'] for m in self.act(pid, 'overview')['mailboxes']], ['avery@gmail.com', 'avery@example.net'])
        self.assertEqual(mailboxes.KEPT, {})

    def test_a_backup_carries_the_mailboxes_and_a_restore_puts_them_back(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'mail_settings', {'provider': 'gmail'})
        self.act(pid, 'mailbox_save', {'address': 'someone@gmail.com'})
        copy = self.act(pid, 'backup')
        other = self.new_person()
        self.act(other, 'restore', {'backup': copy})
        restored = self.act(other, 'overview')
        self.assertEqual(restored['mail']['smtp_host'], 'smtp.gmail.com')
        self.assertEqual([m['address'] for m in restored['mailboxes']], ['someone@gmail.com'])


@unittest.skipUnless(OPENSSL, 'openssl makes the certificates for these tests')
class Bridge(MailboxCase):
    @classmethod
    def setUpClass(cls):
        cls.certs = tempfile.TemporaryDirectory()
        cls.bridge_cert, cls.bridge_key = make_certificate(cls.certs.name, 'bridge')
        cls.leaf_cert, cls.leaf_key = make_certificate(cls.certs.name, 'leaf', authority=False)
        cls.other_cert, _ = make_certificate(cls.certs.name, 'other')

    @classmethod
    def tearDownClass(cls):
        cls.certs.cleanup()

    def stand_in(self, cert, key, accounts=(('avery@example.com', BRIDGE_PASSWORD),)):
        bridge = BridgeStandIn(cert, key, accounts)
        self.addCleanup(bridge.stop)
        return bridge

    def proton_person(self, bridge, **more):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'mail_settings', dict({'provider': 'proton', 'smtp_host': '127.0.0.1', 'smtp_port': bridge.smtp_port, 'imap_host': '127.0.0.1',
                                             'imap_port': bridge.imap_port, 'imap_folders': 'INBOX, Spam'}, **more))
        return pid

    def test_bridge_is_refused_until_its_certificate_is_trusted_then_sends_and_reads(self):
        bridge = self.stand_in(self.bridge_cert, self.bridge_key)
        pid = self.proton_person(bridge)
        checks = self.act(pid, 'mail_test', {'password': BRIDGE_PASSWORD})['checks']
        self.assertEqual([c['ok'] for c in checks], [False, False])
        self.assertTrue(all('certificate' in c['said'] for c in checks), checks)
        self.assertEqual(bridge.logins, [])  # nothing was signed in over a connection that was not trusted

        fetched = self.act(pid, 'mail_cert', {'main': True, 'smtp_host': '127.0.0.1', 'smtp_port': bridge.smtp_port, 'imap_host': '127.0.0.1',
                                              'imap_port': bridge.imap_port})
        self.assertFalse(fetched['public'])
        self.assertEqual(fetched['fingerprint'], sha256_of(self.bridge_cert))
        self.assertIn('O=Bridge stand-in', fetched['subject'])
        self.assertEqual(bridge.logins, [])

        self.act(pid, 'mail_settings', {'provider': 'proton', 'smtp_host': '127.0.0.1', 'smtp_port': bridge.smtp_port, 'imap_host': '127.0.0.1',
                                        'imap_port': bridge.imap_port, 'imap_folders': 'INBOX, Spam', 'tls_cert': fetched['cert']})
        self.assertEqual(self.act(pid, 'overview')['mail']['fingerprint'], fetched['fingerprint'])
        checks = self.act(pid, 'mail_test', {'password': BRIDGE_PASSWORD})['checks']
        self.assertEqual([c['ok'] for c in checks], [True, True], checks)
        self.assertIn('Nothing was sent', checks[0]['said'])
        self.assertIn('INBOX, Spam', checks[1]['said'])
        wrong = self.act(pid, 'mail_test', {'password': 'not it'})['checks']
        self.assertEqual([c['ok'] for c in wrong], [False, False])
        self.assertIn('app password', wrong[0]['said'])

        self.act(pid, 'letters_write', {'limit': 1})
        sent = self.act(pid, 'send', {'password': BRIDGE_PASSWORD, 'limit': 1})
        self.assertEqual(len(sent['sent']), 1)
        self.assertEqual(len(bridge.mail), 1)
        self.assertIn('privacy@broker0.example.com', bridge.mail[0])
        self.assertIs(outbound.ssl, ssl)  # the sender's own check is back for everyone else

        read = self.act(pid, 'inbox', {'password': BRIDGE_PASSWORD})
        self.assertEqual([(m['address'], m['read'], m['problem']) for m in read['mailboxes']], [('avery@example.com', 0, '')])
        self.assertIn(('imap', 'avery@example.com', BRIDGE_PASSWORD), bridge.logins)
        self.no_password_on_disk(BRIDGE_PASSWORD)

    def test_a_certificate_that_does_not_call_itself_an_authority_is_trusted_too(self):
        bridge = self.stand_in(self.leaf_cert, self.leaf_key)
        pid = self.proton_person(bridge, tls_cert=pem_of(self.leaf_cert))
        self.assertEqual([c['ok'] for c in self.act(pid, 'mail_test', {'password': BRIDGE_PASSWORD})['checks']], [True, True])

    def test_any_other_certificate_is_refused(self):
        bridge = self.stand_in(self.bridge_cert, self.bridge_key)
        pid = self.proton_person(bridge, tls_cert=pem_of(self.other_cert))
        checks = self.act(pid, 'mail_test', {'password': BRIDGE_PASSWORD})['checks']
        self.assertEqual([c['ok'] for c in checks], [False, False])
        self.assertIn('not accepted', checks[1]['said'])
        self.assertEqual(bridge.logins, [])

    def test_a_pasted_certificate_is_kept_clean_and_rubbish_is_refused(self):
        self.sign_in()
        pid = self.ready_person()
        mail = self.act(pid, 'mail_settings', {'tls_cert': 'From Bridge:\n' + pem_of(self.bridge_cert) + '\nthe end'})['mail']
        self.assertEqual(mail['tls_cert'], ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(pem_of(self.bridge_cert))))
        for bad in ('no certificate here', '-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----'):
            self.act(pid, 'mail_settings', {'tls_cert': bad}, expect=400)

    def test_another_mailbox_is_read_under_its_own_name_and_password(self):
        bridge = self.stand_in(self.bridge_cert, self.bridge_key, accounts=(('avery.old@example.net', 'second-password'),))
        self.sign_in()
        pid = self.ready_person()
        box = self.act(pid, 'mailbox_save', {'address': 'avery.old@example.net', 'provider': 'proton', 'imap_host': '127.0.0.1',
                                             'imap_port': bridge.imap_port, 'tls_cert': pem_of(self.bridge_cert)})['mailbox']
        self.assertIn('Enter the app password', self.act(pid, 'inbox', {}, expect=400)['error'])
        # The main mailbox's provider is unknown, so it fails on its own and the other one is still read.
        read = self.act(pid, 'inbox', {'password': 'main-password', 'passwords': {box['id']: 'second-password'}, 'remember': True})
        self.assertEqual([m['address'] for m in read['mailboxes']], ['avery@example.com', 'avery.old@example.net'])
        self.assertTrue(read['mailboxes'][0]['problem'])
        self.assertEqual((read['mailboxes'][1]['read'], read['mailboxes'][1]['problem']), (0, ''))
        self.assertEqual(bridge.logins, [('imap', 'avery.old@example.net', 'second-password')])
        self.assertIsNone(os.environ.get('FDB_IMAP_HOST'))
        self.assertEqual(mailboxes.KEPT, {(pid, box['id']): 'second-password'})
        self.assertTrue(self.act(pid, 'overview')['mailboxes'][0]['remembered'])

        actions.REMEMBERED.clear()
        self.assertEqual(actions.run(pid, 'mail_sync', {}, internal=True)['replies'], 0)
        self.assertEqual(len(bridge.logins), 2)
        self.assertIn('Read 1 mailbox', people.meta(pid)['last_mail_result'])
        checks = self.act(pid, 'mail_test', {'mailbox': box['id']})['checks']
        self.assertEqual([c['ok'] for c in checks], [True])
        self.act(pid, 'forget')
        self.assertEqual(mailboxes.KEPT, {})
        self.no_password_on_disk('second-password')


class DailyRead(MailboxCase):
    def test_kept_mailboxes_are_read_every_day_between_weekly_runs(self):
        self.sign_in()
        pid = self.ready_person()
        box = self.act(pid, 'mailbox_save', {'address': 'someone@gmail.com'})['mailbox']
        mailboxes.KEPT[(pid, box['id'])] = 'kept'
        self.act(pid, 'hands_off', {'read': True})
        calls, told = [], []
        got = {'replies': [{}, {}], 'missing_folders': [], 'mailboxes': [{'address': box['address'], 'read': 2, 'problem': ''}]}

        def tick():
            stop = threading.Event()
            with mock.patch.object(mailboxes, 'read_all', side_effect=lambda *args: calls.append(args[1]) or got), \
                    mock.patch.object(notify, 'send', side_effect=lambda title, message: told.append((title, message)) or ''), \
                    mock.patch.object(stop, 'wait', side_effect=[False, True]):
                server.scheduler(7, stop, 0, 24)

        tick()
        self.assertEqual(calls, [pid])
        self.assertEqual(told, [('Replies for Avery', '2 new replies read from the mailbox. Open the site to see them.')])
        tick()  # read less than a day ago
        self.assertEqual(calls, [pid])
        people.update_meta(pid, last_mail_sync=int(time.time()) - 25 * 3600)
        self.act(pid, 'hands_off', {'read': False})
        tick()  # reading not allowed
        self.assertEqual(calls, [pid])
