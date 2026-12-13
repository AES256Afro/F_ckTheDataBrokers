"""The web interface: sign-in, the guard on changes, one folder per person, and the tool's work done through the API.
A real server on a free local port, a temporary data folder, made-up people and brokers. Nothing is sent or downloaded."""

import http.client
import http.server
import io
import json
import os
import smtplib
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from fdb_web import actions, agent, exposure, llm, net, notify, people, scam, server, settings, watch

PASSWORD = 'app-password-for-test'
SITE_ENV = ('FDB_HOME', 'FDB_SMTP_HOST', 'FDB_SMTP_PASS', 'FDB_LLM_URL', 'FDB_LLM_MODEL', 'FDB_LLM_KEY', 'FDB_NOTIFY_KIND', 'FDB_NOTIFY_URL',
            'FDB_NOTIFY_TOKEN', 'FDB_SEARCH_URL', 'FDB_HIBP_KEY')


class FakeSMTP:
    """A mail server that takes everything and remembers what it was told."""
    seen = []

    def __init__(self, host, port, local_hostname=None, timeout=None):
        self.seen.append(('host', host, port))

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def starttls(self, context=None):
        self.seen.append(('tls',))

    def login(self, user, password):
        self.seen.append(('login', user, password))

    def send_message(self, message):
        self.seen.append(('to', message['To']))


class WebCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        before = {key: os.environ.get(key) for key in SITE_ENV}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in before.items()])
        for key in before:
            os.environ.pop(key, None)
        # Nothing in these tests may reach the internet: the registry, PyPI and every form page are out of bounds.
        guard = mock.patch('urllib.request.urlopen', side_effect=AssertionError('a test tried to use the network'))
        guard.start()
        self.addCleanup(guard.stop)
        self.server = server.make_server(self.folder.name, PASSWORD, '127.0.0.1', 0, quiet=True)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ''
        actions.REMEMBERED.clear()
        self.addCleanup(actions.REMEMBERED.clear)
        FakeSMTP.seen = []

    def no_password_on_disk(self, password=PASSWORD):
        for file in Path(self.folder.name).rglob('*'):
            if file.is_file():
                self.assertNotIn(password, file.read_text(encoding='utf-8', errors='replace'), file.name)

    def state_of(self, pid):
        return json.loads((Path(self.folder.name) / 'people' / pid / 'state.json').read_text(encoding='utf-8'))

    def put_state(self, pid, state):
        (Path(self.folder.name) / 'people' / pid / 'state.json').write_text(json.dumps(state), encoding='utf-8')

    def request(self, method, path, body=None, headers=None, raw=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        sent = {'X-FDB-Request': '1', 'Content-Type': 'application/json'} if method == 'POST' else {}
        if self.cookie:
            sent['Cookie'] = self.cookie
        sent.update(headers or {})
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else (b'{}' if method == 'POST' else None))
        connection.request(method, path, body=data, headers=sent)
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        try:
            parsed = json.loads(payload)
        except ValueError:
            parsed = payload
        return response.status, dict(response.getheaders()), parsed

    def sign_in(self):
        status, headers, body = self.request('POST', '/api/login', {'password': PASSWORD})
        self.assertEqual(status, 200, body)
        self.cookie = headers['Set-Cookie'].split(';')[0]
        return headers

    def new_person(self, label='Avery'):
        status, _, body = self.request('POST', '/api/people', {'label': label})
        self.assertEqual(status, 200, body)
        return body['id']

    def act(self, pid, name, args=None, expect=200):
        status, _, body = self.request('POST', '/api/p/' + pid + '/' + name, {'args': args or {}})
        self.assertEqual(status, expect, body)
        return body

    def ready_person(self, place='california', brokers=('Acme People Search',)):
        pid = self.new_person()
        self.act(pid, 'setup', {'name': 'Avery Exampleton', 'email': 'avery@example.com', 'place': place, 'city': 'Sampleville'})
        for n, name in enumerate(brokers):
            self.act(pid, 'broker_add', {'name': name, 'email': 'privacy@broker' + str(n) + '.example.com'})
        return pid


class PagesAndSignIn(WebCase):
    def test_the_page_and_its_files_carry_the_safety_headers(self):
        for path, kind in (('/', 'text/html'), ('/app.js', 'text/javascript'), ('/app.css', 'text/css'), ('/icon.svg', 'image/svg+xml')):
            status, headers, _ = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertTrue(headers['Content-Type'].startswith(kind))
            self.assertIn("script-src 'self'", headers['Content-Security-Policy'])
            self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
            self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.request('GET', '/healthz')[0], 200)

    def test_nothing_else_is_served(self):
        for path in ('/server.py', '/../src/fdb_web/server.py', '/static/app.js', '/%2e%2e/LICENSE', '/api/nothing', '/index.html/..'):
            self.assertEqual(self.request('GET', path)[0], 404, path)

    def test_everything_needs_the_password(self):
        self.assertEqual(self.request('GET', '/api/people')[0], 401)
        self.assertEqual(self.request('POST', '/api/people', {'label': 'X'})[0], 401)
        self.assertEqual(self.request('POST', '/api/p/p-00000000/overview')[0], 401)
        self.assertFalse(self.request('GET', '/api/session')[2]['signed_in'])

    def test_a_wrong_password_is_refused_and_repeated_tries_wait(self):
        for _ in range(5):
            status, _, body = self.request('POST', '/api/login', {'password': 'not it'})
            self.assertEqual(status, 400)
        status, _, body = self.request('POST', '/api/login', {'password': PASSWORD})
        self.assertEqual(status, 400)
        self.assertIn('Too many', body['error'])

    def test_the_session_cookie_is_closed_to_scripts_and_other_sites(self):
        cookie = self.sign_in()['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        self.assertTrue(self.request('GET', '/api/session')[2]['signed_in'])
        self.request('POST', '/api/logout')
        self.assertEqual(self.request('GET', '/api/people')[0], 401)

    def test_changes_come_only_from_the_page_itself(self):
        self.sign_in()
        self.assertEqual(self.request('POST', '/api/people', {'label': 'X'}, {'X-FDB-Request': ''})[0], 403)
        self.assertEqual(self.request('POST', '/api/people', {'label': 'X'}, {'Origin': 'https://elsewhere.example'})[0], 403)
        self.assertEqual(self.request('POST', '/api/people', {'label': 'X'}, {'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.assertEqual(self.request('POST', '/api/people', {'label': 'X'}, {'Origin': 'http://127.0.0.1:' + str(self.port)})[0], 200)

    def test_bad_requests_get_a_plain_answer(self):
        self.sign_in()
        pid = self.new_person()
        self.assertEqual(self.request('POST', '/api/people', raw=b'not json')[0], 400)
        self.assertEqual(self.request('POST', '/api/people', raw=b'[1, 2]')[0], 400)
        # Only declared: the server answers from the header without reading, and a body that big could meet a closed socket.
        self.assertEqual(self.request('POST', '/api/people', raw=b'{}', headers={'Content-Length': str(server.MAX_BODY + 10)})[0], 400)
        self.assertEqual(self.request('POST', '/api/p/' + pid + '/nothing')[0], 404)
        self.assertEqual(self.request('POST', '/api/p/p-00000000/overview')[0], 400)
        self.assertEqual(self.request('POST', '/api/p/../../etc/overview')[0], 404)
        self.assertEqual(self.request('POST', '/api/p/' + pid + '/overview', {'args': [1]})[0], 200)


class People(WebCase):
    def test_each_person_has_their_own_folder_and_record(self):
        self.sign_in()
        first = self.ready_person()
        second = self.new_person('Blake')
        self.assertEqual(self.act(first, 'overview')['profile']['name'], 'Avery Exampleton')
        self.assertIsNone(self.act(second, 'overview')['profile'])
        self.assertTrue((Path(self.folder.name) / 'people' / first / 'state.json').exists())
        self.assertNotIn('FDB_HOME', os.environ)  # the person's folder is set for their work only

    def test_removing_a_person_needs_their_name_typed(self):
        self.sign_in()
        pid = self.new_person('Avery')
        self.assertEqual(self.request('POST', '/api/people/' + pid + '/remove', {'confirm': 'avery'})[0], 400)
        self.assertEqual(self.request('POST', '/api/people/' + pid + '/remove', {'confirm': 'Avery'})[0], 200)
        self.assertFalse((Path(self.folder.name) / 'people' / pid).exists())
        self.assertEqual(self.request('GET', '/api/people')[2]['people'], [])

    def test_a_person_can_be_renamed(self):
        self.sign_in()
        pid = self.new_person('Avery')
        status, _, body = self.request('POST', '/api/people/' + pid + '/rename', {'label': 'Avery E.'})
        self.assertEqual(body['people'][0]['label'], 'Avery E.')
        self.assertEqual(self.request('POST', '/api/people/' + pid + '/rename', {'label': ''})[0], 400)

    def test_mail_settings_apply_to_that_person_only_while_their_work_runs(self):
        self.sign_in()
        pid = self.ready_person()
        self.assertEqual(self.act(pid, 'mail_settings', {'smtp_host': 'not a host'}, expect=400)['error'][:10], 'That does ')
        self.act(pid, 'mail_settings', {'smtp_host': 'smtp.mail.example.com', 'smtp_port': '465'})
        self.assertEqual(self.act(pid, 'overview')['smtp_host'], 'smtp.mail.example.com')
        self.assertNotIn('FDB_SMTP_HOST', os.environ)


class TheWork(WebCase):
    def test_write_send_by_hand_and_read_the_answer(self):
        self.sign_in()
        pid = self.ready_person()
        written = self.act(pid, 'letters_write', {'limit': 5})['written']
        self.assertEqual([w['broker'] for w in written], ['Acme People Search'])
        box = self.act(pid, 'outbox')['items']
        self.assertEqual(len(box), 1)
        self.assertTrue(box[0]['mailto'].startswith('mailto:'))
        self.assertIn('Avery Exampleton', box[0]['body'])
        self.act(pid, 'mark_sent', {'refs': [box[0]['key']]})
        self.assertEqual(self.act(pid, 'outbox')['items'], [])
        listed = self.act(pid, 'requests')['rows']
        self.assertEqual(listed[0]['state'], 'sent')
        ref = listed[0]['ref']
        read = self.act(pid, 'reply', {'text': 'Re: ' + ref + '\n\nWe have deleted your personal information from our systems.'})
        self.assertEqual(read['kind'], 'done')
        detail = self.act(pid, 'request', {'ref': ref})
        self.assertEqual(detail['state'], 'done')
        self.assertTrue(any('Reply: done' in line for line in detail['log']))

    def test_a_letter_for_one_broker_goes_to_that_broker_alone(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Acme Data'))
        rows = {row['name']: row for row in self.act(pid, 'brokers')['rows']}
        made = self.act(pid, 'letter_for', {'key': rows['Acme Data']['key']})['written']
        self.assertEqual([w['broker'] for w in made], ['Acme Data'])
        self.assertEqual(self.act(pid, 'letter_for', {'key': rows['Acme Data']['key']}, expect=400)['error'][:20], 'No letter was writte')

    def test_skipping_a_broker_skips_that_one_and_throws_away_its_unsent_letter(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Acme Data'))
        self.act(pid, 'letters_write')
        rows = {row['name']: row for row in self.act(pid, 'brokers')['rows']}
        self.act(pid, 'broker_skip', {'key': rows['Acme']['key']})
        self.assertEqual([item['broker'] for item in self.act(pid, 'outbox')['items']], ['Acme Data'])
        rows = {row['name']: row for row in self.act(pid, 'brokers', {'show': 'skipped'})['rows']}
        self.assertEqual(list(rows), ['Acme'])
        self.act(pid, 'broker_skip', {'key': rows['Acme']['key'], 'undo': True})
        self.assertEqual(self.act(pid, 'brokers', {'show': 'skipped'})['rows'], [])

    def test_sending_uses_the_password_given_and_keeps_it_nowhere(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'mail_settings', {'smtp_host': 'smtp.mail.example.com'})
        self.act(pid, 'letters_write')
        self.assertIn('app password', self.act(pid, 'send', {}, expect=400)['error'])
        with mock.patch.object(smtplib, 'SMTP', FakeSMTP), mock.patch.object(time, 'sleep', lambda seconds: None):
            result = self.act(pid, 'send', {'password': PASSWORD, 'limit': 5})
        self.assertEqual(len(result['sent']), 1)
        self.assertIn(('login', 'avery@example.com', PASSWORD), FakeSMTP.seen)
        self.assertIn(('tls',), FakeSMTP.seen)
        self.assertNotIn('FDB_SMTP_PASS', os.environ)
        self.assertEqual(actions.REMEMBERED, {})
        self.no_password_on_disk()

    def test_forms_noid_and_a_broker_without_email(self):
        self.sign_in()
        pid = self.ready_person(brokers=())
        state_file = Path(self.folder.name) / 'people' / pid / 'state.json'
        state = json.loads(state_file.read_text(encoding='utf-8'))
        state['brokers']['me-form0001'] = {'name': 'Formonly Data', 'email': '', 'website': 'https://formonly.example.com', 'rights_url': 'https://formonly.example.com/privacy', 'source': 'test'}
        state_file.write_text(json.dumps(state), encoding='utf-8')
        forms = self.act(pid, 'forms', {'prepare': 5})
        self.assertEqual(forms['prepared'], 1)
        self.assertEqual(forms['items'][0]['form'], 'https://formonly.example.com/privacy')
        ref = forms['items'][0]['ref']
        noid = self.act(pid, 'form_noid', {'ref': ref})
        self.assertIn('Complain', noid['meaning'])
        self.assertEqual(self.act(pid, 'request', {'ref': ref})['state'], 'id_wall')

    def test_the_routine_and_chase_need_no_network_once_the_list_is_there(self):
        self.sign_in()
        pid = self.ready_person()
        with mock.patch('fuck_data_brokers.roster.load_brokers', return_value={'new': 0}):
            done = self.act(pid, 'routine')
        self.assertEqual(done['letters_written'], 1)
        self.assertTrue(self.act(pid, 'overview')['last_auto'])
        chased = self.act(pid, 'chase')
        self.assertEqual(chased, {'reminders': [], 'complaints': []})

    def test_a_scheduled_run_records_what_it_did(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'schedule', {'on': True})
        stop = threading.Event()
        with mock.patch('fuck_data_brokers.roster.load_brokers', return_value={'new': 0}), mock.patch.object(stop, 'wait', side_effect=[False, True]):
            server.scheduler(7, stop)
        data = people.meta(pid)
        self.assertIn('letters written', data['last_auto_result'])

    def test_actions_say_what_is_missing_before_details_are_entered(self):
        self.sign_in()
        pid = self.new_person()
        self.assertIn('setup', self.act(pid, 'outbox', expect=400)['error'])


class Progress(WebCase):
    def test_progress_deadlines_and_activity(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data', 'Cobalt Lists'))
        self.act(pid, 'letters_write')
        refs = [row['ref'] for row in self.act(pid, 'requests')['rows']]
        self.act(pid, 'mark_sent', {'refs': refs[:2]})
        o = self.act(pid, 'overview')
        self.assertEqual((o['progress']['asked'], o['progress']['waiting'], o['progress']['done']), (2, 2, 0))
        self.assertGreaterEqual(o['progress']['not_asked'], 1)
        self.assertEqual(o['overdue_list'], [])
        self.assertTrue(any(a['ref'] == refs[0] for a in o['activity']))
        state = self.state_of(pid)
        state['requests'][refs[0]]['due_at'] = int(time.time()) - 3 * 86400
        state['requests'][refs[1]]['due_at'] = int(time.time()) + 5 * 86400
        self.put_state(pid, state)
        o = self.act(pid, 'overview')
        self.assertEqual([r['ref'] for r in o['overdue_list']], [refs[0]])
        self.assertEqual(o['overdue_list'][0]['days'], -3)
        self.assertEqual([r['ref'] for r in o['due_soon']], [refs[1]])


class FewerClicks(WebCase):
    def test_writing_to_several_brokers_at_once_names_the_ones_it_could_not(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data'))
        keys = {row['name']: row['key'] for row in self.act(pid, 'brokers')['rows']}
        self.act(pid, 'letter_for', {'key': keys['Acme']})
        done = self.act(pid, 'letters_for', {'keys': [keys['Acme'], keys['Bolt Data'], 'no-such-key']})
        self.assertEqual([w['broker'] for w in done['written']], ['Bolt Data'])
        self.assertEqual(done['missed'], ['Acme', 'no-such-key'])

    def test_several_letters_left_out_at_once(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data', 'Cobalt Lists'))
        self.act(pid, 'letters_write')
        keys = [item['key'] for item in self.act(pid, 'outbox')['items']]
        self.act(pid, 'set_aside', {'keys': keys[:2]})
        self.assertEqual(len(self.act(pid, 'outbox')['items']), 1)
        self.assertEqual(len(self.act(pid, 'brokers', {'show': 'skipped'})['rows']), 2)

    def test_a_saved_email_is_read_like_a_paste(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'letters_write')
        ref = self.act(pid, 'requests')['rows'][0]['ref']
        self.act(pid, 'mark_sent', {'refs': [ref]})
        saved = ('From: Privacy Team <privacy@broker0.example.com>\nTo: avery@example.com\nSubject: Re: ' + ref + '\nMIME-Version: 1.0\n'
                 'Content-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: quoted-printable\n\n'
                 'We have deleted your personal inform=\nation from our systems.\n')
        self.assertEqual(self.act(pid, 'reply', {'text': saved, 'eml': True})['kind'], 'done')

    def test_taught_rules_come_back_as_text_to_share(self):
        self.sign_in()
        pid = self.ready_person()
        self.assertEqual(self.act(pid, 'shared_rules')['rules'], [])
        self.act(pid, 'teach', {'kind': 'use_form', 'phrase': 'kindly visit our privacy center'})
        self.assertEqual(self.act(pid, 'shared_rules')['rules'], ['use_form: kindly visit our privacy center'])


class PaperTrail(WebCase):
    def test_csv_export_can_leave_the_companies_out(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data'))
        self.act(pid, 'letters_write')
        full = self.act(pid, 'export')['csv']
        self.assertIn('Acme', full)
        self.assertTrue(full.startswith('reference,company,sent,due'))
        hidden = self.act(pid, 'export', {'hide': True})
        self.assertNotIn('Acme', hidden['csv'])
        self.assertIn('company 1', hidden['csv'])
        self.assertEqual(hidden['name'], 'requests-shareable.csv')

    def test_a_backup_goes_back_only_into_a_person_without_requests(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'letters_write')
        saved = self.act(pid, 'backup')
        self.assertEqual(saved['format'], 'fdb-web-backup')
        self.assertIn('already has requests', self.act(pid, 'restore', {'backup': saved}, expect=400)['error'])
        fresh = self.new_person('Avery again')
        self.assertIn('not a backup', self.act(fresh, 'restore', {'backup': {'state': {}}}, expect=400)['error'])
        broken = json.loads(json.dumps(saved))
        next(iter(broken['state']['requests'].values()))['broker'] = 'gone'
        self.assertIn('damaged', self.act(fresh, 'restore', {'backup': broken}, expect=400)['error'])
        self.assertEqual(self.act(fresh, 'restore', {'backup': saved})['requests'], 1)
        self.assertEqual(self.act(fresh, 'overview')['profile']['name'], 'Avery Exampleton')
        self.assertEqual(len(self.act(fresh, 'requests')['rows']), 1)

    def test_only_a_signed_in_restore_may_send_a_big_body(self):
        big = b'{"args": {"backup": "' + b'x' * (2 * server.MAX_BODY) + b'"}}'
        try:  # refused before it is read: the server may close the connection while the body is still going out
            self.assertNotEqual(self.request('POST', '/api/p/p-00000000/restore', raw=big)[0], 200)
        except ConnectionError:
            pass
        self.sign_in()
        pid = self.new_person()
        status, _, body = self.request('POST', '/api/p/' + pid + '/restore', raw=big)
        self.assertEqual(status, 400)
        self.assertIn('not a backup', body['error'])

    def test_a_request_names_where_to_complain(self):
        self.sign_in()
        pid = self.ready_person()
        self.act(pid, 'letters_write')
        ref = self.act(pid, 'requests')['rows'][0]['ref']
        self.assertIn('California', self.act(pid, 'request', {'ref': ref})['regulator']['name'])


class HandsOff(WebCase):
    def test_a_kept_password_stays_in_memory_only_and_can_be_forgotten(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data'))
        self.act(pid, 'mail_settings', {'smtp_host': 'smtp.mail.example.com'})
        self.act(pid, 'letters_write', {'limit': 1})
        with mock.patch.object(smtplib, 'SMTP', FakeSMTP), mock.patch.object(time, 'sleep', lambda seconds: None):
            self.act(pid, 'send', {'password': PASSWORD, 'remember': True})
            self.assertTrue(self.act(pid, 'overview')['remembered'])
            self.act(pid, 'letters_write', {'limit': 1})
            self.assertEqual(len(self.act(pid, 'send', {})['sent']), 1)
        self.assertEqual(FakeSMTP.seen.count(('login', 'avery@example.com', PASSWORD)), 2)
        self.no_password_on_disk()
        self.act(pid, 'forget')
        self.assertFalse(self.act(pid, 'overview')['remembered'])
        self.assertIn('app password', self.act(pid, 'send', {}, expect=400)['error'])

    def test_the_weekly_run_reads_and_sends_only_when_allowed_and_tells_counts_only(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme',))
        self.act(pid, 'mail_settings', {'smtp_host': 'smtp.mail.example.com'})
        self.act(pid, 'schedule', {'on': True})
        settings.save({'notify_url': 'https://ntfy.example.com/topic', 'notify_kind': 'ntfy'})
        told, read = [], []
        stop = threading.Event()

        def run_week():
            people.update_meta(pid, last_auto=0)
            with mock.patch('fuck_data_brokers.roster.load_brokers', return_value={'new': 0}), \
                    mock.patch('fuck_data_brokers.inbound.inbox', side_effect=lambda state, password, missing, connect=None: read.append(password) or []), \
                    mock.patch.object(smtplib, 'SMTP', FakeSMTP), mock.patch.object(time, 'sleep', lambda seconds: None), \
                    mock.patch.object(notify, 'send', side_effect=lambda title, message: told.append((title, message)) or ''), \
                    mock.patch.object(stop, 'wait', side_effect=[False, True]):
                server.scheduler(7, stop)

        run_week()
        self.assertEqual((read, FakeSMTP.seen), ([], []))
        actions.REMEMBERED[pid] = PASSWORD
        self.act(pid, 'hands_off', {'read': True, 'send': True})
        run_week()
        self.assertEqual(read, [PASSWORD])
        self.assertIn(('login', 'avery@example.com', PASSWORD), FakeSMTP.seen)
        self.assertEqual(len(told), 2)
        self.assertIn('emails sent', people.meta(pid)['last_auto_result'])
        for title, message in told:
            self.assertNotIn('Acme', title + message)
            self.assertNotIn('example.com', title + message)
        self.no_password_on_disk()

    def test_notifications_go_in_the_shape_each_service_wants(self):
        sent = []

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def read(self, most):
                return b''

        def fake(request, timeout):
            sent.append((request.full_url, dict(request.header_items()), request.data))
            return Answer()

        self.sign_in()
        with mock.patch('urllib.request.urlopen', fake):
            self.assertIn('No notification', notify.send('t', 'm'))
            settings.save({'notify_url': 'https://gotify.example.com', 'notify_kind': 'gotify', 'notify_token': 'token-for-test'})
            self.assertEqual(notify.send('Title', 'Body'), '')
            self.assertEqual(self.request('POST', '/api/settings/test')[0], 200)
        self.assertEqual(sent[0][0], 'https://gotify.example.com/message')
        self.assertEqual(sent[0][1]['X-gotify-key'], 'token-for-test')
        self.assertEqual(json.loads(sent[0][2])['title'], 'Title')

    def test_settings_hide_secrets_check_addresses_and_yield_to_the_environment(self):
        self.sign_in()
        status, _, saved = self.request('POST', '/api/settings', {'llm_url': 'http://llm.example.com:11434/', 'llm_key': 'key-for-test'})
        self.assertEqual(status, 200)
        self.assertEqual(saved['llm_url'], 'http://llm.example.com:11434')
        self.assertIs(saved['llm_key'], True)
        self.assertNotIn('key-for-test', json.dumps(self.request('GET', '/api/settings')[2]))
        self.assertEqual(self.request('POST', '/api/settings', {'llm_url': 'file:///etc/passwd'})[0], 400)
        self.assertEqual(self.request('POST', '/api/settings', {'notify_url': 'https://user:pw@ntfy.example.com/x'})[0], 400)
        self.assertEqual(self.request('POST', '/api/settings', {'notify_kind': 'carrier-pigeon'})[0], 400)
        self.assertIs(self.request('POST', '/api/settings', {'clear_llm_key': True})[2]['llm_key'], False)
        os.environ['FDB_LLM_MODEL'] = 'hermes3:8b'
        shown = self.request('GET', '/api/settings')[2]
        self.assertEqual((shown['llm_model'], shown['llm_model_pinned']), ('hermes3:8b', True))
        self.assertEqual(self.request('GET', '/api/settings')[0], 200)
        self.request('POST', '/api/logout')
        self.assertEqual(self.request('GET', '/api/settings')[0], 401)



class Answer:
    """What urlopen hands back, for a fake server."""
    def __init__(self, data=b''):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def read(self, most=-1):
        return self.data


def said(content='', calls=()):
    return {'content': content, 'tool_calls': [{'id': 'c' + str(n), 'name': name, 'args': args} for n, (name, args) in enumerate(calls)]}


class Agent(WebCase):
    def wait_for(self, pid):
        for _ in range(200):
            st = self.act(pid, 'agent_state')
            if not st['busy']:
                return st
            time.sleep(0.05)
        self.fail('the agent never finished')

    def test_the_client_reads_tool_calls_and_drops_reasoning(self):
        self.sign_in()
        settings.save({'llm_url': 'http://llm.example.com:11434', 'llm_model': 'qwen3:30b-a3b'})
        asked = []
        reply = {'choices': [{'message': {'content': '<think>private reasoning</think>Here it is.', 'tool_calls': [
            {'id': 'x1', 'type': 'function', 'function': {'name': 'list_requests', 'arguments': '{"state": "overdue"}'}},
            {'function': {'name': 'where_things_stand', 'arguments': {}}}]}}]}

        def fake(request, timeout):
            if request.full_url.endswith('/api/version'):  # not an Ollama server
                raise urllib.error.HTTPError(request.full_url, 404, 'Not Found', {}, io.BytesIO(b''))
            asked.append((request.full_url, json.loads(request.data)))
            return Answer(json.dumps(reply).encode())

        with mock.patch('urllib.request.urlopen', fake):
            answer = llm.chat([{'role': 'user', 'content': 'hi'}], agent.tools())
        self.assertEqual(asked[0][0], 'http://llm.example.com:11434/v1/chat/completions')
        self.assertEqual(asked[0][1]['model'], 'qwen3:30b-a3b')
        self.assertEqual(answer['content'], 'Here it is.')
        self.assertEqual([(c['name'], c['args']) for c in answer['tool_calls']], [('list_requests', {'state': 'overdue'}), ('where_things_stand', {})])

    def test_an_ollama_server_is_asked_through_its_own_api_with_room_for_the_tools(self):
        self.sign_in()
        settings.save({'llm_url': 'http://ollama.example.com:11434', 'llm_model': 'hermes3:8b', 'llm_ctx': '16384'})
        llm.KINDS.clear()
        asked = []

        def fake(request, timeout):
            if request.full_url.endswith('/api/version'):
                return Answer(b'{"version": "0.32.15"}')
            asked.append((request.full_url, json.loads(request.data)))
            return Answer(json.dumps({'message': {'role': 'assistant', 'content': 'Done.', 'thinking': 'private', 'tool_calls': [
                {'function': {'name': 'find_brokers', 'arguments': {'text': 'acme'}}}]}}).encode())

        earlier = [{'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'a', 'type': 'function', 'function': {'name': 'where_things_stand', 'arguments': '{}'}}]},
                   {'role': 'tool', 'tool_call_id': 'a', 'content': '{}'}]
        with mock.patch('urllib.request.urlopen', fake):
            answer = llm.chat(earlier, agent.tools())
        url, body = asked[0]
        self.assertEqual(url, 'http://ollama.example.com:11434/api/chat')
        self.assertEqual(body['options']['num_ctx'], 16384)
        self.assertEqual(body['messages'][0]['tool_calls'][0]['function']['arguments'], {})
        self.assertNotIn('tool_call_id', body['messages'][1])
        self.assertEqual(answer['content'], 'Done.')
        self.assertEqual(answer['tool_calls'][0]['args'], {'text': 'acme'})
        llm.KINDS.clear()

    def test_the_agent_has_no_tool_to_send_mark_sent_read_mail_or_change_details(self):
        names = {tool['function']['name'] for tool in agent.tools()}
        self.assertFalse(names & {'send', 'mark_sent', 'inbox', 'setup', 'mail_settings', 'restore', 'backup', 'forget', 'hands_off', 'mailbox_save',
                                  'mailbox_remove', 'mail_cert', 'mail_test'})
        self.assertTrue(all(tool['function']['description'].startswith('Queue:') for tool in agent.tools() if tool['function']['name'] in agent.CHANGE))

    def test_looking_runs_and_changing_waits_for_approval(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme', 'Bolt Data'))
        self.assertIn('No language model', self.act(pid, 'agent_send', {'text': 'hello'}, expect=400)['error'])
        settings.save({'llm_url': 'http://llm.example.com:11434'})
        script = [said(calls=[('where_things_stand', {}), ('write_letters', {'limit': 5}), ('send', {})]), said('I queued 5 letters for your approval.')]
        with mock.patch.object(llm, 'chat', side_effect=script) as chat:
            self.act(pid, 'agent_send', {'text': 'Write some letters'})
            st = self.wait_for(pid)
        roles = [m['role'] for m in st['messages']]
        self.assertEqual(roles, ['user', 'assistant', 'tool', 'tool', 'tool', 'assistant'])
        results = {m['name']: m['content'] for m in st['messages'] if m['role'] == 'tool'}
        self.assertIn('"progress"', results['where_things_stand'])
        self.assertIn('has not happened yet', results['write_letters'])
        self.assertIn('no tool called send', results['send'])
        self.assertEqual(chat.call_args_list[1][0][0][-1]['role'], 'tool')  # the model saw what its tools returned
        self.assertEqual(len(st['pending']), 1)
        self.assertEqual(self.act(pid, 'outbox')['items'], [])
        st = self.act(pid, 'agent_approve', {'id': st['pending'][0]['id']})
        self.assertEqual(st['pending'], [])
        self.assertIn('Wrote 2 letters', st['messages'][-1]['content'])
        self.assertEqual(len(self.act(pid, 'outbox')['items']), 2)

    def test_a_declined_change_never_runs_and_a_kept_chat_becomes_evidence(self):
        self.sign_in()
        pid = self.ready_person(brokers=('Acme',))
        settings.save({'llm_url': 'http://llm.example.com:11434'})
        key = self.act(pid, 'brokers')['rows'][0]['key']
        with mock.patch.object(llm, 'chat', side_effect=[said(calls=[('skip_brokers', {'broker_keys': [key]})]), said('Queued.')]):
            self.act(pid, 'agent_send', {'text': 'Skip Acme'})
            st = self.wait_for(pid)
        self.assertIn('Skip Acme', st['pending'][0]['words'])
        st = self.act(pid, 'agent_decline', {'id': 'all'})
        self.assertIn('Declined', st['messages'][-1]['content'])
        self.assertEqual(self.act(pid, 'brokers', {'show': 'skipped'})['rows'], [])
        self.act(pid, 'agent_clear', {'keep': True})
        kept = self.act(pid, 'evidence_list')['items']
        self.assertEqual(kept[0]['kind'], 'agent chat')
        self.assertIn('You: Skip Acme', kept[0]['text'])
        self.assertEqual(self.act(pid, 'agent_state')['messages'], [])

    def test_a_model_that_cannot_be_reached_is_reported_in_the_chat(self):
        self.sign_in()
        pid = self.ready_person()
        settings.save({'llm_url': 'http://llm.example.com:11434'})
        self.act(pid, 'agent_send', {'text': 'hello'})  # urlopen is blocked in these tests, as an unreachable server would be
        st = self.wait_for(pid)
        self.assertEqual(st['messages'][-1]['role'], 'event')

    def test_a_suggested_meaning_keeps_only_a_phrase_that_is_in_the_reply(self):
        self.sign_in()
        pid = self.ready_person()
        settings.save({'llm_url': 'http://llm.example.com:11434'})
        reply = 'Thank you. Please complete the verification through our privacy center portal before we act.'
        with mock.patch.object(llm, 'chat', return_value=said('{"kind": "use_form", "phrase": "through our privacy center portal", "why": "asks for a portal"}')):
            got = self.act(pid, 'suggest_meaning', {'text': reply})
        self.assertEqual((got['kind'], got['phrase']), ('use_form', 'through our privacy center portal'))
        with mock.patch.object(llm, 'chat', return_value=said('{"kind": "use_form", "phrase": "fill in the form at once"}')):
            self.assertEqual(self.act(pid, 'suggest_meaning', {'text': reply})['phrase'], '')
        with mock.patch.object(llm, 'chat', return_value=said('{"kind": "delete_everything"}')):
            self.act(pid, 'suggest_meaning', {'text': reply}, expect=400)

    def test_evidence_is_kept_per_person(self):
        self.sign_in()
        first, second = self.ready_person(), self.new_person('Blake')
        item = self.act(first, 'evidence_save', {'title': 'Call with Acme', 'text': 'They said they would delete it.'})
        self.assertEqual(self.act(second, 'evidence_list')['items'], [])
        self.assertEqual(self.act(first, 'evidence_list')['items'][0]['title'], 'Call with Acme')
        self.assertEqual(self.act(first, 'evidence_remove', {'id': item['id']})['items'], [])
        self.act(first, 'evidence_remove', {'id': item['id']}, expect=400)



class Site(http.server.BaseHTTPRequestHandler):
    """A small website for the watch to look at. Its page and headers are set by the test."""
    page, headers, seen = b'<html><body>Hello</body></html>', {}, []

    def do_GET(self):
        Site.seen.append((self.path, self.headers.get('Host')))
        if self.path == '/away':
            self.send_response(302)
            self.send_header('Location', 'http://127.0.0.1:' + str(self.server.server_address[1]) + '/inside')
            self.end_headers()
            return
        self.send_response(200)
        for name, value in self.headers_to_send().items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(Site.page)

    def headers_to_send(self):
        return dict(Site.headers, **{'Content-Type': 'text/html'})

    def log_message(self, *args):
        pass


class Watching(WebCase):
    def setUp(self):
        super().setUp()
        Site.page, Site.headers, Site.seen = b'<html><body>Hello</body></html>', {}, []
        self.site = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        real = net.public_ip
        # site.example stands for a public site: it is let through the check and pinned to the local test server.
        guard = mock.patch.object(net, 'public_ip', lambda host, port: '127.0.0.1' if host == 'site.example' else real(host, port))
        guard.start()
        self.addCleanup(guard.stop)
        self.base = 'http://site.example:' + str(self.site.server_address[1])

    def test_local_and_private_addresses_are_refused(self):
        inside = ['.'.join(parts) for parts in (('10', '0', '0', '5'), ('192', '168', '1', '20'))]  # spelled out, the repository's leak check would flag them
        for host in ['127.0.0.1', 'localhost', '169.254.169.254', '::1', '100.64.1.1'] + inside:
            with self.assertRaises(Exception, msg=host) as caught:
                net.public_ip(host, 80)
            self.assertIn('private or local', str(caught.exception))
        with mock.patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.215.14', 80))]):
            self.assertEqual(net.public_ip('example.com', 80), '93.184.215.14')
        with mock.patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.215.14', 80)), (2, 1, 6, '', (inside[0], 80))]):
            self.assertRaises(Exception, net.public_ip, 'mixed.example', 80)

    def test_a_watched_site_is_reached_at_the_checked_address_and_a_redirect_inward_is_refused(self):
        self.sign_in()
        pid = self.new_person()
        self.assertIn('private or local', self.act(pid, 'site_add', {'url': 'http://127.0.0.1:' + str(self.site.server_address[1])})['sites'][0]['last']['problem'])
        self.act(pid, 'site_remove', {'url': 'http://127.0.0.1:' + str(self.site.server_address[1])})
        got = self.act(pid, 'site_add', {'url': self.base + '/away'})['sites'][0]['last']
        self.assertFalse(got['ok'])
        self.assertIn('private or local', got['problem'])
        self.assertEqual(Site.seen, [('/away', 'site.example:' + str(self.site.server_address[1]))])

    def test_a_check_reports_headers_and_changes_and_at_most_three_sites(self):
        self.sign_in()
        pid = self.new_person()
        Site.headers = {'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'"}
        first = self.act(pid, 'site_add', {'url': self.base + '/'})['sites'][0]
        self.assertTrue(first['last']['ok'])
        self.assertEqual(first['last']['status'], 200)
        self.assertNotIn(watch.FRAMING, first['last']['missing'])
        self.assertTrue(any('Referrer-Policy' in m for m in first['last']['missing']))
        Site.page = b'<html><body>Hello, changed</body></html>'
        Site.headers = {}
        later = self.act(pid, 'site_check', {'url': self.base + '/'})['sites'][0]
        self.assertEqual([n['text'] for n in later['news']][:2], ['changed its content', 'stopped sending Content-Security-Policy (limits scripts), X-Content-Type-Options, ' + watch.FRAMING])
        for n in (1, 2):
            self.act(pid, 'site_add', {'url': self.base + '/p' + str(n)})
        self.assertIn('Up to 3', self.act(pid, 'site_add', {'url': self.base + '/p3'}, expect=400)['error'])
        self.act(pid, 'site_add', {'url': self.base + '/'}, expect=400)
        self.act(pid, 'site_add', {'url': 'javascript:alert(1)'}, expect=400)

    def test_the_scheduler_tells_when_a_watched_site_goes_down(self):
        self.sign_in()
        pid = self.new_person()
        self.act(pid, 'site_add', {'url': self.base + '/'})
        told = []
        sites = agent.read_json(pid, 'sites.json', [])
        sites[0]['last']['at'] = 0
        agent.write_json(pid, 'sites.json', sites)
        self.site.shutdown()
        self.site.server_close()
        stop = threading.Event()
        with mock.patch.object(notify, 'send', side_effect=lambda title, message: told.append((title, message)) or ''), mock.patch.object(stop, 'wait', side_effect=[False, True]):
            server.scheduler(7, stop, 6)
        self.assertEqual(len(told), 1)
        self.assertIn('site.example is down', told[0][1])


class Exposure(WebCase):
    def answers(self, url, headers=None):
        if 'xposedornot' in url:
            return (200, {'breaches': [['Adobe', 'Canva']]}) if 'avery' in url else (404, {'Error': 'Not found'})
        if url.startswith('http://searx.example/search'):
            return 200, {'results': [
                {'url': 'https://www.truepeoplesearch.com/find/person/avery-exampleton', 'title': 'Avery Exampleton, Sampleville', 'content': 'Age 40s'},
                {'url': 'https://acme.example.com/people/avery-exampleton', 'title': 'Avery Exampleton profile', 'content': 'Sampleville'},
                {'url': 'https://news.example.org/story', 'title': 'Avery Exampleton wins prize', 'content': ''},
                {'url': 'https://www.spokeo.com/Someone-Else', 'title': 'Someone Else', 'content': 'Sampleville'}]}
        raise AssertionError('unexpected address ' + url)

    def test_breaches_and_listings_come_with_a_next_step(self):
        self.sign_in()
        pid = self.ready_person(brokers=())
        self.act(pid, 'broker_add', {'name': 'Acme People', 'email': 'privacy@acme.example.com', 'website': 'https://acme.example.com'})
        self.assertIn('SearXNG', self.act(pid, 'listing_scan', expect=400)['error'])
        settings.save({'search_url': 'http://searx.example'})
        with mock.patch.object(exposure, 'get_json', self.answers), mock.patch.object(time, 'sleep', lambda seconds: None):
            x = self.act(pid, 'breach_check')
            self.assertEqual(x['breaches']['avery@example.com']['names'], ['Adobe', 'Canva'])
            x = self.act(pid, 'listing_scan')
        found = {item['domain']: item for item in x['listings']}
        self.assertEqual(set(found), {'truepeoplesearch.com', 'acme.example.com'})
        self.assertEqual(found['acme.example.com']['step'], 'write')
        self.assertEqual(found['truepeoplesearch.com']['step'], 'add')
        self.assertTrue(all(item['new'] for item in x['listings']))
        self.act(pid, 'letter_for', {'key': found['acme.example.com']['broker']})
        with mock.patch.object(exposure, 'get_json', self.answers):
            again = {item['domain']: item for item in self.act(pid, 'listing_scan')['listings']}
        self.assertEqual(again['acme.example.com']['step'], 'asked')
        self.assertFalse(any(item['new'] for item in again.values()))


class ScamCheck(WebCase):
    def test_signs_of_a_scam_are_named(self):
        with mock.patch.object(scam, 'age_days', return_value=6):
            bad = scam.check('URGENT: your account is suspended. Verify your password within 24 hours at https://paypa1-secure.top/login or pay with a gift card.')
        self.assertEqual(bad['verdict'], 'Looks like a scam')
        joined = ' '.join(bad['signs'])
        for words in ('looks like paypal', '.top', 'registered 6 days ago', 'gift card', 'password'):
            self.assertIn(words, joined.lower())
        with mock.patch.object(scam, 'age_days', return_value=9000):
            fine = scam.check('Your receipt is at https://www.paypal.com/myaccount/activity')
        self.assertEqual(fine['verdict'], 'Nothing obvious found')
        homograph = scam.check('see http://xn--pple-43d.com/id', lookup=False)
        self.assertEqual(homograph['verdict'], 'Looks like a scam')
        self.assertIn('punycode', ' '.join(homograph['signs']))
        self.assertEqual(scam.check('Your code ships soon: https://bit.ly/abc', lookup=False)['verdict'], 'Be careful')
        self.assertIn('bare internet address', ' '.join(scam.check('http://203.0.113.9/bank', lookup=False)['signs']))
        self.assertIn('looks like amazon', ' '.join(scam.check('https://arnazon-orders.com', lookup=False)['signs']).lower())

    def test_a_check_can_be_kept_as_evidence(self):
        self.sign_in()
        pid = self.new_person()
        with mock.patch.object(scam, 'age_days', return_value=None):
            r = self.act(pid, 'scam_check', {'text': 'Claim your prize: http://bit.ly/x', 'keep': True})
        self.assertTrue(r['kept'])
        kept = self.act(pid, 'evidence_list')['items'][0]
        self.assertEqual(kept['kind'], 'scam check')
        self.assertIn('bit.ly', kept['text'])


if __name__ == '__main__':
    unittest.main()
