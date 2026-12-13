"""Mail, links and pages made to mislead the tool: none of them changes a request, sends you anywhere, or holds up a run."""

import contextlib
import io
import json
import os
import socket
import time
from pathlib import Path
from unittest import mock

from fuck_data_brokers import addresses, commands, errors, formcheck, inbound, mcp_server, pages, person, persona, replies, roster, storage, tracker

from .support import FdbCase


def mail(sender, subject, body, extra=''):
    return ('From: ' + sender + '\r\nSubject: ' + subject + '\r\nMessage-ID: <' + str(time.perf_counter_ns()) + '@elsewhere.example.net>\r\n' + extra + '\r\n' + body + '\r\n').encode('utf-8')


class HardeningTests(FdbCase):
    def read(self, request, how, raw, ref=''):
        sent = {request['ref']: self.state['requests'][request['ref']]}
        return inbound.read_message(self.state, self.state['profile'], sent, {'avery@example.com'}, set(), ref or (None if how == 'bounce' else request['ref']), how, raw)

    def test_mail_dressed_as_a_bounce_is_only_ever_a_bounce(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        address, before = broker['email'], dict(self.state['requests'][request['ref']])
        claims = ('We have deleted all of your personal information from our systems.',
                  'This mailbox is no longer monitored. Please send your request to noreply@' + address.split('@')[1] + ' instead.',
                  'To delete your data please use our web form: https://' + address.split('@')[1] + '/form')
        for claim in claims:
            # Anyone can write "mailer-daemon" in front of a broker's domain, and the broker's address is public.
            for subject in ('Update', 'Re: [' + request['ref'] + ']'):
                found = self.read(request, 'domain', mail('mailer-daemon@' + address.split('@')[1], subject, address + '\r\n' + claim))
                self.assertEqual(found['kind'], 'unconfirmed', claim)
                self.assertIsNone(found['answer'])
            self.assertEqual((broker['email'], self.state['requests'][request['ref']]), (address, before), claim)
        # A delivery report without the request's reference, or the ID its letter went out with, names no request.
        report = 'Content-Type: multipart/report; report-type=delivery-status; boundary=x\r\n'
        parts = '--x\r\nContent-Type: text/plain\r\n\r\nYour message to ' + address + ' could not be delivered. The address was not found.\r\n--x\r\nContent-Type: message/delivery-status\r\n\r\nAction: failed\r\n--x--'
        self.assertEqual(self.read(request, 'domain', mail('postmaster@' + address.split('@')[1], 'Undeliverable', parts, report))['kind'], 'unconfirmed')
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'sent')
        # A true one, which quotes the letter it could not deliver, still counts.
        true = parts.replace('could not be delivered', 'could not be delivered (Subject: request [' + request['ref'] + '])')
        found = self.read(request, 'domain', mail('postmaster@' + address.split('@')[1], 'Undeliverable', true, report))
        self.assertEqual(found['kind'], 'bounced')

    def test_a_link_that_reads_as_theirs_and_opens_elsewhere_is_not_their_form(self):
        self.person()
        broker = self.state['brokers']['ca-1']
        for link in ('https://collector.example.net\\@broker1.example.com/form', 'https://collector.example.net\\.broker1.example.com/form',
                     'https://broker1.example.com@collector.example.net/form', 'https://privacy@broker1.example.com/form', 'https://broker1.example.com\\form'):
            self.assertFalse(formcheck.form_host_allowed(link, broker), link)
            self.assertEqual(formcheck.form_link('To delete your data use our form: ' + link, broker, self.state['profile']), '', link)
        self.assertTrue(formcheck.form_host_allowed('https://broker1.example.com/form', broker))
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        site = broker['email'].split('@')[1]
        found = replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our web form: https://collector.example.net\\@' + site + '/form')
        self.assertEqual(found['kind'], 'use_form')
        self.assertNotIn('collector', formcheck.request_form(self.state, self.state['requests'][request['ref']]))

    def test_a_form_page_is_read_only_from_public_websites(self):
        self.person()
        broker = self.state['brokers']['ca-1']
        listener = socket.create_server(('127.0.0.1', 0))
        listener.setblocking(False)
        here = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', listener.getsockname()[1]))]
        with listener, mock.patch.object(persona.socket, 'getaddrinfo', return_value=here):
            with self.assertRaises(OSError):  # their name points to this computer
                formcheck.read_page('https://broker1.example.com/privacy', broker)
            with self.assertRaises(BlockingIOError, msg='nothing connected to this computer'):
                listener.accept()
        # A broker added by hand with this computer as its website is not read either, and the person is told.
        key = roster.add_broker(self.state, 'Loopback Lists', 'privacy@loopback.example.com', 'https://localhost:8443')
        request = {'ref': 'req-00000001', 'broker': key, 'log': []}
        self.state['requests'][request['ref']] = request
        with self.assertRaises(errors.Oops) as told:
            formcheck.form_check(self.state, request['ref'], 'https://localhost:8443/admin')
        self.assertIn('could not be read', str(told.exception))

    def test_a_page_or_reply_made_to_stall_the_reader_does_not(self):
        started = time.perf_counter()
        self.assertEqual(addresses.clean_email('-' * 200000), '')
        self.assertEqual(addresses.clean_email('a.' * 100000 + ' Privacy@Broker.example.com'), 'privacy@broker.example.com')
        self.assertEqual(addresses.clean_email('x' * 50 + 'privacy@broker.example.com'), 'x' * 50 + 'privacy@broker.example.com')
        request = self.sent_request()
        for flood in ('for more information ', 'if you have more information ', 'a', '<', 'privacy.', 'if you need more details ',
                      'we have not found any records ', 'your do not sell request has been processed; ', 'request types we processed: 1. do not sell '):
            replies.read_reply(self.state, request['ref'], flood * (600000 // len(flood)))  # whatever it reads as, it is read promptly
        # A label for their number with a long run of spaces after it and no number: looking for the number took the cube
        # of the run's length, and 4000 spaces took over a minute.
        self.assertEqual(replies.their_ref('Your ticket' + ' ' * 99000 + '!'), '')
        replies.read_reply(self.state, request['ref'], 'Your ticket' + ' ' * 99000 + '!')
        self.assertEqual(replies.their_ref('Ticket :  (# 48213'), '48213', 'the spaces it takes between the label and the number are the same')
        self.assertLess(time.perf_counter() - started, 30, 'each of these used to take minutes')
        # A form page nested deeper than any real one is an unknown form, not a crash.
        deep = '<script id="dsar-components-state" type="application/json">' + '[' * 100000 + ']' * 100000 + '</script>'
        self.assertEqual(formcheck.check_form('https://broker1.example.com/form', {}, read=lambda url, broker: deep)['made_with'], 'unknown')

    def test_words_from_outside_cannot_redraw_the_window_they_are_printed_in(self):
        self.person()
        key = roster.add_broker(self.state, 'Evil\x1b[2J\x1b]0;title\x07 Co', 'privacy@evil.example.com')
        self.assertEqual(self.state['brokers'][key]['name'], 'Evil [2J ]0;title Co')
        request = self.sent_request()
        address = self.state['brokers'][request['broker']]['email']
        found = self.read(request, 'bounce', mail('mailer-daemon@elsewhere.example.net', '=?utf-8?b?G1sySkJPT00=?= failed ' + 'x' * 900, request['ref'] + ' ' + address + ' could not be delivered'))
        self.assertEqual(found['kind'], 'unconfirmed')
        self.assertNotIn('\x1b', found['subject'])
        self.assertLessEqual(len(found['subject']), 200)
        page = '<form><label for="a">Name\x1b[2J</label><input id="a" name="a" required></form>'
        self.assertNotIn('\x1b', formcheck.check_form('https://broker1.example.com/form', {}, read=lambda url, broker: page)['fields'][0]['label'])
        self.assertEqual(person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sample\nville', 'C\r\nA', 'USA', 'california')['city'], 'Sample ville')

    def mcp(self, tool, **args):
        storage.save(self.state)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
        self.state = storage.load()
        return result['isError'], result['content'][0]['text']

    def test_a_company_an_assistant_adds_is_never_mailed_by_the_tool_on_its_own(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.add_broker(self.state, 'Listed By Me', 'privacy@mine.example.com')
        failed, text = self.mcp('fdb_add_broker', name='Someone The Assistant Was Told About', email='inbox@elsewhere.example.net')
        self.assertFalse(failed)
        self.assertIn('will not send it', text)
        self.assertEqual(json.loads(self.mcp('fdb_write_letters')[1])['written'], 2)
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}):
            sent = json.loads(self.mcp('fdb_send')[1])
            self.assertEqual([message['To'] for message in seen['messages']], ['privacy@mine.example.com'])
            self.assertEqual(sent['not_sent'], ['Someone The Assistant Was Told About'])
            self.assertEqual(tracker.routine(self.state, 0, send=True)['sent'], [], 'nor by a scheduled run')
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                commands.do_send(self.state)
            self.assertIn('Not sent: Someone The Assistant Was Told About', shown.getvalue())
            self.assertEqual(len(seen['messages']), 1)
            # It waits on the send page, where the person sees the address; adding it themselves says they have.
            self.assertIn('inbox@elsewhere.example.net', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))
            roster.add_broker(self.state, 'Someone', 'inbox@elsewhere.example.net')
            self.assertEqual(len(tracker.send_all(self.state)), 1)
            self.assertEqual(seen['messages'][-1]['To'], 'inbox@elsewhere.example.net')

    def test_only_the_person_chooses_the_domain_their_letters_are_sent_from(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        failed, text = self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='california', alias_domain='collector.example.net')
        self.assertTrue(failed)
        self.assertIn('Only the person', text)
        self.assertEqual(self.state['profile']['alias_domain'], 'optout.example.net')
        for same in ({}, {'alias_domain': 'optout.example.net'}):  # left out or repeated, it stays as the person set it
            self.assertFalse(self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', city='Newtown', place='california', **same)[0])
            self.assertEqual((self.state['profile']['alias_domain'], self.state['profile']['city']), ('optout.example.net', 'Newtown'))
        self.state['profile'].pop('alias_domain')
        self.assertTrue(self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='california', alias_domain='collector.example.net')[0])
        self.assertNotIn('alias_domain', self.state['profile'])

    def test_mail_your_provider_says_is_not_from_the_broker_changes_nothing(self):
        request = self.sent_request()
        address = self.state['brokers'][request['broker']]['email']
        deleted = 'We have deleted all of your personal information from our systems.'
        subject = 'Re: [' + request['ref'] + ']'
        for verdict in ('mx.example.com; dmarc=fail (p=none) header.from=' + address.split('@')[1], 'mx.example.com; spf=softfail smtp.mailfrom=elsewhere.example.net; dkim=none'):
            # A line the sender added below the provider's own says whatever the sender likes, and is not read.
            headers = 'Authentication-Results: ' + verdict + '\r\nAuthentication-Results: mx.example.com; dmarc=pass; spf=pass; dkim=pass\r\n'
            found = self.read(request, 'subject', mail(address, subject, deleted, headers))
            self.assertEqual((found['kind'], self.state['requests'][request['ref']]['state']), ('unconfirmed', 'sent'), verdict)
            self.assertIn('did not pass', found['meaning'])
            daemon = self.read(request, 'subject', mail('mailer-daemon@' + address.split('@')[1], subject, address + ' could not be delivered. The address was not found.', headers))
            self.assertEqual((daemon['kind'], self.state['requests'][request['ref']]['state']), ('unconfirmed', 'sent'), verdict)
        for verdict in ('', 'Authentication-Results: mx.example.com; dmarc=pass; spf=fail; dkim=pass\r\n', 'Authentication-Results: mx.example.com; spf=pass; dkim=none; dmarc=none\r\n'):
            request = self.sent_request() if verdict else request
            found = self.read(request, 'subject', mail(self.state['brokers'][request['broker']]['email'], 'Re: [' + request['ref'] + ']', deleted, verdict))
            self.assertEqual(found['kind'], 'done', verdict)
