"""What each button does. Every action calls the tool's own functions the way its command line and MCP server do,
inside one person's folder, with the state read, changed and saved under the tool's own lock."""

import csv
import email
import email.policy
import html
import io
import re
import smtplib
import time

from fuck_data_brokers import addresses, clock, commands, errors, formcheck, laws, outbound, pages, person, records, replies, roster, storage, tracker

from . import imports, mailboxes, people


def number(value, default, low, high):
    try:
        value = int(value if value not in (None, '') else default)
    except (TypeError, ValueError):
        raise errors.Oops('Give a whole number.') from None
    return min(max(value, low), high)


def text(args, key, most=200):
    value = args.get(key)
    return '' if value is None else str(value)[:most]


def yes(args, key):
    return args.get(key) in (True, 'yes', 'true', '1', 1, 'on')


# App passwords a person chose to keep until the server restarts, so the weekly routine can read the mailbox and send.
# Held in this process's memory only: never written to a file, a log or the environment.
REMEMBERED = {}


def main_password(args, pid=None):
    """The main mailbox's app password typed for this run, else the one kept in memory for this person, else none."""
    password = args.get('password')
    if isinstance(password, str) and password.strip():
        if pid and yes(args, 'remember'):
            REMEMBERED[pid] = password.strip()
        return password.strip()
    return REMEMBERED.get(pid)


def need_password(args, pid=None):
    password = main_password(args, pid)
    if not password:
        raise errors.Oops('Enter the app password for your mailbox. It is used for this one run and never saved.')
    return password


def kept_any(pid):
    return pid in REMEMBERED or mailboxes.kept_any(pid)


def broker_of(state, request):
    return state['brokers'].get(request['broker']) or {'name': request['broker']}


def day(stamp):
    return clock.day(stamp) if stamp else ''


# Where things stand ---------------------------------------------------------------------------------------------

def overview(state, args, pid):
    data, profile, mail = people.meta(pid), state.get('profile'), people.mail_settings(pid)
    out = {'profile': profile, 'label': data.get('label', ''), 'places': [{'key': key, 'label': value[0]} for key, value in laws.PLACES.items()],
           'brokers_known': sum(1 for key in state['brokers'] if not key.startswith('app-')), 'auto': bool(data.get('auto')),
           'last_auto': data.get('last_auto', 0), 'last_auto_result': data.get('last_auto_result'), 'mail': dict(mail, fingerprint=mailboxes.fingerprint(mail['tls_cert'])),
           'kinds': [kind for kind in replies.MEANING if kind != 'unclear'], 'remembered': pid in REMEMBERED, 'remembered_any': kept_any(pid),
           'auto_read': bool(data.get('auto_read')), 'auto_send': bool(data.get('auto_send')), 'mailboxes': mailboxes.described(pid),
           'mailboxes_most': mailboxes.MOST, 'providers': mailboxes.PROVIDERS, 'provider_guess': mail['provider'] or mailboxes.guess((profile or {}).get('email')),
           'mail_hours': mailboxes.sync_hours(), 'last_mail_sync': data.get('last_mail_sync', 0), 'last_mail_result': data.get('last_mail_result', '')}
    if not profile:
        return out
    counts = {}
    for request in state['requests'].values():
        counts[request['state']] = counts.get(request['state'], 0) + 1
    host = outbound.smtp_host(profile)
    out.update(status=tracker.status(state), counts=counts, words=tracker.STATE_WORDS, waiting_to_send=len(records.unsent(state)),
               forms_waiting=sum(1 for r in state['requests'].values() if records.form_waiting(r)), business=roster.business(state),
               smtp_host=host, outlook=host == outbound.FREE_MAIL['outlook.com'], emails=person.lookup_emails(profile),
               drop_tip=person.DROP_TIP if profile.get('place') == 'california' else '', **progress(state))
    return out


OPEN = ('sent', 'acknowledged', 'answered')
FINISHED = ('done', 'no_record')
SOON = 14 * 86400


def on_list(state):
    """Brokers a letter could go to: not a platform, not a duplicate, not skipped, covering where the person lives,
    and not a seller of work contacts unless the person chose to write to those."""
    place, skipped, business = (state.get('profile') or {}).get('place'), set(state.get('skip', [])), state.get('business')
    return [key for key, b in state['brokers'].items() if not key.startswith('app-') and not b.get('same_as') and key not in skipped
            and (not place or place in b.get('only', laws.PLACES)) and (business or not b.get('business'))]


def progress(state):
    now, keys = clock.now(), on_list(state)
    asked = {r['broker'] for r in state['requests'].values() if r.get('sent_at')}
    latest = {}
    for r in state['requests'].values():  # a broker written to twice counts once, by its latest request
        if r.get('sent_at') and r['sent_at'] >= latest.get(r['broker'], {}).get('sent_at', 0):
            latest[r['broker']] = r
    ends = [r['state'] for r in latest.values()]
    bar = {'on_list': len(set(keys) | asked), 'asked': len(asked), 'done': sum(ends.count(k) for k in FINISHED),
           'refused': ends.count('refused') + ends.count('bounced'), 'waiting': sum(ends.count(k) for k in OPEN)}
    bar['not_asked'] = max(0, bar['on_list'] - bar['asked'])

    def row(r):
        return {'ref': r['ref'], 'broker': broker_of(state, r)['name'], 'due': day(r['due_at']), 'days': (r['due_at'] - now) // 86400, 'words': tracker.STATE_WORDS.get(r['state'], r['state'])}
    running = sorted((r for r in state['requests'].values() if r['state'] in OPEN and r.get('due_at')), key=lambda r: r['due_at'])
    feed = []
    for r in state['requests'].values():
        for n, line in enumerate(r.get('log', [])):
            stamp, _, what = str(line).partition('  ')
            feed.append((stamp, r.get('sent_at') or 0, n, {'day': stamp, 'ref': r['ref'], 'broker': broker_of(state, r)['name'], 'text': what.strip() or stamp}))
    feed.sort(key=lambda item: item[:3], reverse=True)
    return {'progress': bar, 'due_soon': [row(r) for r in running if now <= r['due_at'] < now + SOON][:10],
            'overdue_list': [row(r) for r in running if r['due_at'] < now][:10], 'activity': [item[3] for item in feed[:15]]}


def setup(state, args, pid):
    old = state.get('profile') or {}
    alias = text(args, 'alias_domain') if 'alias_domain' in args else old.get('alias_domain', '')
    profile = person.set_profile(state, text(args, 'name'), text(args, 'email'), text(args, 'city'), text(args, 'region'), text(args, 'country'),
                                 text(args, 'place', 40), text(args, 'email2', 1000), yes(args, 'reply_only'), alias)
    return {'profile': profile, 'rewritten': tracker.redraft(state), 'drop_tip': person.DROP_TIP if profile['place'] == 'california' else '',
            'emails': person.lookup_emails(profile)}


def mail_settings(state, args, pid):
    return {'mail': mailboxes.save_main(pid, args)}


def mailbox_save(state, args, pid):
    return {'mailbox': mailboxes.save_box(pid, args, (state.get('profile') or {}).get('email'))}


def mailbox_remove(state, args, pid):
    mailboxes.remove_box(pid, text(args, 'id', 40))
    return {'removed': True}


def mail_cert(state, args, pid):
    return mailboxes.fetch(args, state.get('profile'))


def mail_test(state, args, pid):
    """Sign in to a mailbox's servers with its app password, the way sending and reading would, and stop there."""
    profile, which = person.need_profile(state), text(args, 'mailbox', 40) or 'main'
    if which == 'main':
        return {'checks': mailboxes.test_main(pid, profile, need_password(args, pid))}
    box = mailboxes.find(pid, which)
    password = mailboxes.password_for(pid, box, args.get('password'), yes(args, 'remember'))
    if not password:
        raise errors.Oops('Enter the app password for ' + box['address'] + '. It is used for this one test and never saved.')
    return {'checks': mailboxes.test_box(box, password)}


def schedule(state, args, pid):
    person.need_profile(state)
    return {'auto': bool(people.update_meta(pid, auto=yes(args, 'on'))['auto'])}


def hands_off(state, args, pid):
    """What the weekly routine may do with a kept app password: read the mailbox, and send."""
    person.need_profile(state)
    data = people.update_meta(pid, auto_read=yes(args, 'read'), auto_send=yes(args, 'send'))
    return {'auto_read': data['auto_read'], 'auto_send': data['auto_send'], 'remembered': kept_any(pid)}


def forget(state, args, pid):
    REMEMBERED.pop(pid, None)
    mailboxes.forget(pid)
    return {'remembered': False}


def scheduled(state, args, pid):
    """The weekly run: read the mailbox first if allowed (a reply that came in stops a reminder), then the routine, then
    send if allowed. A part that fails is noted and the rest still runs."""
    data, password, early = people.meta(pid), REMEMBERED.get(pid), []
    read = sent = None
    if data.get('auto_read') and kept_any(pid):
        try:
            got = mailboxes.read_all(state, pid, person.need_profile(state), password)
        except errors.Oops as problem:
            early.append('The mailbox was not read: ' + str(problem)[:300])
        else:
            read = len(got['replies'])
            early += [m['address'] + ' was not read: ' + m['problem'] for m in got['mailboxes'] if m['problem']]
            people.update_meta(pid, last_mail_sync=int(time.time()), last_mail_result=mailboxes.summary(got))
    done = tracker.routine(state, number(args.get('limit'), 20, 1, 200))
    done.pop('send_page', None)
    done.pop('forms_page', None)
    done['notes'] = early + done.get('notes', [])
    if password and data.get('auto_send') and outbound.smtp_host(state['profile']):
        try:
            with mailboxes.sending(pid):
                sent = len(tracker.send_all(state, max(20, number(args.get('limit'), 20, 1, 200)),
                                            mailboxes.tidy(password, people.mail_settings(pid)['provider'] or mailboxes.guess(state['profile']['email']))))
        except smtplib.SMTPException as problem:
            done['notes'].append('Nothing was sent: ' + outbound.explain(problem))
        except (OSError, errors.Oops) as problem:
            done['notes'].append('Nothing was sent: ' + (str(problem) or type(problem).__name__)[:200])
        done['waiting_to_send'] = len(records.unsent(state))
    done.update(replies_read=read, sent_count=sent, overview=dict(progress(state), status=tracker.status(state)))
    people.update_meta(pid, last_auto=int(time.time()), last_auto_result=summary(done))
    return done


def mail_sync(state, args, pid):
    """The daily read, for whoever allowed reading, of every mailbox whose app password is kept in memory."""
    profile = person.need_profile(state)
    try:
        got = mailboxes.read_all(state, pid, profile, REMEMBERED.get(pid))
        result = mailboxes.summary(got)
    except errors.Oops as problem:
        got, result = {'replies': []}, 'Not read: ' + str(problem)[:300]
    people.update_meta(pid, last_mail_sync=int(time.time()), last_mail_result=result)
    return {'replies': len(got['replies']), 'result': result}


def routine(state, args, pid):
    done = tracker.routine(state, number(args.get('limit'), 20, 1, 200))
    done.pop('send_page', None)
    done.pop('forms_page', None)
    people.update_meta(pid, last_auto=int(time.time()), last_auto_result=summary(done))
    return done


def summary(done):
    parts = [str(done.get(key, 0)) + ' ' + words for key, words in (('new_brokers', 'new brokers'), ('letters_written', 'letters written'),
                                                                   ('reminders_written', 'reminders written'), ('complaints_ready', 'complaints ready'),
                                                                   ('replies_read', 'replies read'), ('sent_count', 'emails sent')) if done.get(key) is not None]
    return ', '.join(parts) + '.' + ''.join(' ' + note for note in done.get('notes', []))


# Brokers ----------------------------------------------------------------------------------------------------------

def brokers_refresh(state, args, pid):
    return roster.load_brokers(state)


def broker_row(state, key, broker, found):
    profile = state.get('profile') or {}
    return {'key': key, 'name': broker['name'], 'email': broker.get('email', ''), 'form': addresses.form_url(broker) or '', 'website': broker.get('website', ''),
            'source': broker.get('source', ''), 'status': found['status'], 'requests': found['requests'], 'skipped': key in set(state.get('skip', [])),
            'business': bool(broker.get('business')), 'elsewhere': bool(profile.get('place')) and profile['place'] not in broker.get('only', laws.PLACES),
            'unseen': bool(broker.get('unseen')), 'imported': (broker.get('imported') or {}).get('from', ''), 'warnings': broker.get('warnings', []),
            'removable': key.startswith('me-') and not imports.written_to(state, key)}


def brokers(state, args, pid):
    want, region, show = text(args, 'text').strip().lower(), text(args, 'region'), text(args, 'show') or 'all'
    page, size = number(args.get('page'), 1, 1, 10000), 100
    # find_brokers walks the list in this same order and with this same test, so each row it returns lines up with its key
    keys = [key for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if want in b['name'].lower()]
    found = roster.find_brokers(state, want, limit=len(state['brokers']) + 1)['brokers']
    known = set().union(*commands.BROKER_REGIONS.values())
    rows = []
    for key, row in zip(keys, found):
        broker = state['brokers'][key]
        if key.startswith('app-') or broker.get('same_as'):
            continue
        places = set(broker.get('only') or ())
        if region and not (places & commands.BROKER_REGIONS.get(region, set()) if region != 'unspecified' else not places & known):
            continue
        item = broker_row(state, key, broker, row)
        if (show == 'skipped' and not item['skipped'] or show == 'asked' and not item['requests'] or show == 'not_asked' and (item['requests'] or item['skipped'])
                or show == 'unchecked' and not item['unseen'] or show == 'imported' and not item['imported']):
            continue
        rows.append(item)
    pages_count = max(1, -(-len(rows) // size))
    page = min(page, pages_count)
    return {'matching': len(rows), 'page': page, 'pages': pages_count, 'rows': rows[(page - 1) * size:page * size], 'regions': list(commands.BROKER_REGIONS),
            'unchecked': sum(1 for b in state['brokers'].values() if b.get('unseen')), 'import_sources': imports.WHERE, 'import_template': imports.TEMPLATE,
            'import_most': imports.MOST_ROWS}


def skip_keys(state, keys, undo=False):
    """roster.skip_brokers, for exact brokers rather than every name containing a word: the same steps, the same effect."""
    keys = [key for key in dict.fromkeys(keys) if key in state['brokers']]
    if not keys:
        raise errors.Oops('No such broker.')
    skipped = set(state.get('skip', []))
    state['skip'] = sorted(skipped - set(keys) if undo else skipped | set(keys))
    if not undo:
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] in keys and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        records.clear_mail(state, lambda item: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] in keys, sent=False)
    return {'brokers': sorted(state['brokers'][key]['name'] for key in keys), 'skipped_now': not undo}


def broker_skip(state, args, pid):
    keys = args.get('keys') if isinstance(args.get('keys'), list) else [args.get('key')]
    return skip_keys(state, [str(key) for key in keys if key], yes(args, 'undo'))


def broker_add(state, args, pid):
    key = roster.add_broker(state, text(args, 'name'), text(args, 'email'), text(args, 'website', 500))
    return {'key': key, 'name': state['brokers'][key]['name']}


def import_file(pid, args):
    """A list of brokers from a CSV or .xlsx file. The file is read and each address's domain is looked up before the
    person's record is opened, so a slow lookup holds up nobody else's work; then the rows are checked against the list
    and added, unchecked, in one locked step."""
    name = imports.label_of(args.get('name'))
    rows, columns = imports.read(name, imports.unpack(args))
    looked = imports.check_domains(addresses.email_domain(row.get('email')) for row in rows)
    out = run(pid, 'import_take', {'rows': rows, 'looked': looked, 'label': name}, internal=True)
    return dict(out, columns=columns, rows=len(rows), mail_checked=sum(1 for v in looked.values() if v != 'unknown'), domains=len(looked))


def import_take(state, args, pid):
    return imports.take(state, args['rows'], args['looked'], args['label'])


def broker_review(state, args, pid):
    keys = [str(key)[:40] for key in (args.get('keys') if isinstance(args.get('keys'), list) else [args.get('key')])[:2000] if key]
    if not keys:
        raise errors.Oops('Say which companies you checked.')
    return imports.approve(state, keys)


def broker_remove(state, args, pid):
    stamp = text(args, 'import', 40)
    keys = [str(key)[:40] for key in (args.get('keys') if isinstance(args.get('keys'), list) else [args.get('key')])[:2000] if key]
    if not stamp and not keys:
        raise errors.Oops('Say which companies to remove.')
    return imports.remove(state, keys, stamp)


def business(state, args, pid):
    on = args.get('on')
    return roster.business(state, None if on is None else yes(args, 'on'))


def apps(state, args, pid):
    keys = {b['name']: key for key, b in state['brokers'].items() if key.startswith('app-')}
    return {'platforms': [dict(app, key=keys.get(app['name'], '')) for app in roster.apps(state, text(args, 'text'))]}


# Letters ----------------------------------------------------------------------------------------------------------

def written(state, made):
    return [{'ref': r['ref'], 'broker': broker_of(state, r)['name'], 'to': broker_of(state, r).get('email', '')} for r in made]


def letters_write(state, args, pid):
    person.need_profile(state)
    if not state['brokers']:
        roster.load_brokers(state)
    made = tracker.prepare(state, number(args.get('limit'), 20, 1, 200), text(args, 'match'))
    return {'written': written(state, made)}


def letter_for(state, args, pid):
    """One letter to one broker, chosen by its key. tracker.prepare picks brokers by a word in their name, which can
    match several; given a view of the state that holds this broker alone, it writes to that one or to none."""
    person.need_profile(state)
    key = text(args, 'key')
    broker = state['brokers'].get(key)
    if not broker:
        raise errors.Oops('No such broker.')
    view = dict(state, brokers={key: broker})
    made = tracker.prepare(view, 1, broker['name'].lower(), everything=key.startswith('app-') and yes(args, 'everything'))
    if not made:
        raise errors.Oops('No letter was written for ' + broker['name'] + ': it was asked already, you skip it, it covers people from other places, '
                          'or it publishes no email address (look for it on the Forms page).')
    return {'written': written(state, made)}


def letters_for(state, args, pid):
    """A letter to each broker ticked on the Brokers page. One that cannot be written to is named, not an error."""
    keys = args.get('keys')
    if not isinstance(keys, list) or not keys:
        raise errors.Oops('Tick the brokers to write to.')
    made, missed = [], []
    for key in [str(k)[:120] for k in keys[:200]]:
        try:
            made += letter_for(state, {'key': key}, pid)['written']
        except errors.Oops:
            missed.append((state['brokers'].get(key) or {}).get('name', key))
    return {'written': made, 'missed': missed}


def outbox(state, args, pid):
    profile = person.need_profile(state)
    items, held = records.unsent(state), tracker.held(state)
    follow_ups = [item['ref'] for item in items if item['label'] != 'request']
    rows = []
    for item in items:
        link, paste = pages.mail_link(item['to'], item['subject'], item['body'])
        broker = state['brokers'][state['requests'][item['ref']]['broker']]
        sender = person.for_broker(profile, state['brokers'][state['requests'][item['ref']]['broker']])['email']
        several = follow_ups.count(item['ref']) > 1 and item['label'] != 'request'
        rows.append({'key': item['ref'] + (':' + item['label'] if several else ''), 'ref': item['ref'], 'label': item['label'], 'kind': records.mail_label(item['label']),
                     'broker': item['broker'], 'to': item['to'], 'from': sender, 'subject': item['subject'], 'body': item['body'], 'mailto': link, 'paste': paste,
                     'gmail': pages.gmail_link(item['to'], item['subject'], item['body']), 'held': item['ref'] in held,
                     'held_why': (broker.get('imported') or {}).get('from', '') and 'imported from ' + broker['imported']['from']})
    host = outbound.smtp_host(profile)
    return {'items': rows, 'held_note': held_note(state, held), 'from': profile['email'], 'smtp_host': host,
            'outlook': host == outbound.FREE_MAIL['outlook.com']}


def mark_sent(state, args, pid):
    refs = args.get('refs')
    if refs == 'all':
        return {'marked': tracker.record_sent(state, ['all'])}
    if not isinstance(refs, list) or not refs:
        raise errors.Oops('Say which letters went.')
    return {'marked': tracker.record_sent(state, [str(ref)[:80] for ref in refs])}


def set_aside(state, args, pid):
    keys = args.get('keys') if isinstance(args.get('keys'), list) else [args.get('key')]
    keys = [str(key)[:80] for key in keys[:200] if key]
    if not keys:
        raise errors.Oops('Say which letters to leave out.')
    return {'done': [roster.skip_brokers(state, key) for key in keys]}


def send(state, args, pid):
    password, profile = need_password(args, pid), person.need_profile(state)
    outbound.check_sign_in(profile)
    if not outbound.smtp_host(profile):
        raise errors.Oops('The tool does not know the sending server for ' + (addresses.email_domain(profile['email']) or 'your address') + '. '
                          'Enter it under Your details, Mailboxes, or open each letter in your mail app instead.')
    try:
        with mailboxes.sending(pid):
            done = tracker.send_all(state, number(args.get('limit'), 20, 1, 200),
                                    mailboxes.tidy(password, people.mail_settings(pid)['provider'] or mailboxes.guess(profile['email'])))
    except smtplib.SMTPException as problem:
        raise errors.Oops(outbound.explain(problem)) from None
    except OSError as problem:
        raise errors.Oops(mailboxes.trouble(problem, 'your sending server')) from None
    waiting = tracker.held(state)
    held = sorted(set(waiting.values()))
    return {'sent': done, 'held': held, 'held_note': held_note(state, waiting), 'left': len(records.unsent(state))}


IMPORT_HELD = ('Some of these companies came from a file you imported, or an assistant added them, so nobody has checked their addresses yet. '
               'Their letters are not sent from here until you approve each company on the Brokers page (Show: Unchecked). You can also check one '
               'on the company\'s own website and send its letter yourself from your mail app.')


def held_note(state, held):
    """Why some letters wait: the tool's own words when an assistant added every company held, others when a file did."""
    if not held:
        return ''
    keys = [state['requests'][ref]['broker'] for ref in held if ref in state['requests']]
    return IMPORT_HELD if any(state['brokers'].get(key, {}).get('imported') for key in keys) else tracker.HELD


# Forms ------------------------------------------------------------------------------------------------------------

def forms(state, args, pid):
    profile = person.need_profile(state)
    made = tracker.prepare_forms(state, number(args.get('prepare'), 0, 0, 100), text(args, 'match')) if args.get('prepare') else []
    rows = [{'ref': r['ref'], 'broker': broker_of(state, r)['name'], 'form': formcheck.request_form(state, r) or '', 'reminder': bool(r.get('reminded')),
             'asks': (r.get('form_check') or {}).get('meaning', ''), 'body': r['body']} for r in state['requests'].values() if records.form_waiting(r)]
    enter = {'name': profile['name'], 'emails': person.lookup_emails(profile), **{key: profile.get(key, '') for key in ('city', 'region', 'country')}}
    return {'prepared': len(made), 'items': sorted(rows, key=lambda row: row['broker'].lower()), 'enter': enter}


def form_check(state, args, pid):
    return formcheck.form_check(state, text(args, 'ref', 40), text(args, 'url', 2000))


def form_noid(state, args, pid):
    return tracker.form_demands_id(state, text(args, 'ref', 40))


# Replies ----------------------------------------------------------------------------------------------------------

def saved_mail(raw):
    """A saved email (.eml) as the reader takes it: the subject line, then the text, the way the mailbox reader builds it."""
    message = email.message_from_string(raw, policy=email.policy.default)
    if not message['Subject'] and not message['From']:
        return raw
    part = message.get_body(('plain', 'html'))
    try:
        body = part.get_content() if part else ''
    except (LookupError, ValueError):
        body = ''
    if part and part.get_content_subtype() == 'html':
        body = html.unescape(re.sub(r'<[^<>]+>', ' ', body))
    return str(message['Subject'] or '') + '\n' + body


def reply(state, args, pid):
    said = text(args, 'text', replies.READ_LIMIT * 2)
    if yes(args, 'eml'):
        said = saved_mail(said)
    return replies.read_reply(state, text(args, 'ref', 40).strip(), said[:replies.READ_LIMIT + 1000])


def shared_rules(state, args, pid):
    return {'rules': replies.share(state)}


def inbox(state, args, pid):
    """Read the main mailbox and any others that have an app password for this run, typed or kept in memory."""
    profile = person.need_profile(state)
    got = mailboxes.read_all(state, pid, profile, main_password(args, pid), args.get('passwords'), yes(args, 'remember'))
    people.update_meta(pid, last_mail_sync=int(time.time()), last_mail_result=mailboxes.summary(got))
    return got


def teach(state, args, pid):
    return replies.teach(state, text(args, 'kind', 40), text(args, 'phrase', 300))


# Requests ---------------------------------------------------------------------------------------------------------

def requests(state, args, pid):
    want, which = text(args, 'text').strip().lower(), text(args, 'state', 40)
    page, size, now = number(args.get('page'), 1, 1, 10000), 50, clock.now()
    rows = []
    for r in state['requests'].values():
        broker = broker_of(state, r)
        if want and want not in broker['name'].lower() and want not in r['ref']:
            continue
        overdue = r['state'] in ('sent', 'acknowledged', 'answered') and bool(r['due_at']) and r['due_at'] < now
        if which and which != r['state'] and not (which == 'overdue' and overdue):
            continue
        rows.append({'ref': r['ref'], 'broker': broker['name'], 'state': r['state'], 'words': tracker.STATE_WORDS.get(r['state'], r['state']),
                     'sent': day(r.get('sent_at')), 'due': day(r.get('due_at')), 'overdue': overdue, 'theirs': r.get('their_ref', ''), 'sent_at': r.get('sent_at') or 0})
    rows.sort(key=lambda row: (row['broker'].lower(), row['sent_at'], row['ref']))
    pages_count = max(1, -(-len(rows) // size))
    page = min(page, pages_count)
    return {'matching': len(rows), 'page': page, 'pages': pages_count, 'rows': rows[(page - 1) * size:page * size], 'words': tracker.STATE_WORDS}


def request(state, args, pid):
    ref = text(args, 'ref', 40).strip()
    r = state['requests'].get(ref)
    if not r:
        raise errors.Oops('No request with reference ' + ref + '.')
    broker = broker_of(state, r)
    waiting = [{'label': records.mail_label(item['label']), 'subject': item['subject'], 'to': item['to']} for item in records.unsent(state) if item['ref'] == ref]
    return {'ref': ref, 'state': r['state'], 'words': tracker.STATE_WORDS.get(r['state'], r['state']), 'law': laws.LAW_NAME.get(r['law'], r['law']),
            'broker': {'key': r['broker'], 'name': broker['name'], 'email': broker.get('email', ''), 'website': broker.get('website', ''), 'source': broker.get('source', '')},
            'sent': day(r.get('sent_at')), 'due': day(r.get('due_at')), 'their_ref': r.get('their_ref', ''), 'subject': r['subject'], 'body': r['body'],
            'log': r.get('log', []), 'answers': r.get('answers', []), 'waiting': waiting, 'form_waiting': records.form_waiting(r),
            'form': formcheck.request_form(state, r) or '' if records.form_waiting(r) else '', 'asks': (r.get('form_check') or {}).get('meaning', ''),
            'regulator': dict(zip(('name', 'how'), laws.REGULATOR.get(r['law']) or ('', '')))}


def export(state, args, pid):
    """Every request as CSV. With `hide`, the companies become "company 1", "company 2" and their numbers are left out,
    as the tool's own list does for sharing."""
    hide = yes(args, 'hide')
    rows = tracker.listing(state, hide=hide, size=len(state['requests']) + 1)['rows']
    out = io.StringIO()
    sheet = csv.writer(out)
    sheet.writerow(['reference', 'company', 'sent', 'due', 'where it stands', 'their number', 'law'])
    for row in rows:
        r = state['requests'][row['ref']]
        sheet.writerow([row['ref'], row['company'], row['sent'], day(r.get('due_at')), row['state'], row['theirs'], laws.LAW_NAME.get(r['law'], r['law'])])
    return {'csv': out.getvalue(), 'name': 'requests' + ('-shareable' if hide else '') + '.csv'}


BACKUP = 'fdb-web-backup'


def backup(state, args, pid):
    return {'format': BACKUP, 'version': 1, 'made': day(clock.now()), 'label': people.meta(pid).get('label', ''), 'mail': people.mail_settings(pid),
            'mailboxes': mailboxes.listing(pid), 'state': state}


def restore(state, args, pid):
    """A backup put back, into a person with no requests yet. Into a record that has requests it could forget letters
    sent since the backup, and write them again; so that is refused, and a new person takes the backup instead."""
    if state['requests']:
        raise errors.Oops('This person already has requests. Add a new person and restore the backup into that one.')
    data = args.get('backup')
    if not isinstance(data, dict) or data.get('format') != BACKUP or not isinstance(data.get('state'), dict):
        raise errors.Oops('That is not a backup made here.')
    new = data['state']
    if not isinstance(new.get('brokers'), dict) or not isinstance(new.get('requests'), dict) or not isinstance(new.get('profile'), (dict, type(None))):
        raise errors.Oops('That backup is damaged: it has no broker list or no requests.')
    profile = new['profile']
    if profile is not None and not all(isinstance(profile.get(key), str) and profile[key] for key in ('name', 'email', 'place')):
        raise errors.Oops('That backup is damaged: the details the letters carry are not complete.')
    if not all(isinstance(b, dict) and isinstance(b.get('name'), str) for b in new['brokers'].values()):
        raise errors.Oops('That backup is damaged: its broker list is not readable.')
    for ref, r in new['requests'].items():
        if not isinstance(r, dict) or r.get('ref') != ref or r.get('broker') not in new['brokers'] or r.get('state') not in tracker.STATE_WORDS:
            raise errors.Oops('That backup is damaged at request ' + str(ref)[:40] + '.')
    # Mail settings are checked before anything changes, so a damaged one leaves this person as they were.
    mail = mailboxes.clean_main(data['mail']) if isinstance(data.get('mail'), dict) else None
    boxes = []
    for item in (data.get('mailboxes') or [])[:mailboxes.MOST] if isinstance(data.get('mailboxes'), list) else []:
        if isinstance(item, dict):
            boxes.append(mailboxes.clean_box(item, (profile or {}).get('email'), boxes, str(item.get('id') or '')[:20] if re.fullmatch(r'm-[0-9a-f]{8}', str(item.get('id') or '')) else ''))
    state.clear()
    state.update(new)
    if mail is not None:
        people.update_meta(pid, mail=mail)
    if boxes:
        people.update_meta(pid, mailboxes=boxes)
    return {'requests': len(new['requests']), 'brokers': len(new['brokers'])}


def their_ref(state, args, pid):
    r = tracker.set_their_ref(state, text(args, 'ref', 40), text(args, 'number', 100))
    return {'ref': r['ref'], 'their_ref': r['their_ref']}


def chase(state, args, pid):
    return tracker.chase(state)


def more(state, args, pid):
    return {'steps': person.more(state)}


# Each action, and whether it brings the broker list up to date first, as the tool's own commands do.
ACTIONS = {
    'overview': (overview, True), 'setup': (setup, True), 'mail_settings': (mail_settings, False), 'schedule': (schedule, False), 'routine': (routine, False),
    'brokers_refresh': (brokers_refresh, False), 'brokers': (brokers, True), 'broker_skip': (broker_skip, True), 'broker_add': (broker_add, True),
    'business': (business, True), 'apps': (apps, True), 'letters_write': (letters_write, True), 'letter_for': (letter_for, True), 'outbox': (outbox, True),
    'mark_sent': (mark_sent, True), 'set_aside': (set_aside, True), 'send': (send, True), 'forms': (forms, True), 'form_check': (form_check, True),
    'form_noid': (form_noid, True), 'reply': (reply, True), 'inbox': (inbox, True), 'teach': (teach, True), 'requests': (requests, True),
    'request': (request, True), 'their_ref': (their_ref, True), 'chase': (chase, True), 'more': (more, True),
    'letters_for': (letters_for, True), 'shared_rules': (shared_rules, False), 'export': (export, False), 'backup': (backup, False), 'restore': (restore, False),
    'hands_off': (hands_off, False), 'forget': (forget, False), 'mailbox_save': (mailbox_save, False), 'mailbox_remove': (mailbox_remove, False),
    'mail_cert': (mail_cert, False), 'mail_test': (mail_test, False), 'broker_review': (broker_review, True), 'broker_remove': (broker_remove, True),
}
# Run by the server itself, never asked for by the page.
INTERNAL = {'scheduled': (scheduled, True), 'mail_sync': (mail_sync, True), 'import_take': (import_take, True)}


def run(pid, name, args, internal=False):
    """One action for one person: their state read, the action, the state saved, all while nobody else's work runs."""
    table = dict(ACTIONS, **INTERNAL) if internal else ACTIONS
    if name not in table:
        raise errors.Oops('Unknown action.')
    action, current = table[name]
    with people.wearing(pid), storage.one_at_a_time():
        state = storage.load()
        if current and state.get('profile'):
            roster.keep_current(state)
        out = action(state, args if isinstance(args, dict) else {}, pid)
        storage.save(state)
        return out


def leak_check(password):
    if not isinstance(password, str) or not password:
        raise errors.Oops('Enter a password to check.')
    count = commands.times_leaked(password)
    return {'leaked': bool(count), 'times': count, 'verdict': commands.verdict(count)}
