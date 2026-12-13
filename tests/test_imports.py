"""Brokers imported from a file: what is read, what is left out and why, and that nothing imported is sent to until the
person approves it. Every domain lookup is answered by a stand-in; nothing here reaches a resolver."""

import base64
import io
import smtplib
import struct
import time
import unittest
import zipfile
from unittest import mock

from fdb_web import actions, imports
from tests.test_web import PASSWORD, FakeSMTP, WebCase

LIST = '\r\n'.join([
    'Company Name,Privacy Email,Website,Status',
    'Good Data Co,privacy@gooddata.example.org,https://gooddata.example.org,Active',
    'Free Mail Co,someone@gmail.com,https://freemail.example.org,Active',
    'Gone Domain Co,privacy@gone.example.net,https://gone.example.net,',
    'No Mail Co,privacy@nomail.example.net,,',
    'Acme People Search LLC,privacy@acme.example.org,https://acme.example.org,',
    'Copy Of Good,privacy@gooddata.example.org,https://gooddata.example.org,',
    'Expired Co,privacy@expired.example.org,,Expired',
    'Other Site Co,privacy@othersite.example.org,https://othersite.example.net,',
    'Form Only Co,,https://formonly.example.org/privacy,',
    ',privacy@noname.example.org,,',
    'Unknown Mail Co,privacy@unknown.example.net,https://unknown.example.net,',
]) + '\r\n'
ANSWERS = {'gone.example.net': 'none', 'nomail.example.net': 'refuses', 'unknown.example.net': 'unknown'}


def lookup(domain):
    return ANSWERS.get(domain, 'mail')


def packed(text):
    return base64.b64encode(text.encode() if isinstance(text, str) else text).decode()


def workbook(rows, sheet_extra=b''):
    """A minimal .xlsx: the first row's cells as shared strings, the rest inline, as Excel and Appian exports mix them."""
    shared = [cell for cell in rows[0]]
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    strings = '<sst xmlns="' + ns + '">' + ''.join('<si><t>' + s + '</t></si>' for s in shared) + '</sst>'
    body = []
    for number, row in enumerate(rows, 1):
        cells = []
        for column, value in enumerate(row):
            ref = chr(65 + column) + str(number)
            if number == 1:
                cells.append('<c r="' + ref + '" t="s"><v>' + str(column) + '</v></c>')
            elif value:
                cells.append('<c r="' + ref + '" t="inlineStr"><is><t>' + value + '</t></is></c>')
        body.append('<row r="' + str(number) + '">' + ''.join(cells) + '</row>')
    sheet = sheet_extra + ('<worksheet xmlns="' + ns + '"><sheetData>' + ''.join(body) + '</sheetData></worksheet>').encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as book:
        book.writestr('xl/sharedStrings.xml', strings)
        book.writestr('xl/worksheets/sheet1.xml', sheet)
    return out.getvalue()


class Reading(unittest.TestCase):
    def test_the_template_reads_back(self):
        rows, columns = imports.read('template.csv', imports.TEMPLATE.encode())
        self.assertEqual(columns, {'name': 'name', 'email': 'email', 'website': 'website', 'rights_url': 'rights_url', 'evidence': 'evidence'})
        self.assertEqual(rows[0]['email'], 'privacy@example.com')

    def test_each_registry_download_is_read_by_its_own_headings(self):
        california = ['Broker ID', 'Data broker name:', 'Doing Business As (DBA), if applicable:', 'Data broker primary website:',
                      'Data broker primary contact email address:', 'How consumers can exercise their CCPA rights (website or other method):']
        oregon = ['License No.', 'Facility Name', 'Opt Out Email', 'Opt Out Website', 'Opt Out Other Methods']
        texas = ['Registration Number', 'Full Legal Name', 'Primary Physical Address', 'Data Broker Email Address', 'Website', 'Consumer Rights Link']
        found = {name: imports.columns_of(header) for name, header in (('ca', california), ('or', oregon), ('tx', texas))}
        self.assertEqual([found['ca'][k] for k in ('name', 'website', 'email', 'rights_url')], [1, 3, 4, 5])
        self.assertEqual([found['or'][k] for k in ('name', 'email', 'website', 'rights_url')], [1, 2, None, 3])
        self.assertEqual([found['tx'][k] for k in ('name', 'email', 'website', 'rights_url')], [1, 3, 4, 5])

    def test_a_texas_excel_export_with_a_title_row_reads_as_it_is(self):
        rows = [['Registry of Registered Data Brokers'], ['Registration Number', 'Full Legal Name', 'Primary Physical Address', 'Data Broker Email Address', 'Website'],
                ['812', 'Lone Star Lookups LLC', '1 Main St', 'privacy@lonestar.example.com', 'lonestar.example.com']]
        # The title row comes first, as shared strings; the headings and data inline.
        data = workbook([rows[0]] + rows[1:])
        found, columns = imports.read('texas.xlsx', data)
        self.assertEqual(columns['name'], 'Full Legal Name')
        self.assertEqual(found, [{'name': 'Lone Star Lookups LLC', 'email': 'privacy@lonestar.example.com', 'website': 'lonestar.example.com', 'rights_url': '', 'evidence': '', 'status': ''}])

    def test_files_it_cannot_use_say_why(self):
        for name, data, words in (('a.csv', b'just,some,words\r\n1,2,3\r\n', 'No column of company names'),
                                  ('a.csv', b'name,phone\r\nAcme,555\r\n', 'no column of email addresses'),
                                  ('a.xlsx', b'PK\x03\x04 not really a zip', 'not a spreadsheet'),
                                  ('a.xlsx', workbook([['name', 'email']], b'<!DOCTYPE x [<!ENTITY a "aaaa">]>'), 'does not read'),
                                  ('a.xlsx', workbook([['name', 'email']], '<?xml version="1.0" encoding="UTF-16"?>'.encode('utf-16')), 'does not read'),
                                  ('a.csv', ('name,email\r\n' + ''.join('C%d,privacy@c%d.example.com\r\n' % (n, n) for n in range(1001))).encode(), 'more than 1000')):
            with self.subTest(words), self.assertRaisesRegex(Exception, words):
                imports.read(name, data)

    def test_a_windows_spreadsheet_saved_as_csv_still_reads(self):
        rows, _ = imports.read('a.csv', 'name,email\r\nCaf\xe9 Data,privacy@cafe.example.com\r\n'.encode('cp1252'))
        self.assertEqual(rows[0]['name'], 'Caf\xe9 Data')

    def test_a_formula_in_a_name_is_not_kept(self):
        self.assertEqual(imports.clean_name('=HYPERLINK("x") Data'), 'HYPERLINK("x") Data')


class Answers(unittest.TestCase):
    def reply(self, flags, answers=b'', count=0, ident=7):
        question = imports.mx_query('example.org', ident)[12:]
        return struct.pack('>HHHHHH', ident, flags, 1, count, 0, 0) + question + answers

    def mx(self, exchange):
        data = struct.pack('>H', 10) + exchange
        return b'\xc0\x0c' + struct.pack('>HHIH', 15, 1, 300, len(data)) + data

    def test_mail_servers_a_null_mx_no_domain_and_no_answer(self):
        self.assertEqual(imports.mx_answer(self.reply(0x8180, self.mx(b'\x02mx\xc0\x0c'), 1), 7), 'mail')
        self.assertEqual(imports.mx_answer(self.reply(0x8180, self.mx(b'\x00'), 1), 7), 'refuses')
        self.assertEqual(imports.mx_answer(self.reply(0x8183), 7), 'none')
        self.assertEqual(imports.mx_answer(self.reply(0x8180), 7), '')
        with self.assertRaises(ValueError):
            imports.mx_answer(self.reply(0x8180, ident=8), 7)
        with self.assertRaises(ValueError):
            imports.mx_answer(self.reply(0x8182), 7)

    def test_without_a_resolver_the_domain_address_decides(self):
        with mock.patch.object(imports, 'nameservers', lambda: []), mock.patch('socket.getaddrinfo', return_value=[object()]):
            self.assertEqual(imports.mail_check('found.example.org'), 'mail')

    def test_a_lookup_that_hangs_is_unknown_not_a_wait(self):
        slow = lambda domain: time.sleep(2) or 'mail'
        started = time.monotonic()
        found = imports.check_domains(['a.example.org', 'b.example.org'], slow, budget=0.2)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(found, {'a.example.org': 'unknown', 'b.example.org': 'unknown'})


class Importing(WebCase):
    def imported(self, pid, text=LIST, name='brokers.csv'):
        with mock.patch.object(imports, 'mail_check', lookup):
            return self.act(pid, 'broker_import', {'name': name, 'data': packed(text)})

    def test_each_row_is_checked_and_what_passes_is_added_unchecked(self):
        self.sign_in()
        pid = self.ready_person()
        r = self.imported(pid)
        self.assertEqual(r['rows'], 11)
        self.assertEqual((r['added'], r['warned'], r['left_out_count']), (4, 3, 7))
        why = {x['name']: x['why'] for x in r['left_out']}
        self.assertIn('free mailbox', why['Free Mail Co'])
        self.assertEqual(why['Gone Domain Co'], 'gone.example.net does not exist')
        self.assertEqual(why['No Mail Co'], 'nomail.example.net says it takes no mail')
        self.assertEqual(why['Acme People Search LLC'], 'already on your list as Acme People Search')
        self.assertEqual(why['Copy Of Good'], 'it is in this file twice (row 1)')
        self.assertEqual(why['Expired Co'], 'its registration is expired')
        self.assertEqual(why['(no name)'], 'it has no company name')
        self.assertEqual(r['columns'], {'name': 'Company Name', 'email': 'Privacy Email', 'website': 'Website', 'status': 'Status'})
        rows = {row['name']: row for row in self.act(pid, 'brokers', {'show': 'unchecked'})['rows']}
        self.assertEqual(set(rows), {'Good Data Co', 'Other Site Co', 'Form Only Co', 'Unknown Mail Co'})
        self.assertEqual(rows['Good Data Co']['warnings'], [])
        self.assertEqual(rows['Other Site Co']['warnings'], ['the address is at othersite.example.org, the website at example.net'])
        self.assertEqual(rows['Unknown Mail Co']['warnings'], ['could not check that unknown.example.net takes mail'])
        self.assertEqual(rows['Form Only Co']['warnings'], ['no email address: requests go through its page'])
        self.assertTrue(all(row['unseen'] and row['removable'] and row['imported'] == 'brokers.csv' for row in rows.values()))
        listing = self.act(pid, 'brokers')
        self.assertEqual(listing['unchecked'], 4)
        self.assertEqual([s['name'] for s in listing['import_sources']], ['California', 'Texas', 'Vermont', 'Oregon'])
        state = self.state_of(pid)
        self.assertTrue(all(key.startswith('me-') for key in state['brokers']))

    def test_imported_letters_wait_for_approval(self):
        self.sign_in()
        pid = self.ready_person()
        stamp = self.imported(pid)['id']
        self.act(pid, 'mail_settings', {'smtp_host': 'smtp.mail.example.com'})
        self.act(pid, 'letters_write', {'limit': 20})
        box = {item['broker']: item for item in self.act(pid, 'outbox')['items']}
        self.assertEqual(set(box), {'Acme People Search', 'Good Data Co', 'Other Site Co', 'Unknown Mail Co'})
        self.assertFalse(box['Acme People Search']['held'])
        self.assertTrue(box['Good Data Co']['held'])
        self.assertEqual(box['Good Data Co']['held_why'], 'imported from brokers.csv')
        self.assertEqual(self.act(pid, 'outbox')['held_note'], actions.IMPORT_HELD)
        with mock.patch.object(smtplib, 'SMTP', FakeSMTP), mock.patch.object(time, 'sleep', lambda seconds: None):
            first = self.act(pid, 'send', {'password': PASSWORD})
            self.assertEqual(len(first['sent']), 1)
            self.assertEqual(first['held'], ['Good Data Co', 'Other Site Co', 'Unknown Mail Co'])
            good = next(row['key'] for row in self.act(pid, 'brokers', {'text': 'good data'})['rows'])
            self.assertEqual(self.act(pid, 'broker_review', {'keys': [good]})['approved'], ['Good Data Co'])
            second = self.act(pid, 'send', {'password': PASSWORD})
        self.assertEqual(len(second['sent']), 1)
        self.assertEqual(second['held'], ['Other Site Co', 'Unknown Mail Co'])
        self.assertEqual(self.state_of(pid)['brokers'][good].get('unseen'), None)
        undone = self.act(pid, 'broker_remove', {'import': stamp})
        self.assertEqual(sorted(undone['removed']), ['Form Only Co', 'Other Site Co', 'Unknown Mail Co'])
        self.assertEqual(undone['kept'], ['Good Data Co'])
        state = self.state_of(pid)
        self.assertEqual(sorted(b['name'] for b in state['brokers'].values()), ['Acme People Search', 'Good Data Co'])
        self.assertEqual(sorted(state['brokers'][r['broker']]['name'] for r in state['requests'].values()), ['Acme People Search', 'Good Data Co'])

    def test_only_added_or_imported_companies_can_be_removed(self):
        self.sign_in()
        pid = self.ready_person()
        state = self.state_of(pid)
        state['brokers']['ca-1001'] = {'name': 'Registry Co', 'email': 'privacy@registry.example.com', 'website': '', 'rights_url': '', 'source': 'california registry'}
        self.put_state(pid, state)
        self.assertEqual(self.act(pid, 'broker_remove', {'keys': ['ca-1001']})['removed'], [])
        self.assertIn('ca-1001', self.state_of(pid)['brokers'])

    def test_a_big_file_is_taken_up_to_its_limit(self):
        self.sign_in()
        pid = self.ready_person()
        rows = ''.join('Company %d,privacy@c%d.example.org,https://c%d.example.org/%s\r\n' % (n, n, n, 'x' * 900) for n in range(1100))
        self.assertGreater(len(packed('name,email,website\r\n' + rows)), 1024 * 1024)
        self.assertIn('more than 1000', self.act(pid, 'broker_import', {'name': 'big.csv', 'data': packed('name,email,website\r\n' + rows)}, expect=400)['error'])
        self.assertIn('Choose a file', self.act(pid, 'broker_import', {'name': 'none.csv'}, expect=400)['error'])


if __name__ == '__main__':
    unittest.main()
