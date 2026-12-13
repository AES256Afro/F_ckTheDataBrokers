"""Brokers from a file the person brings: a registry download, or a list of their own. Every row is checked before it is
added, and none is trusted: an imported broker is marked unchecked (the tool's `unseen`), so its letters are written but
never sent from here until the person has looked at the company and approved it on the Brokers page."""

import base64
import binascii
import concurrent.futures
import csv
import io
import re
import secrets
import socket
import struct
import zipfile
import xml.etree.ElementTree as ElementTree

from fuck_data_brokers import addresses, clock, errors, outbound, records, registry

from . import mailboxes


MOST_ROWS = 1000
MOST_BYTES = 4 * 1024 * 1024
UNPACKED = 40 * 1024 * 1024  # what one sheet of an .xlsx may grow to once unzipped

# Where a person gets a list, shown beside the import. Each line was checked on the official page; a page that puts a
# robot check in front of its results is linked, never fetched.
WHERE = [
    {'name': 'California', 'links': [['registry page', 'https://cppa.ca.gov/data_broker_registry/'], ['download the CSV', 'https://cppa.ca.gov/data_broker_registry/registry.csv']],
     'how': 'The "Download Registration Information" button gives the CSV, with no search or sign-in. The tool already reads this one when you press '
            '"Refresh from the registries", so import it only to check a newer file by hand.'},
    {'name': 'Texas', 'links': [['registry page', 'https://texas-sos.appianportalsgov.com/data-broker-registry']],
     'how': 'Press "Export to Excel" above the table. The .xlsx file it saves imports as it is. The tool ships a copy of this list; the export adds companies that registered since.'},
    {'name': 'Vermont', 'links': [['search page', 'https://bizfilings.vermont.gov/databrokersearch/Search'], ['online services sign-in', 'https://bizfilings.vermont.gov/login']],
     'how': 'The tool does not read Vermont\'s registry. Its search page asks for a robot check and shows results on screen only. The Secretary of State '
            'describes a weekly bulk download in its online services: sign in (a free account), choose "Bulk Database Download", pick "Data Broker", '
            'then Download. Import that file here.'},
    {'name': 'Oregon', 'links': [['registry page', 'https://dfr.oregon.gov/business/licensing/data-broker-registry'], ['license lookup', 'https://ordcbs.mylicense.com/Verification/Search.aspx?facility=Y']],
     'how': 'Oregon offers no download. In the license lookup, choose Profession "DFR-Data Broker", tick the robot check, then Search; results show on screen. '
            'Add a company missing from your list with "Add a broker" below.'},
]
TEMPLATE = ('name,email,website,rights_url,evidence\r\n'
            'Example Data Co,privacy@example.com,https://example.com,https://example.com/privacy-request,https://example.com/privacy-policy\r\n')

# Addresses anyone can open in a minute. A broker's privacy mailbox is on its own domain; one of these in a list is a
# typo at best and someone collecting requests at worst.
FREE_MAIL = set(outbound.FREE_MAIL) | mailboxes.PROTON | registry.SHARED_DOMAINS | {
    'aol.com', 'ymail.com', 'rocketmail.com', 'msn.com', 'live.co.uk', 'hotmail.co.uk', 'yahoo.co.uk', 'gmx.com', 'gmx.net', 'gmx.de', 'web.de',
    'mail.com', 'email.com', 'yandex.com', 'yandex.ru', 'mail.ru', 'zoho.com', 'zohomail.com', 'tutanota.com', 'tuta.io', 'tuta.com', 'fastmail.com',
    'hey.com', 'qq.com', '163.com', '126.com', 'comcast.net', 'att.net', 'verizon.net', 'sbcglobal.net', 'cox.net', 'mailinator.com', 'guerrillamail.com'}
INACTIVE = re.compile(r'expired|inactive|withdrawn|revoked|cancel+ed|terminated|dissolved|suspended')


# Reading the file ---------------------------------------------------------------------------------------------------

def heading(text):
    text = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', str(text).lower())
    return ' '.join(re.sub(r'[_\-:*]', ' ', text).split())


# Each field, and the tests that find its column, best first. Registries name them differently: California's
# "Data broker primary contact email address:", Oregon's "Opt Out Email", Texas's "Data Broker Email Address".
COLUMNS = {
    'name': [lambda h: h in ('name', 'company', 'company name', 'broker', 'broker name', 'data broker', 'data broker name', 'full legal name',
                              'legal name', 'business name', 'facility name', 'organization', 'organization name', 'entity name', 'registrant name'),
             lambda h: h.startswith('data broker name') or h.startswith('legal name'),
             lambda h: 'name' in h and not re.search(r'dba|doing business|contact|person|owner|agent|officer|file|user|first|last', h)],
    'email': [lambda h: 'email' in h and re.search(r'opt out|privacy|request|consumer', h),
              lambda h: 'email' in h and re.search(r'primary|broker|contact', h),
              lambda h: h in ('email', 'e mail', 'email address', 'e mail address', 'mail')],
    'website': [lambda h: h in ('website', 'web site', 'url', 'site', 'homepage', 'home page', 'domain', 'web address', 'website url'),
                lambda h: 'website' in h and not re.search(r'opt out|rights|exercise|privacy|request', h)],
    'rights_url': [lambda h: h in ('rights url', 'rights page', 'privacy page', 'request page', 'privacy url', 'opt out url', 'opt out link', 'opt out page'),
                   lambda h: 'exercise' in h or 'rights link' in h or 'consumer rights' in h,
                   lambda h: 'opt out' in h and re.search(r'website|url|link|page', h)],
    'evidence': [lambda h: h in ('evidence', 'source', 'source url', 'proof')],
    'status': [lambda h: h in ('status', 'record status', 'registration status', 'license status')],
}


def columns_of(header):
    """Which column holds each field, by its heading; None for a field the file does not have."""
    names, found = [heading(h) for h in header], {}
    for field, tests in COLUMNS.items():
        found[field] = next((index for test in tests for index, title in enumerate(names) if title and test(title) and index not in found.values()), None)
    return found


def decode(data):
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:  # a spreadsheet saved as CSV on Windows
        return data.decode('cp1252', 'replace')


SHEET = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def column_number(ref):
    letters, number = re.match(r'[A-Z]*', ref.upper()).group(0), 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number - 1


def xml_of(book, name):
    info = book.getinfo(name)
    if info.file_size > UNPACKED:
        raise errors.Oops('That spreadsheet is too big once unpacked.')
    text = book.read(name)
    # ElementTree expands entities defined in the file itself; a sheet never needs them, and refusing them stops a few
    # hundred bytes from growing into gigabytes. Excel writes UTF-8, and a sheet in UTF-16 could hide the words looked for.
    if b'<!DOCTYPE' in text or b'<!ENTITY' in text or b'\0' in text[:400] or text[:2] in (b'\xff\xfe', b'\xfe\xff'):
        raise errors.Oops('That spreadsheet has parts this import does not read.')
    return ElementTree.fromstring(text)


def sheet_rows(data):
    """The first sheet of an .xlsx file as rows of text, read with the standard library."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            names = book.namelist()
            shared = [''.join(t.text or '' for t in item.iter(SHEET + 't')) for item in xml_of(book, 'xl/sharedStrings.xml').iter(SHEET + 'si')] if 'xl/sharedStrings.xml' in names else []
            sheets = sorted((n for n in names if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)), key=lambda n: int(re.search(r'\d+', n.rsplit('/', 1)[1]).group(0)))
            if not sheets:
                raise errors.Oops('That spreadsheet has no sheet in it.')
            rows = []
            for row in xml_of(book, sheets[0]).iter(SHEET + 'row'):
                cells = {}
                for at, cell in enumerate(row.iter(SHEET + 'c')):
                    kind, value = cell.get('t'), cell.find(SHEET + 'v')
                    if kind == 'inlineStr':
                        text = ''.join(t.text or '' for t in cell.iter(SHEET + 't'))
                    elif kind == 's' and value is not None and (value.text or '').isdigit() and int(value.text) < len(shared):
                        text = shared[int(value.text)]
                    else:
                        text = value.text or '' if value is not None else ''
                    cells[column_number(cell.get('r')) if cell.get('r') else at] = text
                    if len(cells) > 500:
                        break
                rows.append([cells.get(index, '') for index in range(max(cells) + 1)] if cells else [])
                if len(rows) > MOST_ROWS + 20:
                    break
            return rows
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, ValueError):
        raise errors.Oops('That file is not a spreadsheet this import can read. Save it as CSV and try again.') from None


def read(name, data):
    """Rows from a CSV or .xlsx file: each a dict of the fields found, and which heading each came from."""
    if len(data) > MOST_BYTES:
        raise errors.Oops('That file is too big. Import up to ' + str(MOST_ROWS) + ' companies at a time.')
    try:
        rows = sheet_rows(data) if data[:2] == b'PK' else list(csv.reader(io.StringIO(decode(data).replace('\0', ''))))
    except csv.Error as problem:
        raise errors.Oops('That CSV file could not be read: ' + str(problem)[:120]) from None
    # Some exports put a title or a date above the headings: the first of the top ten rows that names a company column is the heading.
    start = next((i for i, row in enumerate(rows[:10]) if columns_of(row)['name'] is not None), None)
    if start is None:
        raise errors.Oops('No column of company names was found. The first row should hold headings such as name, email and website: download the template to see one.')
    header, columns = rows[start], columns_of(rows[start])
    if columns['email'] is None and columns['website'] is None and columns['rights_url'] is None:
        raise errors.Oops('The file has company names but no column of email addresses, websites or privacy pages.')
    body = [row for row in rows[start + 1:] if any(cell.strip() for cell in row)]
    if len(body) > MOST_ROWS:
        raise errors.Oops('That file has more than ' + str(MOST_ROWS) + ' companies. Split it and import up to ' + str(MOST_ROWS) + ' at a time.')
    out = [{field: (row[index].strip() if index is not None and index < len(row) else '') for field, index in columns.items()} for row in body]
    return out, {field: header[index].strip()[:80] for field, index in columns.items() if index is not None}


def unpack(args):
    data = args.get('data')
    if not isinstance(data, str) or not data:
        raise errors.Oops('Choose a file first.')
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise errors.Oops('The file did not arrive whole. Try again.') from None


# Does the domain take mail? -----------------------------------------------------------------------------------------

def nameservers():
    try:
        with open('/etc/resolv.conf', encoding='utf-8', errors='replace') as file:
            lines = file.read().splitlines()
    except OSError:
        return []
    return [line.split()[1] for line in lines if line.split()[:1] == ['nameserver'] and len(line.split()) > 1][:2]


def skip_name(reply, at):
    while True:
        size = reply[at]
        if size == 0:
            return at + 1
        if size & 0xC0 == 0xC0:
            return at + 2
        at += size + 1


def mx_query(domain, ident):
    labels = domain.encode('idna').split(b'.')
    return struct.pack('>HHHHHH', ident, 0x0100, 1, 0, 0, 0) + b''.join(bytes([len(label)]) + label for label in labels) + b'\0' + struct.pack('>HH', 15, 1)


def mx_answer(reply, ident):
    """'mail' when the domain names a mail server, 'refuses' for a null MX (RFC 7505: the domain takes no mail), 'none'
    when the domain does not exist, '' when it exists and names no mail server."""
    wanted, flags, questions, answers = struct.unpack('>HHHH', reply[:8])
    if wanted != ident:
        raise ValueError('not our answer')
    if flags & 0x0200:  # cut short: an answer too long for one packet still has mail servers in it
        return 'mail'
    if flags & 0xF == 3:
        return 'none'
    if flags & 0xF:
        raise ValueError('the resolver failed')
    at = 12
    for _ in range(questions):
        at = skip_name(reply, at) + 4
    servers = []
    for _ in range(answers):
        at = skip_name(reply, at)
        kind, _, _, size = struct.unpack('>HHIH', reply[at:at + 10])
        if kind == 15:
            servers.append(reply[at + 12] == 0)  # True: the exchange is the root, ".", a null MX
        at += 10 + size
    if servers:
        return 'refuses' if all(servers) else 'mail'
    return ''


def ask(domain, server, timeout):
    ident = secrets.randbits(16)
    with socket.socket(socket.AF_INET6 if ':' in server else socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(mx_query(domain, ident), (server, 53))
        for _ in range(5):
            reply, _ = sock.recvfrom(4096)
            try:
                return mx_answer(reply, ident)
            except ValueError as problem:
                if str(problem) != 'not our answer':
                    raise
    raise ValueError('no answer')


def mail_check(domain, timeout=3):
    """Whether mail to the domain can be delivered: 'mail', 'refuses', 'none', or 'unknown' when it could not be found out.
    The standard library has no MX lookup, so the question goes to the resolver the system names, as a plain DNS query."""
    for server in nameservers():
        try:
            found = ask(domain, server, timeout)
        except (OSError, ValueError, IndexError, struct.error, UnicodeError):
            continue
        if found:
            return found
        break
    # No mail server named, or no resolver to ask (Windows): a domain with an address takes mail there (RFC 5321, 5.1).
    try:
        socket.getaddrinfo(domain, 25, type=socket.SOCK_STREAM)
        return 'mail'
    except UnicodeError:
        return 'none'
    except socket.gaierror as problem:
        gone = {getattr(socket, name) for name in ('EAI_NONAME', 'EAI_NODATA') if hasattr(socket, name)}
        return 'none' if problem.errno in gone else 'unknown'


def check_domains(domains, lookup=None, budget=90):
    """Each domain's mail_check, a dozen at a time. A domain still unanswered when the budget runs out is 'unknown', so a
    broken resolver costs the import a minute and a half, not one timeout per company."""
    lookup, domains = lookup or mail_check, sorted(set(d for d in domains if d))
    if not domains:
        return {}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(12, len(domains)))
    try:
        waiting = {pool.submit(lookup, domain): domain for domain in domains}
        done, _ = concurrent.futures.wait(waiting, timeout=budget)
        found = {waiting[future]: future.result() if not future.exception() else 'unknown' for future in done}
        for future in waiting:
            future.cancel()
    finally:
        pool.shutdown(wait=False)
    return {domain: found.get(domain, 'unknown') for domain in domains}


# Checking and adding --------------------------------------------------------------------------------------------------

def clean_name(value):
    # A name starting with = + - or @ is a formula when the requests list is opened in a spreadsheet.
    return ' '.join(addresses.printable(value).split()).lstrip('=+-@ ')[:200]


def checked(state, rows, looked):
    """Each row with what happens to it: {'row', 'name', 'email', 'website', 'rights_url', 'warnings'} to add, or
    {'row', 'name', 'why'} left out."""
    dead = {a.lower() for a in registry.corrections().get('dead', {})}
    names, mails, sites = {}, {}, {}
    for key, broker in state['brokers'].items():
        names.setdefault(registry.name_key(broker['name']), []).append(key)
        if broker.get('email'):
            mails.setdefault(broker['email'].lower(), key)
        for domain in registry.domains(broker):
            sites.setdefault(domain, key)
    seen_names, seen_mails, out = {}, {}, []
    for number, row in enumerate(rows, 1):
        name, email = clean_name(row.get('name')), addresses.clean_email(row.get('email'))
        website, page = addresses.web_address(row.get('website'))[:300], addresses.web_address(row.get('rights_url'))[:300]
        domain, entry = addresses.email_domain(email), {'name': name[:200], 'email': email, 'website': website, 'rights_url': page}
        why, warnings = '', []
        if not registry.name_key(name):
            why = 'it has no company name'
        elif INACTIVE.search(str(row.get('status', '')).lower()):
            why = 'its registration is ' + ' '.join(str(row['status']).split()).lower()[:40]
        elif not email and not website and not page:
            why = 'it has no email address, website or privacy page'
        elif domain in FREE_MAIL:
            why = email + ' is a free mailbox anyone can open, not the company\'s own address'
        elif email in dead:
            why = email + ' is known not to receive mail'
        elif email and looked.get(domain) == 'none':
            why = domain + ' does not exist'
        elif email and looked.get(domain) == 'refuses':
            why = domain + ' says it takes no mail'
        else:
            same = next((key for key in names.get(registry.name_key(name), []) if registry.one_company(state['brokers'][key], entry)), None)
            if same or (email and email in mails):
                why = 'already on your list as ' + state['brokers'][same or mails[email]]['name']
            elif registry.name_key(name) in seen_names or (email and email in seen_mails):
                why = 'it is in this file twice (row ' + str(seen_names.get(registry.name_key(name)) or seen_mails.get(email)) + ')'
        if why:
            out.append({'row': number, 'name': name or '(no name)', 'why': why})
            continue
        seen_names.setdefault(registry.name_key(name), number)
        if email:
            seen_mails.setdefault(email, number)
        theirs = registry.domains({'website': website, 'rights_url': page})
        if email and not theirs:
            warnings.append('no website to compare the address with')
        elif email and not registry.domains({'email': email}) & theirs:
            warnings.append('the address is at ' + domain + ', the website at ' + ', '.join(sorted(theirs)))
        if email and looked.get(domain) == 'unknown':
            warnings.append('could not check that ' + domain + ' takes mail')
        other = next((sites[d] for d in sorted(registry.domains(entry)) if d in sites), None)
        if other:
            warnings.append('shares a domain with ' + state['brokers'][other]['name'] + ', already on your list')
        if not email:
            warnings.append('no email address: requests go through its page')
        out.append(dict(entry, row=number, warnings=warnings))
    return out


def take(state, rows, looked, label):
    """Adds every row that passed, unchecked. Returns what was added and what was left out, and why."""
    stamp = 'imp-' + secrets.token_hex(4)
    added, left_out, warned = [], [], 0
    for item in checked(state, rows, looked):
        if 'why' in item:
            left_out.append(item)
            continue
        key = 'me-' + secrets.token_hex(4)
        state['brokers'][key] = {'name': item['name'], 'email': item['email'], 'website': item['website'], 'rights_url': item['rights_url'],
                                 'source': 'imported from ' + label, 'unseen': True, 'imported': {'id': stamp, 'from': label, 'day': clock.day(clock.now())},
                                 **({'warnings': item['warnings']} if item['warnings'] else {})}
        warned += bool(item['warnings'])
        added.append(item['name'])
    return {'id': stamp if added else '', 'added': len(added), 'warned': warned, 'left_out': left_out[:300], 'left_out_count': len(left_out)}


def label_of(name):
    return ' '.join(addresses.printable(name).split())[:80] or 'a file'


# Looking each one over ----------------------------------------------------------------------------------------------

def written_to(state, key):
    return any(r['broker'] == key and (r.get('sent_at') or r['state'] != 'draft') for r in state['requests'].values())


def approve(state, keys):
    """The person looked at these companies: their letters may be sent from here like any other."""
    done = []
    for key in keys:
        broker = state['brokers'].get(key)
        if broker and broker.get('unseen'):
            del broker['unseen']
            broker['checked'] = clock.day(clock.now())
            done.append(broker['name'])
    return {'approved': done}


def remove(state, keys=None, stamp=''):
    """Takes companies the person added or imported off the list, with their letters that have not gone out. One that was
    already written to stays, so its replies still match it; skip it instead."""
    if stamp:
        keys = [key for key, b in state['brokers'].items() if (b.get('imported') or {}).get('id') == stamp]
    removed, kept = [], []
    for key in [k for k in dict.fromkeys(keys or []) if k in state['brokers'] and k.startswith('me-')]:
        name = state['brokers'][key]['name']
        if written_to(state, key):
            kept.append(name)
            continue
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] == key]:
            records.clear_mail(state, lambda item, ref=ref: item['ref'] == ref, sent=False)
            del state['requests'][ref]
        state['skip'] = [k for k in state.get('skip', []) if k != key]
        del state['brokers'][key]
        removed.append(name)
    return {'removed': removed, 'kept': kept}
